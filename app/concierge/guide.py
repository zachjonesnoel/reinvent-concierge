"""Printable, phone-friendly navigation guide (self-contained HTML, no scripts).

Layout of the schematic map follows the official re:Invent 2026 campus map:
venues numbered 1-6 north to south, on the correct side of Las Vegas Blvd,
with the main cross streets and the Las Vegas Monorail. It is a schematic, not
to scale; the per-transfer map links give live turn-by-turn directions.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from html import escape

import venues

# ---- Schematic map -----------------------------------------------------------------

STRIP_X = 170
# name -> (x, y, w, h) in a 360 x 640 viewBox, north at the top.
BOXES = {
    "Encore": (186, 40, 70, 46),
    "Wynn": (186, 96, 70, 56),
    "Venetian": (186, 186, 78, 64),
    "Caesars Forum": (284, 262, 66, 42),
    "Caesars Palace": (66, 246, 90, 70),
    "MGM Grand": (186, 548, 78, 56),
}
# Orientation landmarks (sleeping-room hotels): label, box, aliases used to place a start point on the map.
CONTEXT = [
    ("Harrah's / LINQ", (186, 262, 78, 40), ("harrah", "linq")),
    ("Flamingo", (186, 312, 78, 18), ("flamingo",)),
    ("Paris / Horseshoe", (186, 350, 78, 50), ("paris", "horseshoe")),
    ("Bellagio", (66, 340, 90, 50), ("bellagio",)),
    ("ARIA / Cosmo / Vdara", (66, 430, 90, 70), ("aria", "cosmopolitan", "cosmo", "vdara")),
    ("Planet Hollywood", (186, 424, 78, 36), ("planet hollywood",)),
    ("Park MGM", (100, 548, 56, 40), ("park mgm", "nomad")),
    ("Treasure Island", (96, 186, 60, 40), ("treasure island",)),
    ("Fontainebleau", (186, 6, 70, 26), ("fontainebleau",)),
]
STREETS = [("Spring Mountain Rd · Sands Ave", 168), ("Flamingo Rd", 334), ("Harmon Ave", 418), ("Tropicana Ave", 536)]
MONORAIL_X = 274
STATIONS = [("LINQ", 252), ("Flamingo", 318), ("Horseshoe", 384), ("MGM Grand", 566)]
MODE_STYLE = {
    "walk": ('#0f9d58', '6 5'),
    "shuttle": ('#e8590c', ''),
    "shuttle or monorail": ('#e8590c', ''),
}


def place_box(place: str | None) -> tuple[float, float, float, float] | None:
    name = venues.canonical(place)
    if name in BOXES:
        return BOXES[name]
    p = (place or "").lower()
    for _, box, aliases in CONTEXT:
        if any(a in p for a in aliases):
            return box
    return None


def _edge(box, toward) -> tuple[float, float]:
    """Point on the box edge in the direction of `toward`, so arrows don't cover the labels."""
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if not dx and not dy:
        return cx, cy
    scale = min((w / 2 + 3) / abs(dx) if dx else float("inf"), (h / 2 + 3) / abs(dy) if dy else float("inf"))
    return cx + dx * scale, cy + dy * scale


