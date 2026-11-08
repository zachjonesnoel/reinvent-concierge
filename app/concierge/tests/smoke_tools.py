"""Exercise catalog search, similarity and .ics export against a public catalog (no sign-in needed)."""
import sys, time
sys.path.insert(0, ".")
import catalog, ics, venues

EVENT = sys.argv[1] if len(sys.argv) > 1 else "Summit-NYC-2026"
t = time.time()
cat = catalog.get_catalog(EVENT, None)
print(f"{cat.event['name']}: {len(cat.sessions)} sessions in {time.time()-t:.1f}s, tz={cat.timezone}")

hits = catalog.search(cat, "observability agents", limit=5)
assert hits, "search returned nothing"
for score, s in hits:
    print(f"  {score:.2f} {s.get('abbreviation')} {s['title'][:70]}")

seed = hits[0][1]
sim = catalog.similar(cat, "", seed, limit=3)
print("similar to", seed.get("abbreviation"), [s.get("abbreviation") for _, s in sim])
assert all(s["sessionId"] != seed["sessionId"] for _, s in sim)

by_code = cat.lookup(seed["abbreviation"].lower())
assert by_code is seed, "lookup by code failed"

day = catalog.session_window(seed, cat.timezone)[0].strftime("%A")
assert all(catalog.matches_day(s, day, cat.timezone) for _, s in catalog.search(cat, "", day=day, limit=50))
afternoon = catalog.search(cat, "", starts_after="2pm", limit=200)
assert all(catalog.session_window(s, cat.timezone)[0].hour >= 14 for _, s in afternoon)

text, n = ics.build_calendar(cat.event, [s for _, s in hits], [{"personalTimeId": "p1", "title": "Lunch", "description": "Lunch, with team", "startDateTime": "2026-06-17T12:00:00", "endDateTime": "2026-06-17T12:45:00", "location": "Food court"}])
assert text.startswith("BEGIN:VCALENDAR") and text.count("BEGIN:VEVENT") == n == len(hits) + 1
assert all(len(line.encode()) <= 75 for line in text.split("\r\n")), "unfolded line"
open("/tmp/evdata/test.ics", "w").write(text)
print(f"ics ok: {n} events, {len(text)} bytes")

assert venues.transit("The Venetian | Level 2", "MGM Grand")[0] == 35
assert venues.transit("Wynn", "Encore") == (10, "walk") and venues.transit("Wynn | Lafite 4", "Wynn")[1] == "same venue"
print("all good")
