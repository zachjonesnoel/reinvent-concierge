"""Time parsing edge cases, a live fetch of the parties page, and party export into .ics / guide."""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
sys.path.insert(0, ".")
import guide, ics, parties

day = datetime(2026, 12, 1, tzinfo=ZoneInfo("America/Los_Angeles"))
cases = {
    "2:30–7PM": ("14:30", "19:00"), "10–11:30AM": ("10:00", "11:30"), "12–1:30PM": ("12:00", "13:30"),
    "11–1PM": ("11:00", "13:00"), "7PM–1AM": ("19:00", "01:00"), "7:30PM–12AM Shuttles 7PM": ("19:30", "00:00"),
    "6PM–": ("18:00", "21:00"), "Noon–3PM": ("12:00", "15:00"), "7–8:25AM": ("07:00", "08:25"),
}
for text, (s, e) in cases.items():
    start, end = parties.parse_time_range(text, day)
    assert (f"{start:%H:%M}", f"{end:%H:%M}") == (s, e), (text, start, end)
assert parties.parse_time_range("Evening", day) == (None, None)

ps = parties.get_parties()
print(f"live: {len(ps)} events, {sum(1 for p in ps if p['start'])} with times")
tue = [p for p in ps if p["day"] == "Tuesday" and p["start"] and p["start"].hour >= 17]
assert tue, "no Tuesday evening events"
p = tue[0]
assert parties.lookup(p["id"]) is p
summary = parties.summarize(p, "Venetian")
assert summary["id"] == p["id"] and "getThere" in summary
print("sample:", summary["when"], "|", summary["name"][:50], "|", summary["location"], "|", summary.get("getThere", {}).get("minutes"))

text, n = ics.build_calendar({"name": "re:Invent 2026", "eventId": "reinvent2026", "timezone": "America/Los_Angeles"}, [], [{
    "personalTimeId": p["id"], "title": f"🎉 {p['name']}", "location": p["location"],
    "startDateTime": f"{p['start']:%Y-%m-%dT%H:%M:%S}", "endDateTime": f"{p['end']:%Y-%m-%dT%H:%M:%S}",
    "description": "x", "categories": ["Evening event"], "url": p["rsvp"]}])
assert n == 1 and "CATEGORIES:Evening event" in text and (not (p["rsvp"] or "").startswith("https://") or "URL:" in text)
html = guide.build_guide({"name": "re:Invent 2026", "timezone": "America/Los_Angeles"}, [
    {"label": "AIM302 Agents", "start": p["start"].replace(hour=15), "end": p["start"].replace(hour=16), "venue": "Caesars Forum", "room": "Academy 415", "source": "plan", "reservable": True},
    {"label": f"{p['name']} ({p['sponsor']})", "start": p["start"], "end": p["end"], "venue": p["location"], "room": None, "source": "party", "reservable": False, "url": p["rsvp"]},
])
assert "Evening event" in html and ("RSVP / details" in html or not (p["rsvp"] or "").startswith("https://"))
print("parties ok")
