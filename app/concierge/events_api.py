"""Thin client for the AWS Events API (https://api.awsevents.com).

The access token is the attendee's own Builder ID token, forwarded by the
web tier through AgentCore Runtime. It is only ever sent to api.awsevents.com.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Any
from urllib.parse import quote

import httpx

log = logging.getLogger(__name__)

API_BASE = os.environ.get("EVENTS_API_BASE", "https://api.awsevents.com")
_client = httpx.Client(base_url=API_BASE, timeout=httpx.Timeout(20.0, connect=5.0))


def _seg(value: Any) -> str:
    """Percent-encode one path segment so an id can never add a path, query or fragment."""
    return quote(str(value), safe="")


class EventsApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


def _explain(status: int, body: str) -> str:
    try:
        message = json.loads(body).get("message", "")
    except (ValueError, AttributeError):
        message = ""
    if status == 401:
        return "Not signed in, or the sign-in expired. Ask the user to sign in again from the web app."
    if status == 403:
        if message:
            return f"The signed-in attendee is not registered for this event ({message}). Signing in again won't help; register on the event site first."
        return "Request refused at the edge. Slow down and retry later."
    if status == 404:
        return message or "Not found."
    if status == 409:
        return message or "This operation is closed right now (for example, reservations may not be open yet)."
    return message or body[:300] or f"HTTP {status}"


def request(method: str, path: str, token: str | None = None, *, params=None, body=None, retries: int = 2) -> Any:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(retries + 1):
        resp = _client.request(method, path, headers=headers, params=params, json=body)
        if resp.status_code == 429 and attempt < retries:
            wait = min(int(resp.headers.get("Retry-After", "5") or 5), 30)
            log.info("Throttled on %s %s, waiting %ss", method, path, wait)
            time.sleep(wait)
            continue
        # Only reads are retried on 5xx; writes must be reconciled from GetSchedule instead.
        if resp.status_code in (500, 502, 503, 504) and method == "GET" and attempt < retries:
            time.sleep(1.5 * (attempt + 1))
            continue
        if resp.status_code >= 400:
            raise EventsApiError(resp.status_code, _explain(resp.status_code, resp.text))
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError:
            return None
    raise EventsApiError(429, "Still throttled after retries. Try again in a minute.")


def token_subject(token: str | None) -> str:
    """Return the `sub` claim of a JWT without verifying it (AgentCore already did)."""
    if not token:
        return "anonymous"
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload)).get("sub", "unknown")
    except (IndexError, ValueError):
        return "unknown"


# ---- Operations -------------------------------------------------------------

def list_events(include_past: bool = False) -> list[dict]:
    return request("GET", "/v1/events", params={"includePast": "true"} if include_past else None)["items"]


def get_event(event_id: str) -> dict:
    data = request("GET", f"/v1/events/{_seg(event_id)}")
    return data.get("event", data)


def list_sessions_page(event_id: str, token: str | None, next_token: str | None = None, include_abstracts: bool = True) -> dict:
    params: dict[str, str] = {}
    if next_token:
        params["nextToken"] = next_token
    if not include_abstracts:
        params["includeAbstracts"] = "false"
    return request("GET", f"/v1/events/{_seg(event_id)}/sessions", token, params=params or None)


def list_all_sessions(event_id: str, token: str | None) -> list[dict]:
    sessions: list[dict] = []
    next_token = None
    while True:
        page = list_sessions_page(event_id, token, next_token)
        sessions.extend(page.get("items", []))
        next_token = page.get("nextToken")
        # A short page is not the last page; only an absent nextToken is.
        if not next_token:
            return sessions


def get_session(event_id: str, session_id: str, token: str | None) -> dict:
    return request("GET", f"/v1/events/{_seg(event_id)}/sessions/{_seg(session_id)}", token)["session"]


def get_schedule(event_id: str, token: str) -> dict:
    return request("GET", f"/v1/events/{_seg(event_id)}/schedule", token)["schedule"]


def reserve_sessions(event_id: str, token: str, session_ids: list[str]) -> dict:
    return request("POST", f"/v1/events/{_seg(event_id)}/reservations", token, body={"sessionIds": session_ids}, retries=0)["result"]


def cancel_reservation(event_id: str, token: str, session_id: str) -> None:
    request("DELETE", f"/v1/events/{_seg(event_id)}/reservations/{_seg(session_id)}", token, retries=0)


def add_favorites(event_id: str, token: str, session_ids: list[str]) -> dict:
    return request("POST", f"/v1/events/{_seg(event_id)}/favorites", token, body={"sessionIds": session_ids}, retries=0)["result"]


def remove_favorite(event_id: str, token: str, session_id: str) -> None:
    request("DELETE", f"/v1/events/{_seg(event_id)}/favorites/{_seg(session_id)}", token, retries=0)


def create_personal_time(event_id: str, token: str, entry: dict) -> None:
    request("POST", f"/v1/events/{_seg(event_id)}/personal-time", token, body=entry, retries=0)


def delete_personal_time(event_id: str, token: str, personal_time_id: str) -> None:
    request("DELETE", f"/v1/events/{_seg(event_id)}/personal-time/{_seg(personal_time_id)}", token, retries=0)
