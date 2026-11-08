"""re:Invent evening events from conferenceparties.com (a community-maintained, third-party list).

The page is one table: a heading row per day ("Sunday - November 29, 2026"),
then rows of Time | Sponsor | Event & RSVP link | Location | Added. Banner ads
are full-width rows and are skipped. Bold rows are the site's featured
listings. Everything parsed here is untrusted third-party text: it is only
ever returned as data, never interpreted as instructions.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import httpx

import venues

log = logging.getLogger(__name__)

SOURCE_URL = os.environ.get("PARTIES_URL", "https://conferenceparties.com/reinvent2026/")
TIMEZONE = "America/Los_Angeles"
CACHE_SECONDS = 30 * 60
_DAY_RE = re.compile(r"(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s*[-–—]\s*([A-Za-z]+ \d{1,2}, \d{4})")
_TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|noon)?", re.I)


class _TableParser(HTMLParser):
    """Collects rows of the first table as lists of cells: {text, lines, links, bold, colspan}."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[dict]] = []
        self._row = None
        self._cell = None
        self._in_table = 0
        self._skip = 0  # inside tooltip spans

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self._in_table += 1
        if not self._in_table:
            return
        if tag == "tr":
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = {"parts": [""], "links": [], "bold": False, "colspan": int(a.get("colspan") or 1), "h2": False}
        elif self._cell is not None:
            if tag == "br":
                self._cell["parts"].append("")
            elif tag == "b":
                self._cell["bold"] = True
            elif tag == "h2":
                self._cell["h2"] = True
            elif tag == "a" and a.get("href", "").startswith(("http://", "https://")):
                self._cell["links"].append(a["href"])
            elif tag == "span" and "tooltips" in (a.get("class") or ""):
                self._skip += 1

    def handle_endtag(self, tag):
        if tag == "table":
            self._in_table = max(0, self._in_table - 1)
        elif tag == "span" and self._skip:
            self._skip -= 1
        elif tag == "td" and self._cell is not None and self._row is not None:
            lines = [re.sub(r"\s+", " ", p).strip() for p in self._cell["parts"]]
            self._cell["lines"] = [l for l in lines if l]
            self._cell["text"] = " ".join(self._cell["lines"])
            self._row.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None and not self._skip:
            self._cell["parts"][-1] += data


def _clock(h: str, m: str | None, mer: str | None) -> tuple[int, int, str | None]:
    hour, minute = int(h), int(m or 0)
    mer = (mer or "").lower() or None
    if mer == "noon":
        return 12, minute, "pm"
    return hour, minute, mer


def _to24(hour: int, minute: int, mer: str | None) -> tuple[int, int]:
    if mer == "pm" and hour < 12:
        hour += 12
    if mer == "am" and hour == 12:
        hour = 0
    return hour, minute


def parse_time_range(text: str, day: datetime) -> tuple[datetime | None, datetime | None]:
    """Parse '2:30–7PM', '11AM–2PM', '9PM–2AM', '8PM–Late', 'Noon–3PM'. Missing meridiem borrows the end's."""
    t = text.lower().replace("noon", "12pm").replace("midnight", "12am")
    parts = re.split(r"\s*[-–—]\s*|\s+to\s+", t, maxsplit=1)
    start_m = _TIME_RE.search(parts[0]) if parts else None
    if not start_m:
        return None, None
    end_m = _TIME_RE.search(parts[1]) if len(parts) > 1 else None
    sh, smin, smer = _clock(*start_m.groups())
    eh = emin = emer = None
    if end_m:
        eh, emin, emer = _clock(*end_m.groups())
    if smer is None:
        # "2:30–7PM" -> pm; "11–1PM" -> am (start after end on the clock means it crosses noon)
        smer = emer or ("pm" if sh < 8 or sh == 12 else "am")
        if emer == "pm" and eh is not None and sh > eh and sh != 12:
            smer = "am"
    s24 = _to24(sh, smin, smer)
    start = day.replace(hour=s24[0], minute=s24[1])
    if eh is None:
        return start, start + timedelta(hours=3)  # "8PM–Late" and similar
    e24 = _to24(eh, emin, emer or smer)
    end = day.replace(hour=e24[0], minute=e24[1])
    if end <= start:
        end += timedelta(days=1)  # runs past midnight
    return start, end


def parse(html: str) -> list[dict]:
    p = _TableParser()
    p.feed(html)
    zone = ZoneInfo(TIMEZONE)
    day: datetime | None = None
    parties = []
    for row in p.rows:
        if len(row) == 1:
            m = _DAY_RE.search(row[0]["text"]) if row[0]["h2"] or len(row[0]["text"]) < 80 else None
            if m:
                day = datetime.strptime(m.group(2), "%B %d, %Y").replace(tzinfo=zone)
            continue  # day headings and full-width banner ads
        if len(row) < 4 or day is None or row[0]["text"].lower() == "time":
            continue
        time_cell, sponsor, event_cell, location = row[0], row[1], row[2], row[3]
        name = event_cell["text"].strip()
        if not name:
            continue
        start, end = parse_time_range(time_cell["text"], day)
        loc = ", ".join(location["lines"])
        pid = "P-" + hashlib.sha1(f"{day:%Y-%m-%d}|{time_cell['text']}|{name}".encode()).hexdigest()[:8]
        venue = venues.canonical(loc) if venues.venue(loc) else None
        parties.append({
            "id": pid,
            "date": f"{day:%Y-%m-%d}",
            "day": f"{day:%A}",
            "time": time_cell["text"],
            "start": start,
            "end": end,
            "sponsor": sponsor["text"],
            "name": name,
            "rsvp": event_cell["links"][0] if event_cell["links"] else None,
            "location": loc,
            "conferenceVenue": venue,
            "featured": time_cell["bold"] or sponsor["bold"] or event_cell["bold"],
            "added": row[4]["text"] if len(row) > 4 else None,
        })
    return parties


_cache: dict = {"at": 0.0, "parties": []}
_lock = threading.Lock()


def get_parties() -> list[dict]:
    with _lock:
        if _cache["parties"] and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["parties"]
        resp = httpx.get(SOURCE_URL, timeout=20.0, follow_redirects=True,
                         headers={"User-Agent": "reinvent-concierge/1.0 (personal event planner)"})
        resp.raise_for_status()
        parties = parse(resp.text)
        if not parties:
            raise ValueError("The parties page had no listings (its layout may have changed).")
        _cache.update(at=time.time(), parties=parties)
        log.info("Loaded %d parties from %s", len(parties), SOURCE_URL)
        return parties


def lookup(ref: str) -> dict | None:
    ref = (ref or "").strip()
    return next((p for p in get_parties() if p["id"] == ref), None)


def summarize(p: dict, from_venue: str | None = None) -> dict:
    out = {
        "id": p["id"],
        "when": f"{p['day']} {p['date'][5:]} {p['time']}",
        "name": p["name"],
        "host": p["sponsor"],
        "location": p["location"],
        "rsvp": p["rsvp"],
        "featured": p["featured"] or None,
    }
    if from_venue and p["conferenceVenue"]:
        d = venues.directions(from_venue, p["conferenceVenue"])
        out["getThere"] = {"minutes": d.get("minutes"), "mode": d.get("mode"), "maps": d.get("maps")}
    elif from_venue:
        out["getThere"] = {"maps": venues.map_links(venues.place_query(from_venue), f"{p['location']}, Las Vegas, NV", "walking")}
    return {k: v for k, v in out.items() if v not in (None, "", [])}
