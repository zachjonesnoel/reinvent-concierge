// Input validators shared by the web tier. Keep these in step with the agent's check in app/concierge/main.py.

// Events API event ids look like "reinvent2026" or "Summit-NYC-2026". Anything else is rejected before it can be
// interpolated into an Events API path.
export const EVENT_ID_RE = /^[A-Za-z0-9][A-Za-z0-9-]{1,63}$/;

export function isEventId(value) {
  return typeof value === 'string' && EVENT_ID_RE.test(value);
}