def svg_map(legs: list[tuple[int, str, str, str]], highlight: set[str]) -> str:
    """legs: (number, from_place, to_place, mode); highlight: venues on the itinerary."""
    o = ['<svg class="map" viewBox="0 0 360 640" role="img" aria-label="Schematic map of the re:Invent campus with your route">',
         '<rect width="360" height="640" fill="#f6f5fb"/>']
    for label, y in STREETS:
        o.append(f'<line x1="10" y1="{y}" x2="350" y2="{y}" stroke="#c9c6d8" stroke-width="2"/>'
                 f'<text x="12" y="{y - 4}" class="street">{escape(label)}</text>')
    o.append(f'<line x1="{STRIP_X}" y1="0" x2="{STRIP_X}" y2="640" stroke="#7b7894" stroke-width="5"/>'
             f'<text x="{STRIP_X - 6}" y="140" class="strip" transform="rotate(-90 {STRIP_X - 6} 140)">Las Vegas Blvd (the Strip)</text>')
    for label, (x, y, w, h), _ in CONTEXT:
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="#e4e2ee"/>'
                 f'<text x="{x + w / 2}" y="{y + h / 2 + 3}" class="ctx">{escape(label)}</text>')
    o.append(f'<line x1="{MONORAIL_X}" y1="0" x2="{MONORAIL_X}" y2="590" stroke="#6741d9" stroke-width="3" stroke-dasharray="2 3"/>'
             f'<text x="{MONORAIL_X + 4}" y="20" class="mono">Monorail</text>')
    for label, y in STATIONS:
        o.append(f'<circle cx="{MONORAIL_X}" cy="{y}" r="5" fill="#fff" stroke="#6741d9" stroke-width="2.5"/>'
                 f'<text x="{MONORAIL_X + 8}" y="{y + 16 if label == "LINQ" else y + 4}" class="station">{escape(label)}</text>')
    for name, (x, y, w, h) in BOXES.items():
        v = venues.VENUES[name]
        on = name in highlight
        o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{"#ffd43b" if on else "#fff3bf"}" stroke="{"#b08800" if on else "#e0c96a"}" stroke-width="{2 if on else 1}"/>'
                 f'<circle cx="{x + 11}" cy="{y + 11}" r="8" fill="#1a1530"/><text x="{x + 11}" y="{y + 14.5}" class="num">{v.map_number}</text>'
                 f'<text x="{x + w / 2}" y="{y + h - 9}" class="venue">{escape(name)}</text>')
    for i, a, b, mode in legs:
        ba, bb = place_box(a), place_box(b)
        if not ba or not bb or ba == bb:
            continue
        ca, cb = (ba[0] + ba[2] / 2, ba[1] + ba[3] / 2), (bb[0] + bb[2] / 2, bb[1] + bb[3] / 2)
        color, dash = MODE_STYLE.get(mode, ('#495057', '3 3'))
        mx, my = (ca[0] + cb[0]) / 2 + (26 if i % 2 else -26), (ca[1] + cb[1]) / 2
        (x1, y1), (x2, y2) = _edge(ba, (mx, my)), _edge(bb, (mx, my))
        o.append(f'<path d="M{x1:.0f},{y1:.0f} Q{mx:.0f},{my:.0f} {x2:.0f},{y2:.0f}" fill="none" stroke="{color}" stroke-width="3.5" '
                 f'stroke-dasharray="{dash}" marker-end="url(#arrow-{"walk" if mode == "walk" else "ride"})" opacity=".9"/>')
        lx, ly = (x1 + 2 * mx + x2) / 4, (y1 + 2 * my + y2) / 4
        o.append(f'<circle cx="{lx:.0f}" cy="{ly:.0f}" r="10" fill="{color}" stroke="#fff" stroke-width="2"/><text x="{lx:.0f}" y="{ly + 4:.0f}" class="leg">{i}</text>')
    o.append('<defs>'
             '<marker id="arrow-walk" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#0f9d58"/></marker>'
             '<marker id="arrow-ride" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#e8590c"/></marker>'
             '</defs>')
    o.append('<g transform="translate(330 600)"><path d="M0,-18 L6,0 L0,-4 L-6,0 z" fill="#1a1530"/><text x="0" y="14" class="compass">N</text></g>')
    o.append('</svg>')
    return "".join(o)


# ---- Guide document -------------------------------------------------------------------

CSS = """
:root{--ink:#1a1530;--muted:#5c5874;--line:#dedbe9;--walk:#0f9d58;--ride:#e8590c;--warn:#c92a2a;--accent:#6741d9}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,system-ui,Segoe UI,Roboto,sans-serif;color:var(--ink);background:#fff}
main{max-width:760px;margin:0 auto;padding:18px 16px 40px}
h1{font-size:24px;margin:0 0 2px}h2{font-size:18px;margin:28px 0 10px;padding-bottom:4px;border-bottom:2px solid var(--ink)}
h3{font-size:15px;margin:0}.sub{color:var(--muted);margin:0 0 14px;font-size:13px}
.map{width:100%;max-width:420px;display:block;margin:0 auto;border:1px solid var(--line);border-radius:12px}
.street{font-size:8px;fill:#7b7894}.strip{font-size:9px;fill:#4a4763;font-weight:600}.ctx{font-size:7.5px;fill:#8d8aa3;text-anchor:middle}
.venue{font-size:10px;font-weight:700;text-anchor:middle;fill:#1a1530}.num{font-size:10px;font-weight:700;fill:#fff;text-anchor:middle}
.mono{font-size:8px;fill:#6741d9;font-weight:600}.station{font-size:7.5px;fill:#6741d9}.compass{font-size:11px;font-weight:700;fill:#1a1530;text-anchor:middle}.leg{font-size:11px;font-weight:700;fill:#fff;text-anchor:middle}
.legend{display:flex;flex-wrap:wrap;gap:12px;justify-content:center;font-size:12.5px;color:var(--muted);margin:8px 0 0}
.legend i{display:inline-block;width:22px;height:0;border-top:3px solid;vertical-align:middle;margin-right:5px}
.item{border:1px solid var(--line);border-left:5px solid var(--accent);border-radius:10px;padding:10px 12px;margin:10px 0;break-inside:avoid}
.item .time{font-weight:700}.item .where{color:var(--muted);font-size:13.5px}.tag{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.4px;color:var(--accent);margin-left:6px}
.move{margin:4px 0 4px 14px;padding:8px 12px;border-left:3px dashed var(--line);break-inside:avoid}
.move.walk{border-left-color:var(--walk)}.move.ride{border-left-color:var(--ride)}
.move .head{font-weight:700}.move ol{margin:6px 0;padding-left:20px}.move li{margin:2px 0}
.legno{display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;background:var(--ride);color:#fff;font-size:12px;font-weight:700;margin-right:6px}.move.walk .legno{background:var(--walk)}
.leave{display:inline-block;background:var(--ink);color:#fff;border-radius:6px;padding:1px 8px;font-size:13px;margin-right:6px}
.warn{color:var(--warn);font-weight:600}.alt{font-size:13px;color:var(--muted)}
.links a{display:inline-block;margin:4px 8px 0 0;padding:5px 10px;border-radius:999px;border:1px solid var(--line);color:var(--ink);text-decoration:none;font-size:13px;font-weight:600}
.venuecard{border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:10px 0;break-inside:avoid}
.venuecard .badge{display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;background:var(--ink);color:#fff;font-size:12px;font-weight:700;margin-right:6px}
.venuecard p{margin:4px 0}.venuecard ul{margin:4px 0;padding-left:20px}.small{font-size:12.5px;color:var(--muted)}
ul.tips li{margin:4px 0}
@media print{.links a{border:0;padding:0;text-decoration:underline}main{padding:0}h2{break-after:avoid}}
"""


