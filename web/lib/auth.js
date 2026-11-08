// AWS Builder ID sign-in for the AWS Events API (OAuth 2.0 authorization code + PKCE).
//
// The Events API only registers loopback redirect URIs (localhost:8484-8489), and
// rejects hosted callbacks with redirect_mismatch. So this hosted app uses a
// "paste-back" flow: it starts the authorization request with a loopback
// redirect, the attendee signs in, their browser lands on the (unreachable)
// localhost URL, and they paste that URL back into the app. The PKCE verifier
// never leaves the server, so a leaked code alone cannot be redeemed.

import { createHash, randomBytes } from 'node:crypto';

export const OAUTH = {
  authorize: 'https://oauth.awsevents.com/oauth2/authorize',
  token: 'https://oauth.awsevents.com/oauth2/token',
  revoke: 'https://oauth.awsevents.com/oauth2/revoke',
  logout: 'https://oauth.awsevents.com/logout',
  builderIdLogout: 'https://idp.awsevents.com/oidc/logout',
  clientId: '7vmom55m1qstvq8i71ph127bfq',
  scope: 'openid email events/access',
  // 8489 rather than 8484 so a local MCP client waiting on 8484 can't swallow the code.
  redirectUri: process.env.REDIRECT_URI || 'http://localhost:8489/callback',
};

const b64url = (buf) => buf.toString('base64url');

export function startAuthorization() {
  const verifier = b64url(randomBytes(48)); // 64 chars from the unreserved set
  const challenge = b64url(createHash('sha256').update(verifier).digest());
  const state = b64url(randomBytes(24));
  const url = new URL(OAUTH.authorize);
  url.search = new URLSearchParams({
    response_type: 'code',
    client_id: OAUTH.clientId,
    redirect_uri: OAUTH.redirectUri,
    scope: OAUTH.scope,
    identity_provider: 'AWSBuilderID',
    code_challenge: challenge,
    code_challenge_method: 'S256',
    state,
  }).toString();
  return { url: url.toString(), verifier, state };
}

/** Extract code and state from whatever the user pasted: the full URL, or just the query string. */
export function parseCallback(pasted) {
  const text = String(pasted || '').trim();
  let params;
  try {
    params = new URL(text).searchParams;
  } catch {
    params = new URLSearchParams(text.replace(/^[^?]*\?/, ''));
  }
  if (params.get('error')) throw new AuthError(`Sign-in failed: ${params.get('error_description') || params.get('error')}`);
  const code = params.get('code');
  const state = params.get('state');
  if (!code || !state) throw new AuthError('That does not look like the sign-in address. Copy the full address of the page you landed on after signing in (it starts with http://localhost).');
  return { code, state };
}

export class AuthError extends Error {
  constructor(message, status = 400) {
    super(message);
    this.status = status;
  }
}

async function tokenRequest(form) {
  const resp = await fetch(OAUTH.token, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ client_id: OAUTH.clientId, ...form }),
  });
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new AuthError(body.error === 'invalid_grant' ? 'The sign-in code expired or was already used. Start sign-in again.' : `Token request failed (${body.error || resp.status}).`, resp.status === 400 ? 400 : 502);
  return body;
}

export function decodeJwt(jwt) {
  try {
    return JSON.parse(Buffer.from(jwt.split('.')[1], 'base64url').toString('utf8'));
  } catch {
    return {};
  }
}

function toTokenSet(body, previousRefresh) {
  return {
    accessToken: body.access_token,
    // The refresh grant may or may not rotate the refresh token; keep the old one if not.
    refreshToken: body.refresh_token || previousRefresh,
    expiresAt: Date.now() + (Number(body.expires_in) || 3600) * 1000,
  };
}

export async function exchangeCode(code, verifier) {
  const body = await tokenRequest({ grant_type: 'authorization_code', redirect_uri: OAUTH.redirectUri, code, code_verifier: verifier });
  const id = decodeJwt(body.id_token || '');
  return { tokens: toTokenSet(body), email: id.email || null, sub: id.sub || decodeJwt(body.access_token).sub };
}

export async function refresh(refreshToken) {
  const body = await tokenRequest({ grant_type: 'refresh_token', refresh_token: refreshToken });
  return toTokenSet(body, refreshToken);
}

export async function revoke(refreshToken) {
  await fetch(OAUTH.revoke, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({ client_id: OAUTH.clientId, token: refreshToken }),
  }).catch(() => {});
}

/** URL that ends both the brokering session and the Builder ID browser session. */
export function builderIdLogoutUrl() {
  const inner = new URL(OAUTH.logout);
  inner.search = new URLSearchParams({ client_id: OAUTH.clientId, logout_uri: OAUTH.redirectUri.replace(/\/callback$/, '/logout') }).toString();
  return `${OAUTH.builderIdLogout}?redirect_uri=${encodeURIComponent(inner.toString())}`;
}
