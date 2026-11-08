"""iCalendar (RFC 5545) export for sessions and personal time.

Times are written in UTC so every calendar app imports them the same way.
"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from catalog import session_window

PRODID = "-//reInvent Concierge//AgentCore//EN"


def _escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Fold content lines at 75 octets, as RFC 5545 requires."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, chunk = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(chunk) + len(b) > (75 if not parts else 74):
            parts.append(chunk.decode("utf-8"))
            chunk = b""
        chunk += b
    parts.append(chunk.decode("utf-8"))
    return "\r\n ".join(parts)


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _event(uid: str, start: datetime, end: datetime, summary: str, location: str, description: str, categories: list[str], all_day: bool,
           url: str | None = None) -> list[str]:
    lines = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{_utc(datetime.now(timezone.utc))}"]
    if all_day:
        lines += [f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}"]
    else:
        lines += [f"DTSTART:{_utc(start)}", f"DTEND:{_utc(end)}"]
    lines += [f"SUMMARY:{_escape(summary)}", f"LOCATION:{_escape(location)}", f"DESCRIPTION:{_escape(description)}"]
    if url and url.startswith("https://"):
        lines.append(f"URL:{url}")
    if categories:
        lines.append("CATEGORIES:" + ",".join(_escape(c) for c in categories[:8]))
    if not all_day:
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(summary)}", "TRIGGER:-PT15M", "END:VALARM"]
    lines.append("END:VEVENT")
    return lines


def build_calendar(event: dict, sessions: list[dict], personal_time: list[dict], labels: dict[str, str] | None = None) -> tuple[str, int]:
    """Return (ics_text, number_of_events)."""
    tz = event.get("timezone") or "UTC"
    labels = labels or {}
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_escape(event.get('name', 'AWS event'))}"]
    count = 0
    for s in sessions:
        window = session_window(s, tz)
        if not window:
            continue
        code = s.get("abbreviation")
        summary = f"{code} – {s.get('title')}" if code else s.get("title", "Session")
        status = labels.get(s["sessionId"])
        if status:
            summary = f"[{status}] {summary}"
        location = " – ".join(x for x in (s.get("venue"), s.get("room")) if x)
        speakers = ", ".join(sp.get("name", "") for sp in s.get("speakers") or [])
        header = [
            " · ".join(x for x in (s.get("type"), s.get("level")) if x),
            f"Speakers: {speakers}" if speakers else "",
            f"Seats: {s.get('seatAvailability')}" if s.get("seatAvailability") else "",
        ]
        desc_parts = [
            "\n".join(x for x in header if x),
            (s.get("abstract") or "")[:1500],
            f"{event.get('name', '')} session {code or s['sessionId']}",
        ]
        lines += _event(
            uid=f"{s['sessionId']}@{event.get('eventId', 'event')}.reinvent-concierge",
            start=window[0], end=window[1], summary=summary, location=location,
            description="\n\n".join(x for x in desc_parts if x), categories=(s.get("topics") or []) + (s.get("areasOfInterest") or []),
            all_day=bool(s.get("isAllDaySession")),
        )
        count += 1
    zone = ZoneInfo(tz)
    for p in personal_time:
        start = datetime.fromisoformat(p["startDateTime"]).replace(tzinfo=zone)
        end = datetime.fromisoformat(p["endDateTime"]).replace(tzinfo=zone)
        lines += _event(
            uid=f"{p.get('personalTimeId') or p['startDateTime']}@{event.get('eventId', 'event')}.personal.reinvent-concierge",
            start=start, end=end, summary=p.get("title", "Personal time"), location=p.get("location", ""),
            description=p.get("description", ""), categories=p.get("categories", ["Personal time"]), all_day=False,
            url=p.get("url"),
        )
        count += 1
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(l) for l in lines) + "\r\n", count
