"""In-memory session catalog: caching, keyword search, and "more like this".

The API has no server-side search, so we walk the whole catalog once and
filter locally. A catalog fetched with one attendee's token is only served to
another attendee after a cheap access check with that attendee's own token.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import events_api

CACHE_TTL_SECONDS = 20 * 60
TAXONOMY_FIELDS = ("topics", "services", "areasOfInterest", "tracks", "roles", "industries", "focusAreas", "features", "segments", "customerPersonas")
STOPWORDS = set(
    "a an and are as at be by for from how in into is it its of on or that the this to with your you we our will can learn session sessions using use about what why when".split()
)
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9+#.-]*[a-z0-9+#]|[a-z0-9]", (text or "").lower()) if t not in STOPWORDS]


def session_text(s: dict) -> str:
    parts = [s.get("title", "")] * 3 + [s.get("abbreviation", ""), s.get("abstract", ""), s.get("type", "")]
    for f in TAXONOMY_FIELDS:
        parts.extend((s.get(f) or []) * 2)
    parts.extend(sp.get("name", "") for sp in s.get("speakers") or [])
    return " ".join(p for p in parts if p)


@dataclass
class Catalog:
    event: dict
    sessions: list[dict]
    fetched_at: float
    verified_subjects: set[str] = field(default_factory=set)
    by_id: dict[str, dict] = field(default_factory=dict)
    by_code: dict[str, dict] = field(default_factory=dict)
    vectors: dict[str, dict[str, float]] = field(default_factory=dict)
    idf: dict[str, float] = field(default_factory=dict)

    def __post_init__(self):
        self.by_id = {s["sessionId"]: s for s in self.sessions}
        self.by_code = {s["abbreviation"].upper(): s for s in self.sessions if s.get("abbreviation")}
        docs = {s["sessionId"]: Counter(tokenize(session_text(s))) for s in self.sessions}
        df = Counter(t for tf in docs.values() for t in tf)
        n = max(len(docs), 1)
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}
        self.vectors = {sid: _normalize({t: (1 + math.log(c)) * self.idf[t] for t, c in tf.items()}) for sid, tf in docs.items()}

    @property
    def timezone(self) -> str:
        return self.event.get("timezone") or "UTC"

    def lookup(self, ref: str) -> dict | None:
        """Find a session by sessionId or by its public code (e.g. AIM3315)."""
        ref = (ref or "").strip()
        return self.by_id.get(ref) or self.by_code.get(ref.upper())

    def query_vector(self, text: str) -> dict[str, float]:
        tf = Counter(tokenize(text))
        return _normalize({t: (1 + math.log(c)) * self.idf.get(t, 0.0) for t, c in tf.items() if t in self.idf})


def _normalize(vec: dict[str, float]) -> dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {k: v / norm for k, v in vec.items()}


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


_cache: dict[str, Catalog] = {}
_lock = threading.Lock()


def get_catalog(event_id: str, token: str | None) -> Catalog:
    subject = events_api.token_subject(token)
    with _lock:
        cat = _cache.get(event_id)
        fresh = cat is not None and time.time() - cat.fetched_at < CACHE_TTL_SECONDS
        if fresh and subject in cat.verified_subjects:
            return cat
        event = cat.event if cat else events_api.get_event(event_id)
        if event.get("authenticationRequired") and not token:
            raise events_api.EventsApiError(401, "This event's catalog needs a signed-in, registered attendee.")
        # Public catalogs are read anonymously: the attendee's token is only sent where it is needed.
        read_token = token if event.get("authenticationRequired") else None
        if fresh:
            # Same catalog, new attendee: prove they can read it before serving the cached copy.
            events_api.list_sessions_page(event_id, read_token, include_abstracts=False)
            cat.verified_subjects.add(subject)
            return cat
        sessions = events_api.list_all_sessions(event_id, read_token)
        cat = Catalog(event=event, sessions=sessions, fetched_at=time.time(), verified_subjects={subject})
        _cache[event_id] = cat
        return cat


# ---- Time helpers -----------------------------------------------------------

def session_window(s: dict, default_tz: str) -> tuple[datetime, datetime] | None:
    st = s.get("sessionTime") or {}
    if not st.get("date"):
        return None
    tz = ZoneInfo(st.get("timezone") or default_tz)
    if s.get("isAllDaySession") or not st.get("time"):
        start = datetime.fromisoformat(st["date"]).replace(tzinfo=tz)
        return start, start + timedelta(days=1)
    start = datetime.fromisoformat(f"{st['date']}T{st['time']}").replace(tzinfo=tz)
    try:
        minutes = int(float(st.get("length") or 60))
    except ValueError:
        minutes = 60
    return start, start + timedelta(minutes=minutes)


def start_ts(s: dict, tz: str) -> float:
    window = session_window(s, tz)
    return window[0].timestamp() if window else math.inf


def _hhmm(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    m = re.match(r"^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$", value.lower())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if m.group(3) == "pm" and h < 12:
        h += 12
    if m.group(3) == "am" and h == 12:
        h = 0
    return h, mi


def matches_day(s: dict, day: str | None, tz: str) -> bool:
    if not day:
        return True
    window = session_window(s, tz)
    if not window:
        return False
    day = day.strip().lower()
    if day in WEEKDAYS:
        return window[0].strftime("%A").lower() == day
    return window[0].date().isoformat() == day


# ---- Search -----------------------------------------------------------------

def search(
    cat: Catalog,
    query: str = "",
    day: str | None = None,
    venue: str | None = None,
    session_type: str | None = None,
    level: str | None = None,
    starts_after: str | None = None,
    ends_before: str | None = None,
    speaker: str | None = None,
    reservable_only: bool = False,
    exclude_full: bool = False,
    limit: int = 15,
) -> list[tuple[float, dict]]:
    qvec = cat.query_vector(query) if query else {}
    q_lower = (query or "").strip().lower()
    after, before = _hhmm(starts_after), _hhmm(ends_before)
    results = []
    for s in cat.sessions:
        if not matches_day(s, day, cat.timezone):
            continue
        if venue and venue.lower() not in f"{s.get('venue', '')} {s.get('room', '')}".lower():
            continue
        if session_type and session_type.lower() not in (s.get("type") or "").lower():
            continue
        if level and str(level).strip()[:1] != (s.get("level") or " ")[:1]:
            continue
        if speaker and not any(speaker.lower() in (sp.get("name") or "").lower() for sp in s.get("speakers") or []):
            continue
        if reservable_only and not s.get("isReservable"):
            continue
        if exclude_full and s.get("seatAvailability") == "unavailable":
            continue
        window = session_window(s, cat.timezone)
        if (after or before) and not window:
            continue
        if after and (window[0].hour, window[0].minute) < after:
            continue
        if before and (window[1].hour, window[1].minute) > before and window[1].date() == window[0].date():
            continue
        score = 1.0
        if qvec:
            score = cosine(qvec, cat.vectors.get(s["sessionId"], {}))
            if q_lower and q_lower == (s.get("abbreviation") or "").lower():
                score += 10
            elif q_lower and q_lower in (s.get("title") or "").lower():
                score += 0.5
            if score < 0.05:
                continue
        results.append((score, s))
    results.sort(key=lambda r: (-r[0], start_ts(r[1], cat.timezone)))
    return results[:limit]


def similar(cat: Catalog, seed_text: str, seed: dict | None = None, day: str | None = None, limit: int = 10) -> list[tuple[float, dict]]:
    """Rank sessions by TF-IDF similarity, boosted by overlapping taxonomy tags."""
    qvec = cat.vectors.get(seed["sessionId"]) if seed else cat.query_vector(seed_text)
    if seed and seed_text:
        extra = cat.query_vector(seed_text)
        qvec = _normalize({k: qvec.get(k, 0) + extra.get(k, 0) for k in set(qvec) | set(extra)})
    seed_tags = {t for f in TAXONOMY_FIELDS for t in (seed.get(f) or [])} if seed else set()
    results = []
    for s in cat.sessions:
        if seed and s["sessionId"] == seed["sessionId"]:
            continue
        if not matches_day(s, day, cat.timezone):
            continue
        score = cosine(qvec, cat.vectors.get(s["sessionId"], {}))
        if seed_tags:
            tags = {t for f in TAXONOMY_FIELDS for t in (s.get(f) or [])}
            score += 0.15 * len(seed_tags & tags) / (len(seed_tags | tags) or 1)
        if score > 0.05:
            results.append((score, s))
    results.sort(key=lambda r: -r[0])
    return results[:limit]


def summarize(s: dict, tz: str, with_abstract: bool = False) -> dict:
    """Compact view of a session for the model (keeps the context window small)."""
    window = session_window(s, tz)
    out = {
        "sessionId": s["sessionId"],
        "code": s.get("abbreviation"),
        "title": s.get("title"),
        "type": s.get("type"),
        "level": s.get("level"),
        "when": f"{window[0]:%a %b %d %I:%M %p}-{window[1]:%I:%M %p}" if window and not s.get("isAllDaySession") else (f"{window[0]:%a %b %d} (all day)" if window else None),
        "venue": s.get("venue"),
        "room": s.get("room"),
        "reservable": s.get("isReservable"),
        "seats": s.get("seatAvailability"),
        "speakers": [sp.get("name") for sp in s.get("speakers") or []][:4],
        "topics": (s.get("topics") or []) + (s.get("areasOfInterest") or []),
        "services": (s.get("services") or [])[:6],
    }
    if with_abstract:
        out["abstract"] = s.get("abstract")
        out["tracks"] = s.get("tracks")
        out["roles"] = s.get("roles")
        out["experiences"] = s.get("experiences")
    return {k: v for k, v in out.items() if v not in (None, [], "")}
