import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { startAuthorization, parseCallback, builderIdLogoutUrl, OAUTH } from '../lib/auth.js';

test('authorization URL carries a valid S256 PKCE challenge and the loopback redirect', () => {
  const { url, verifier, state } = startAuthorization();
  const u = new URL(url);
  assert.equal(u.origin + u.pathname, OAUTH.authorize);
  assert.match(verifier, /^[A-Za-z0-9_-]{43,128}$/);
  assert.equal(u.searchParams.get('code_challenge'), createHash('sha256').update(verifier).digest('base64url'));
  assert.equal(u.searchParams.get('code_challenge_method'), 'S256');
  assert.equal(u.searchParams.get('identity_provider'), 'AWSBuilderID');
  assert.equal(u.searchParams.get('redirect_uri'), 'http://localhost:8489/callback');
  assert.equal(u.searchParams.get('state'), state);
});

test('parseCallback accepts a full URL, a bare query string, and rejects junk', () => {
  assert.deepEqual(parseCallback('http://localhost:8489/callback?code=abc&state=xyz'), { code: 'abc', state: 'xyz' });
  assert.deepEqual(parseCallback('  ?code=abc&state=xyz '), { code: 'abc', state: 'xyz' });
  assert.deepEqual(parseCallback('localhost:8489/callback?code=abc&state=xyz'), { code: 'abc', state: 'xyz' });
  assert.throws(() => parseCallback('hello'), /does not look like/);
  assert.throws(() => parseCallback('http://localhost:8489/callback?error=access_denied&error_description=nope'), /nope/);
});

test('Builder ID logout nests the brokering logout URL', () => {
  const outer = new URL(builderIdLogoutUrl());
  const inner = new URL(outer.searchParams.get('redirect_uri'));
  assert.equal(inner.searchParams.get('logout_uri'), 'http://localhost:8489/logout');
});

test('the OAuth server accepts our redirect URI (live check)', { skip: !process.env.LIVE }, async () => {
  const resp = await fetch(startAuthorization().url, { redirect: 'manual' });
  assert.equal(resp.status, 302);
  assert.doesNotMatch(resp.headers.get('location'), /error=/);
});
