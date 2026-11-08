"""Render a sample multi-venue navigation guide and sanity-check routing, escaping and leave-by times."""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
sys.path.insert(0, ".")
import guide, venues

tz = ZoneInfo("America/Los_Angeles")
t = lambda h, m: datetime(2026, 12, 1, h, m, tzinfo=tz)
items = [
    {"label": "SVS301 Building event-driven apps <script>alert(1)</script>", "start": t(9, 0), "end": t(10, 0), "venue": "Venetian | Level 3 | Lido 3001", "room": "Lido 3001", "source": "reserved", "reservable": True},
    {"label": "AIM302 Agents on AgentCore", "start": t(10, 30), "end": t(11, 30), "venue": "Caesars Forum | Level 1 | Academy 415", "room": "Academy 415", "source": "plan", "reservable": True},
    {"label": "Lunch with the team", "start": t(12, 0), "end": t(12, 45), "venue": "Caesars Forum", "room": None, "source": "personal", "reservable": False},
    {"label": "DEV401 Code talk: Step Functions", "start": t(13, 0), "end": t(14, 0), "venue": "MGM Grand | Level 1 | Room 116", "room": "Room 116", "source": "plan", "reservable": True},
    {"label": "COP205 Observability chalk talk", "start": t(15, 0), "end": t(16, 0), "venue": "Wynn | Lafite 4", "room": "Lafite 4", "source": "plan", "reservable": False},
]
event = {"name": "re:Invent 2026", "eventId": "reinvent2026", "timezone": "America/Los_Angeles", "timezoneAbbreviation": "PST"}
html = guide.build_guide(event, items, start_from="ARIA")
assert "<script>" not in html and "&lt;script&gt;" in html, "label not escaped"
assert "Leave by 8:20 AM" in html, "hotel leg: 30 min unknown + 10 min early"      # ARIA -> Venetian
assert "Leave by 10:00 AM" in html, "Venetian->Forum 20 + 10 early"
assert "Only 15 min between sessions; this move needs about 40 min" in html, "Forum->MGM tight transfer"
assert html.count('class="move') == 5 and "google.com/maps/dir" in html and "maps.apple.com" in html
open("/tmp/evdata/guide-sample.html", "w").write(html)
print("guide ok:", len(html), "bytes")
