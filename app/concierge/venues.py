"""re:Invent 2026 campus knowledge: venues, routes between them, and map links.

Sources: the official "Venues and hotels" page and campus map for re:Invent 2026
(six conference venues; shuttles run continuously between venues that are not
walkable; badge holders ride the Las Vegas Monorail free; a reserved seat is
released if you are not in the room 10 minutes before the start).

Minutes are door-to-door estimates including the walk inside these very large
buildings. Walking steps describe the general route; onsite re:Invent signage and
the AWS Events app have the final word (for example on shuttle stop locations,
which are published onsite). Map links hand off to Google or Apple Maps for
live turn-by-turn directions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlencode

OFFICIAL_CAMPUS_MAP = "https://static.rainfocus.com/awsevents/reinvent2026/static/staticfile/staticfile/CampusMap_1781250393177001i6ru.png"
OFFICIAL_VENUES_PAGE = "https://registration.awsevents.com/flow/awsevents/reinvent2026/venueshotel/page/venuehotel"
ARRIVE_EARLY_MINUTES = 10  # reserved seats are released to walk-ups after this
SAME_VENUE_MINUTES = 10
UNKNOWN_MINUTES = 30


@dataclass(frozen=True)
class Venue:
    name: str
    map_number: int  # number on the official campus map
    address: str
    side: str  # side of Las Vegas Blvd
    aliases: tuple[str, ...]
    overview: str
    monorail: str
    tips: tuple[str, ...] = field(default_factory=tuple)
    official_name: str = ""

    @property
    def maps_query(self) -> str:
        return f"{self.official_name or self.name}, {self.address}"


# North to south, numbered as on the official campus map.
VENUES: dict[str, Venue] = {
    v.name: v
    for v in (
        Venue(
            "Encore", 1, "3121 S Las Vegas Blvd, Las Vegas, NV 89109", "east",
            ("encore",),
            "Northernmost venue. Connected indoors to Wynn.",
            "No station nearby; use the re:Invent shuttle.",
            ("Encore and Wynn are one connected resort: walk between them indoors through the casino.",), "Encore Las Vegas",
        ),
        Venue(
            "Wynn", 2, "3131 S Las Vegas Blvd, Las Vegas, NV 89109", "east",
            ("wynn",),
            "North end of campus, between Encore and Sands Ave.",
            "No station nearby; use the re:Invent shuttle.",
            ("Allow extra time from the Strip entrance to the meeting rooms.",), "Wynn Las Vegas",
        ),
        Venue(
            "Venetian", 3, "3355 S Las Vegas Blvd, Las Vegas, NV 89109", "east",
            ("venetian", "palazzo", "venetian expo", "expo", "sands"),
            "Campus hub, south of Sands Ave. The Venetian, The Palazzo and the Venetian Expo are connected indoors.",
            "Harrah's/The LINQ station, about a 15-minute walk south.",
            ("The Venetian Expo is at the back (east) of the property, a long indoor walk from the Strip entrance.",
             "Many attendees pass through here: build in extra time at peak hours."), "The Venetian Resort",
        ),
        Venue(
            "Caesars Forum", 4, "3911 Koval Ln, Las Vegas, NV 89109", "east (behind The LINQ and Harrah's)",
            ("caesars forum",),
            "Conference-only venue on Koval Ln, east of The LINQ and Harrah's. No hotel rooms.",
            "Harrah's/The LINQ station, a few minutes' walk.",
            ("Reach it from the Strip through Harrah's or The LINQ Promenade and the pedestrian bridge to the Forum.",), "Caesars Forum",
        ),
        Venue(
            "Caesars Palace", 5, "3570 S Las Vegas Blvd, Las Vegas, NV 89109", "west",
            ("caesars palace", "caesars"),
            "Only venue on the west side of the Strip, just north of Flamingo Rd.",
            "Flamingo/Caesars Palace station is across the Strip, about a 10-15 minute walk.",
            ("Crossing the Strip means using the pedestrian bridges; budget the stairs or escalators and crowds.",), "Caesars Palace",
        ),
        Venue(
            "MGM Grand", 6, "3799 S Las Vegas Blvd, Las Vegas, NV 89109", "east (at Tropicana Ave)",
            ("mgm grand",),
            "Southernmost venue at Tropicana Ave, far from the rest of campus.",
            "MGM Grand station, at the back of the property near the conference center.",
            ("Treat any move to or from MGM Grand as a 30-40 minute trip.",
             "The Monorail from Harrah's/The LINQ is a good alternative to the shuttle when traffic on the Strip is heavy."), "MGM Grand Hotel & Casino",
        ),
    )
}

# Official sleeping-room-only hotels: no programming and no re:Invent shuttle service.
SLEEPING_HOTELS = (
    "ARIA", "Bellagio", "Flamingo", "Fontainebleau", "Harrah's", "Horseshoe", "Paris", "Park MGM", "Nomad",
    "Planet Hollywood", "Signature at MGM", "Cosmopolitan", "LINQ", "Treasure Island", "Vdara",
)

_SHUTTLE = "re:Invent shuttle (free with your badge; runs continuously during conference hours)"
_MONORAIL = "Las Vegas Monorail (free with your badge)"


@dataclass(frozen=True)
class Route:
    minutes: int
    mode: str  # walk | shuttle | shuttle or monorail
    steps: tuple[str, ...]
    alternative: str | None = None


def _shuttle_steps(dest: str) -> tuple[str, ...]:
    return (
        "Follow the re:Invent shuttle signs to the shuttle stop (locations are posted onsite and in the AWS Events app).",
        f"Board a shuttle signed for {dest}.",
        f"Follow re:Invent signage from the drop-off to the session rooms at {dest}.",
    )


_WALK = {
    ("Encore", "Wynn"): (10, (
        "Walk through the casino: Encore and Wynn are connected indoors.",
        "Follow re:Invent signage to the meeting rooms at Wynn.",
    )),
    ("Wynn", "Encore"): (10, (
        "Walk through the casino: Wynn and Encore are connected indoors.",
        "Follow re:Invent signage to the meeting rooms at Encore.",
    )),
    ("Wynn", "Venetian"): (15, (
        "Head to the Strip side of Wynn and walk south along Las Vegas Blvd.",
        "Cross Sands Ave (use the pedestrian bridge where available) and enter The Palazzo.",
        "Walk south through The Palazzo into The Venetian, following re:Invent signage.",
    )),
    ("Venetian", "Wynn"): (15, (
        "Walk north through The Venetian into The Palazzo and leave on the Strip side.",
        "Cross Sands Ave (use the pedestrian bridge where available) and walk north to Wynn.",
        "Follow re:Invent signage inside Wynn.",
    )),
    ("Encore", "Venetian"): (20, (
        "Walk through the casino from Encore into Wynn and leave on the Strip side.",
        "Walk south along Las Vegas Blvd, crossing Sands Ave into The Palazzo.",
        "Continue south through The Palazzo into The Venetian, following re:Invent signage.",
    )),
    ("Venetian", "Encore"): (20, (
        "Walk north through The Venetian into The Palazzo and leave on the Strip side.",
        "Cross Sands Ave and walk north into Wynn.",
        "Walk through the casino into Encore and follow re:Invent signage.",
    )),
    ("Venetian", "Caesars Forum"): (20, (
        "Leave The Venetian on the Strip side and walk south along the east side of Las Vegas Blvd.",
        "Turn into Harrah's or The LINQ Promenade.",
        "Follow re:Invent signage east to the pedestrian bridge into Caesars Forum.",
    )),
    ("Caesars Forum", "Venetian"): (20, (
        "Take the pedestrian bridge from Caesars Forum into Harrah's or The LINQ and walk out to the Strip.",
        "Walk north along the east side of Las Vegas Blvd to The Venetian.",
        "Follow re:Invent signage inside The Venetian.",
    )),
    ("Venetian", "Caesars Palace"): (20, (
        "Leave The Venetian on the Strip side.",
        "Cross Las Vegas Blvd to the west side using the pedestrian bridge.",
        "Walk south on the west side to Caesars Palace and follow re:Invent signage inside.",
    )),
    ("Caesars Palace", "Venetian"): (20, (
        "Leave Caesars Palace on the Strip side and walk north on the west side of Las Vegas Blvd.",
        "Cross to the east side using the pedestrian bridge opposite The Venetian.",
        "Follow re:Invent signage inside The Venetian.",
    )),
    ("Caesars Forum", "Caesars Palace"): (20, (
        "Take the pedestrian bridge from Caesars Forum into Harrah's or The LINQ and walk out to the Strip.",
        "Walk south to Flamingo Rd and cross Las Vegas Blvd on the pedestrian bridge to Caesars Palace.",
        "Follow re:Invent signage inside Caesars Palace.",
    )),
    ("Caesars Palace", "Caesars Forum"): (20, (
        "Leave Caesars Palace on the Strip side and cross Las Vegas Blvd on the pedestrian bridge at Flamingo Rd.",
        "Walk north to Harrah's or The LINQ Promenade.",
        "Follow re:Invent signage east to the pedestrian bridge into Caesars Forum.",
    )),
}

# Pairs too far to walk comfortably: shuttle first, with an optional alternative (either direction).
_FAR = {
    frozenset(("Wynn", "Caesars Forum")): (25, "Walk about 30 minutes via The Venetian and The LINQ Promenade."),
    frozenset(("Encore", "Caesars Forum")): (30, None),
    frozenset(("Wynn", "Caesars Palace")): (30, None),
    frozenset(("Encore", "Caesars Palace")): (30, None),
    frozenset(("Wynn", "MGM Grand")): (40, None),
    frozenset(("Encore", "MGM Grand")): (40, None),
    frozenset(("Venetian", "MGM Grand")): (35, f"{_MONORAIL}: walk about 15 minutes to Harrah's/The LINQ station and ride between it and the MGM Grand stop."),
    frozenset(("Caesars Forum", "MGM Grand")): (30, f"{_MONORAIL}: Harrah's/The LINQ station is a few minutes' walk from Caesars Forum; MGM Grand station is at the back of MGM Grand."),
    frozenset(("Caesars Palace", "MGM Grand")): (30, f"{_MONORAIL}: cross the Strip to Flamingo/Caesars Palace station and ride between it and the MGM Grand stop."),
}

# Walkable pairs still get the shuttle as an alternative.
_WALK_ALTERNATIVE = _SHUTTLE + " if you'd rather not walk"


def _route(a: str, b: str) -> Route | None:
    if (a, b) in _WALK:
        minutes, steps = _WALK[(a, b)]
        return Route(minutes, "walk", steps, None if {a, b} == {"Encore", "Wynn"} else _WALK_ALTERNATIVE)
    far = _FAR.get(frozenset((a, b)))
    if far:
        minutes, alternative = far
        return Route(minutes, "shuttle", _shuttle_steps(b), alternative)
    return None


def canonical(place: str | None) -> str | None:
    """Map a catalog venue string (e.g. "Venetian | Level 2 | Titian 2201") to a canonical venue name."""
    if not place:
        return None
    p = place.lower()
    if any(x in p for x in ("park mgm", "signature at mgm")):
        return place  # separate sleeping-room hotels, not the MGM Grand venue
    for name, v in VENUES.items():
        if name.lower() in p or any(a in p for a in v.aliases):
            return name
    return place


def venue(place: str | None) -> Venue | None:
    return VENUES.get(canonical(place) or "")


def is_sleeping_hotel(place: str | None) -> bool:
    p = (place or "").lower()
    return any(h.lower() in p for h in SLEEPING_HOTELS) and venue(place) is None


def transit(a: str | None, b: str | None) -> tuple[int, str]:
    """Estimated (minutes, mode) to get from place a to place b."""
    ca, cb = canonical(a), canonical(b)
    if not ca or not cb:
        return SAME_VENUE_MINUTES, "unknown venue"
    if ca == cb:
        return SAME_VENUE_MINUTES, "same venue"
    hit = _route(ca, cb)
    return (hit.minutes, hit.mode) if hit else (UNKNOWN_MINUTES, "estimate")


def map_links(origin: str, destination: str, mode: str = "walking") -> dict[str, str]:
    """Google and Apple Maps directions links. mode: walking | transit | driving."""
    apple = {"walking": "w", "transit": "r", "driving": "d"}[mode]
    return {
        "googleMaps": "https://www.google.com/maps/dir/?" + urlencode({"api": 1, "origin": origin, "destination": destination, "travelmode": mode}),
        "appleMaps": "https://maps.apple.com/?" + urlencode({"saddr": origin, "daddr": destination, "dirflg": apple}),
    }


def place_query(place: str) -> str:
    v = venue(place)
    return v.maps_query if v else f"{place}, Las Vegas, NV"


def directions(a: str, b: str) -> dict:
    """Full directions between two places (venues, or a sleeping-room hotel and a venue)."""
    va, vb = venue(a), venue(b)
    origin_q, dest_q = place_query(a), place_query(b)
    if va and vb and va.name == vb.name:
        return {"from": va.name, "to": vb.name, "minutes": SAME_VENUE_MINUTES, "mode": "same venue",
                "steps": [f"Stay in {va.name}; follow re:Invent signage to the next room. Large venues can take 10 minutes end to end."]}
    if va and vb:
        route = _route(va.name, vb.name)
        if route is None:
            return {"from": va.name, "to": vb.name, "minutes": UNKNOWN_MINUTES, "mode": "estimate", "steps": ["Use the map links."],
                    "maps": map_links(origin_q, dest_q, "walking")}
        steps = list(route.steps)
        out = {"from": va.name, "to": vb.name, "minutes": route.minutes, "mode": route.mode, "steps": steps,
               "maps": map_links(origin_q, dest_q, "walking" if route.mode == "walk" else "transit")}
        if route.alternative:
            out["alternative"] = route.alternative
        return out
    # At least one end is a hotel or an unknown place: hand off to the map apps.
    out = {"from": va.name if va else a, "to": vb.name if vb else b, "minutes": None, "mode": "walk, rideshare or taxi",
           "steps": ["Use the map links for live directions."], "maps": map_links(origin_q, dest_q, "walking")}
    if is_sleeping_hotel(a) or is_sleeping_hotel(b):
        out["note"] = "Sleeping-room hotels have no re:Invent shuttle service; walk to the nearest venue or take the Monorail (free with your badge) or a rideshare."
    return out


def venue_card(name: str) -> dict | None:
    v = venue(name)
    if not v:
        return None
    return {
        "name": v.name, "officialName": v.official_name, "mapNumber": v.map_number, "address": v.address, "sideOfStrip": v.side,
        "overview": v.overview, "monorail": v.monorail, "tips": list(v.tips),
        "maps": {"googleMaps": "https://www.google.com/maps/search/?" + urlencode({"api": 1, "query": v.maps_query}),
                 "appleMaps": "https://maps.apple.com/?" + urlencode({"q": v.maps_query})},
    }


def notes(place: str | None) -> str | None:
    v = venue(place)
    return v.overview if v else None