def _links(maps: dict | None) -> str:
    if not maps:
        return ""
    out = []
    for key, label in (("googleMaps", "Google Maps"), ("appleMaps", "Apple Maps")):
        url = maps.get(key, "")
        if url.startswith("https://"):
            out.append(f'<a href="{escape(url)}" target="_blank" rel="noopener">{label} ↗</a>')
    return f'<div class="links">{"".join(out)}</div>'


def _fmt(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def build_guide(event: dict, items: list[dict], start_from: str | None = None, title: str | None = None) -> str:
    """items: dicts with start, end (aware datetimes), label, venue, room, source, reservable. Sorted or not."""
    items = sorted(items, key=lambda i: i["start"])
    tz_abbr = event.get("timezoneAbbreviation") or ""
    days: dict[str, list[dict]] = {}
    for it in items:
        days.setdefault(f'{it["start"]:%A, %B} {it["start"].day}', []).append(it)
    used = {venues.canonical(i["venue"]) for i in items if venues.venue(i["venue"])}

    all_legs: list[tuple[str, str, str]] = []
    body: list[str] = []
    for day, day_items in days.items():
        body.append(f"<h2>{escape(day)}</h2>")
        prev = None
        if start_from:
            prev = {"label": start_from, "venue": start_from, "end": None}
        for it in day_items:
            if prev is not None:
                body.append(_move_html(prev, it, all_legs))
            tag = {"reserved": "Reserved", "personal": "Personal", "favorite": "Favorite", "party": "Evening event"}.get(it.get("source"), "")
            place = it.get("venue") if it.get("source") == "party" or not venues.venue(it.get("venue")) else venues.canonical(it.get("venue"))
            where = " · ".join(escape(x) for x in (place, it.get("room")) if x)
            body.append(
                f'<div class="item"><div><span class="time">{_fmt(it["start"])}–{_fmt(it["end"])}</span>'
                f'{f"<span class=tag>{tag}</span>" if tag else ""}</div>'
                f'<h3>{escape(it["label"])}</h3><div class="where">{where or "Location not listed"}</div>'
                + (f'<div class="links"><a href="{escape(it["url"])}" target="_blank" rel="noopener">RSVP / details ↗</a></div>' if str(it.get("url") or "").startswith("https://") else "")
                + '</div>'
            )
            prev = it

    cards = []
    for name in sorted(used, key=lambda n: venues.VENUES[n].map_number):
        c = venues.venue_card(name)
        rooms = sorted({i["room"] for i in items if venues.canonical(i.get("venue")) == name and i.get("room")})
        cards.append(
            f'<div class="venuecard"><h3><span class="badge">{c["mapNumber"]}</span>{escape(c["officialName"] or c["name"])}</h3>'
            f'<p class="small">{escape(c["address"])} · {escape(c["sideOfStrip"])} side of the Strip</p>'
            f'<p>{escape(c["overview"])}</p><p><b>Monorail:</b> {escape(c["monorail"])}</p>'
            + (f'<p><b>Your rooms here:</b> {escape(", ".join(rooms))}</p>' if rooms else "")
            + (f'<ul>{"".join(f"<li>{escape(t)}</li>" for t in c["tips"])}</ul>' if c["tips"] else "")
            + _links(c["maps"]) + "</div>"
        )

    heading_map = svg_map(all_legs, used)
    heading = title or f"Navigation guide · {', '.join(days) or event.get('name', '')}"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{escape(heading)}</title><style>{CSS}</style></head>
<body><main>
<h1>{escape(heading)}</h1>
<p class="sub">{escape(event.get("name", ""))} · times in {escape(tz_abbr or event.get("timezone", "local time"))} · generated {datetime.now().strftime("%b %d, %I:%M %p")}.
Tip: add this page to your home screen or print it to PDF to keep it offline.</p>
<!--route-map-->
<div class="legend"><span><i style="border-color:var(--walk);border-top-style:dashed"></i>Walk</span>
<span><i style="border-color:var(--ride)"></i>Shuttle / Monorail</span><span>Yellow: venues on your plan</span></div>
<p class="small" style="text-align:center">Schematic, not to scale. <a href="{escape(venues.OFFICIAL_CAMPUS_MAP)}" target="_blank" rel="noopener">Official campus map ↗</a></p>
{"".join(body) or "<p>No sessions on this plan.</p>"}
<h2>Venues on your route</h2>
{"".join(cards) or "<p class=small>No venue details for this plan.</p>"}
<h2>Getting around</h2>
<ul class="tips">
<li>re:Invent shuttles run continuously between venues during conference hours; you need your badge to ride. Stops are signposted onsite and listed in the AWS Events app.</li>
<li>Your badge also gets you on the Las Vegas Monorail for free (stations behind the east side of the Strip, from Harrah's/The LINQ to MGM Grand).</li>
<li>Be in the room {venues.ARRIVE_EARLY_MINUTES} minutes before a reserved session starts, or your seat goes to the walk-up line. "Leave by" times above already include this.</li>
<li>Sleeping-room hotels (ARIA, Bellagio, Cosmopolitan and others) have no re:Invent shuttle stop: walk to the nearest venue or take the Monorail.</li>
<li>Accessible transportation is available; ask re:Invent staff onsite.</li>
<li>Evening events come from a community-maintained list (conferenceparties.com). Many need an RSVP or invite and some list their address only after you register: check the RSVP page before you go.</li>
<li>Travel times are estimates. Allow more at peak times (right after keynotes, lunch) and check the official schedule. <a href="{escape(venues.OFFICIAL_VENUES_PAGE)}" target="_blank" rel="noopener">Venues and hotels ↗</a></li>
</ul>
</main></body></html>""".replace("<!--route-map-->", heading_map, 1)


def _move_html(prev: dict, nxt: dict, legs: list) -> str:
    d = venues.directions(prev["venue"] or "", nxt["venue"] or "")
    same = d.get("mode") == "same venue"
    minutes = d.get("minutes")
    early = venues.ARRIVE_EARLY_MINUTES if nxt.get("reservable") or nxt.get("source") == "reserved" else 0
    budget = (minutes if minutes is not None else 30) + early
    leave_by = nxt["start"] - timedelta(minutes=budget)
    lines = []
    if prev.get("end") is not None:
        gap = int((nxt["start"] - prev["end"]).total_seconds() // 60)
        if gap < 0:
            lines.append(f'<div class="warn">⚠ Overlaps the previous item by {-gap} min — pick one.</div>')
        elif gap < budget:
            lines.append(f'<div class="warn">⚠ Only {gap} min between sessions; this move needs about {budget} min. Leave early or swap a session.</div>')
        else:
            lines.append(f'<div class="small">{gap} min between sessions.</div>')
    mode = d.get("mode", "")
    number = len(legs) + 1
    head = "Stay in the venue" if same else f'{escape(d["from"])} → {escape(d["to"])} · {escape(mode)}{f" · ~{minutes} min" if minutes else ""}'
    legs.append((number, prev["venue"] or "", nxt["venue"] or "", mode))
    steps = "".join(f"<li>{escape(s)}</li>" for s in d.get("steps", []))
    extra = ""
    if d.get("alternative"):
        extra += f'<div class="alt">Alternative: {escape(d["alternative"])}</div>'
    if d.get("note"):
        extra += f'<div class="alt">{escape(d["note"])}</div>'
    if minutes is None and not same:
        extra += '<div class="alt">Travel time unknown from here; the leave-by time assumes about 30 minutes.</div>'
    css = "walk" if mode == "walk" or same else "ride"
    return (f'<div class="move {css}"><div><span class="legno">{number}</span><span class="leave">Leave by {_fmt(leave_by)}</span><span class="head">{head}</span></div>'
            f'{"".join(lines)}<ol>{steps}</ol>{extra}{"" if same else _links(d.get("maps"))}</div>')
