// re:Invent Concierge web tier, running as an AWS Lambda Web Function.
// Serves the chat UI, signs the attendee in with AWS Builder ID (paste-back
// PKCE flow), keeps their tokens server-side, and streams chat to AgentCore.

import { createServer } from 'node:http';
import { createHash, randomBytes, randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

import * as auth from './lib/auth.js';
import * as store from './lib/store.js';
import { invokeAgent, AgentAuthError } from './lib/agent.js';
import * as telemetry from './lib/telemetry.js';
import { isEventId } from './lib/validate.js';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const COOKIE = 'rc_sid';
const DEFAULT_EVENT_ID = process.env.DEFAULT_EVENT_ID || 'reinvent2026';
const REFRESH_SKEW_MS = 3 * 60 * 1000;
const MAX_PROMPT = 4000;
const DEV_LOGIN = process.env.DEV_LOGIN === '1' && process.env.STORE === 'memory' && !process.env.AWS_LAMBDA_HTTP_ENDPOINT;

const log = (level, msg, extra = {}) => console.log(JSON.stringify({ level, msg, ...extra }));

// ---- HTTP helpers --------------------------------------------------------------

function cookies(req) {
  return Object.fromEntries((req.headers.cookie || '').split(';').map((c) => c.trim().split('=')).filter(([k, v]) => k && v));
}

function sessionId(req, res) {
  const existing = cookies(req)[COOKIE];
  if (existing && /^[A-Za-z0-9_-]{43}$/.test(existing)) return existing;
  const sid = randomBytes(32).toString('base64url');
  res.setHeader('Set-Cookie', `${COOKIE}=${sid}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${30 * 86400}`);
  return sid;
}

function send(res, status, body, headers = {}) {
  const isJson = typeof body !== 'string' && !Buffer.isBuffer(body);
  res.writeHead(status, {
    'Content-Type': isJson ? 'application/json' : 'text/plain; charset=utf-8',
    'Cache-Control': 'no-store',
    ...SECURITY_HEADERS,
    ...headers,
  });
  res.end(isJson ? JSON.stringify(body) : body);
}

async function readJson(req, limit = 32 * 1024) {
  let size = 0;
  const chunks = [];
  for await (const chunk of req) {
    size += chunk.length;
    if (size > limit) throw new auth.AuthError('Request too large', 413);
    chunks.push(chunk);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}');
  } catch {
    throw new auth.AuthError('Invalid JSON');
  }
}

// Browsers send Origin on cross-site POSTs; reject them (CSRF defence on top of SameSite=Lax).
function sameOrigin(req) {
  const origin = req.headers.origin;
  if (!origin) return true;
  try {
    return new URL(origin).host === req.headers.host;
  } catch {
    return false; // e.g. "Origin: null" from a sandboxed or privacy-restricted context
  }
}

const SECURITY_HEADERS = {
  'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'Strict-Transport-Security': 'max-age=31536000',
};

const STATIC = {
  '/': ['index.html', 'text/html; charset=utf-8'],
  '/app.js': ['app.js', 'text/javascript; charset=utf-8'],
  '/styles.css': ['styles.css', 'text/css; charset=utf-8'],
  '/icon.svg': ['icon.svg', 'image/svg+xml'],
};
const staticCache = new Map();

async function serveStatic(res, file, type) {
  if (!staticCache.has(file)) staticCache.set(file, await readFile(path.join(ROOT, 'public', file)));
  res.writeHead(200, { 'Content-Type': type, 'Cache-Control': file === 'index.html' ? 'no-cache' : 'public, max-age=300', ...SECURITY_HEADERS });
  res.end(staticCache.get(file));
}

// ---- Token lifecycle -------------------------------------------------------------

const inflightRefresh = new Map();

/** Returns a valid access token for this browser session, refreshing it when close to expiry. */
async function accessTokenFor(sid, { force = false } = {}) {
  const session = await store.getSession(sid);
  if (!session) return null;
  if (!force && session.tokens.expiresAt - Date.now() > REFRESH_SKEW_MS) return session.tokens.accessToken;
  if (!inflightRefresh.has(sid)) {
    inflightRefresh.set(sid, (async () => {
      try {
        const tokens = await auth.refresh(session.tokens.refreshToken);
        await store.updateTokens(sid, tokens);
        return tokens.accessToken;
      } catch (err) {
        // Another environment may have refreshed (and rotated) first; re-read once before giving up.
        const again = await store.getSession(sid);
        if (again && again.updatedAt !== session.updatedAt && again.tokens.expiresAt - Date.now() > REFRESH_SKEW_MS) return again.tokens.accessToken;
        log('warn', 'refresh failed; sign-in required', { error: err.message });
        await store.deleteSession(sid);
        return null;
      } finally {
        setTimeout(() => inflightRefresh.delete(sid), 0);
      }
    })());
  }
  return inflightRefresh.get(sid);
}

// ---- Routes -------------------------------------------------------------------------

async function me(req, res, sid) {
  const session = await store.getSession(sid);
  send(res, 200, session ? { signedIn: true, email: session.email, eventId: DEFAULT_EVENT_ID } : { signedIn: false, eventId: DEFAULT_EVENT_ID });
}

async function authStart(req, res, sid) {
  const { url, verifier, state } = auth.startAuthorization();
  await store.savePending(sid, { verifier, state, createdAt: Date.now() });
  send(res, 200, { authorizeUrl: url, redirectUri: auth.OAUTH.redirectUri });
}

async function authComplete(req, res, sid) {
  const { callbackUrl } = await readJson(req);
  const { code, state } = auth.parseCallback(callbackUrl);
  const pending = await store.takePending(sid);
  if (!pending) throw new auth.AuthError('No sign-in in progress (or it took longer than 15 minutes). Start sign-in again.');
  if (pending.state !== state) throw new auth.AuthError('That sign-in link belongs to a different attempt. Start sign-in again.');
  const result = await auth.exchangeCode(code, pending.verifier);
  await store.saveSession(sid, result);
  log('info', 'signed in', { sub: result.sub });
  send(res, 200, { signedIn: true, email: result.email });
}

async function signOut(req, res, sid) {
  const session = await store.getSession(sid);
  if (session) {
    await auth.revoke(session.tokens.refreshToken);
    await store.deleteSession(sid);
  }
  send(res, 200, { signedIn: false, builderIdLogoutUrl: auth.builderIdLogoutUrl() });
}

const HISTORY_TURNS = 20; // messages sent to the agent so a chat can resume after its runtime session ends

async function chat(req, res, sid) {
  const { message, chatId, eventId } = await readJson(req);
  const prompt = String(message || '').trim().slice(0, MAX_PROMPT);
  if (!prompt) return send(res, 400, { error: 'Empty message' });
  if (!/^[A-Za-z0-9-]{8,64}$/.test(String(chatId || ''))) return send(res, 400, { error: 'Invalid chatId' });
  // The event id is interpolated into Events API paths, so only well-formed ids may reach the agent.
  const usedEventId = eventId || DEFAULT_EVENT_ID;
  if (!isEventId(usedEventId)) return send(res, 400, { error: 'Invalid eventId' });
  let token = await accessTokenFor(sid);
  const session = token && (await store.getSession(sid));
  if (!token || !session) return send(res, 401, { error: 'Sign in first' });
  const owner = session.sub;

  // The AgentCore session belongs to the attendee and the chat, so the same chat continues on any device.
  const runtimeSessionId = createHash('sha256').update(`${owner}:${chatId}`).digest('hex');
  const previous = await store.getChat(owner, chatId);
  const history = (previous?.messages || []).slice(-HISTORY_TURNS).map((m) => ({ role: m.role, text: String(m.text || '').slice(0, 4000) }));
  const abort = new AbortController();
  res.on('close', () => abort.abort());

  res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no' });
  const emit = (event) => res.write(`data: ${JSON.stringify(event)}\n\n`);
  const reply = { role: 'assistant', text: '', tools: [], cards: [], at: 0 };
  let firstTokenAt = 0;
  let authRetried = false;
  let usage = null;
  const run = async (accessToken) => {
    for await (const event of invokeAgent({ accessToken, runtimeSessionId, prompt, history, eventId: usedEventId, signal: abort.signal })) {
      let out = event;
      if (event.type === 'calendar' && event.ics) {
        const id = randomUUID();
        await store.saveExport(owner, id, { filename: event.filename, body: event.ics, contentType: 'text/calendar; charset=utf-8', days: 30 });
        out = { type: 'calendar', filename: event.filename, events: event.events, url: `/api/files/${id}` };
      } else if (event.type === 'guide' && event.html) {
        const id = randomUUID();
        // Guides are kept through the event week so they work as a day-of reference.
        await store.saveExport(owner, id, { filename: event.filename, body: event.html, contentType: 'text/html; charset=utf-8', days: 30 });
        out = { type: 'guide', filename: event.filename, title: event.title, stops: event.stops, url: `/api/files/${id}` };
      }
      if (out.type === 'usage') {
        usage = out; // token counts from the agent: recorded below, not sent to the browser
        continue;
      }
      if (out.type === 'text') {
        reply.text += out.data;
        firstTokenAt ||= Date.now();
      }
      else if (out.type === 'tool') reply.tools.push(out.name);
      else if (out.type === 'calendar' || out.type === 'guide') reply.cards.push(out);
      else if (out.type === 'error') reply.error = out.message;
      emit(out);
    }
  };
  const asked = Date.now();
  try {
    try {
      await run(token);
    } catch (err) {
      if (!(err instanceof AgentAuthError)) throw err;
      // Treat a 401 as "refresh once, then retry".
      authRetried = true;
      token = await accessTokenFor(sid, { force: true });
      if (!token) return emit({ type: 'auth', message: 'Your sign-in expired. Please sign in again.' });
      await run(token);
    }
  } catch (err) {
    if (!abort.signal.aborted) {
      log('error', 'chat failed', { error: err.message });
      reply.error = err instanceof AgentAuthError ? 'The agent rejected your sign-in. Sign in again.' : 'The concierge is unavailable right now. Try again in a moment.';
      emit({ type: 'error', message: reply.error });
    }
  } finally {
    const done = Date.now();
    const outcome = {
      'chat.id': chatId,
      'chat.event_id': usedEventId,
      'chat.duration_ms': done - asked,
      'chat.time_to_first_token_ms': firstTokenAt ? firstTokenAt - asked : null,
      'chat.tool_calls': reply.tools.length,
      'chat.tools': [...new Set(reply.tools)].sort().join(',').slice(0, 255),
      'chat.cards': reply.cards.length,
      'chat.history_turns': history.length,
      'chat.prompt_chars': prompt.length,
      'chat.reply_chars': reply.text.length,
      'chat.auth_retried': authRetried,
      'chat.client_aborted': abort.signal.aborted,
      'chat.error': reply.error || null,
      'chat.model': usage?.model || null,
      'chat.input_tokens': usage?.inputTokens ?? null,
      'chat.output_tokens': usage?.outputTokens ?? null,
      'chat.total_tokens': usage?.totalTokens ?? null,
      'enduser.id': createHash('sha256').update(owner).digest('hex').slice(0, 16),
    };
    telemetry.addAttributes(outcome);
    telemetry.recordEvent('ConciergeChat', Object.fromEntries(Object.entries(outcome).map(([k, v]) => [k.replace(/^chat\./, ''), v ?? ''])));
    // Save the exchange even if the browser went away mid-stream, so the answer is there when they come back.
    try {
      reply.at = Date.now();
      const saved = await store.appendToChat(owner, chatId, [{ role: 'user', text: prompt, at: asked }, reply]);
      if (!abort.signal.aborted) emit({ type: 'saved', chatId, title: saved.title });
    } catch (err) {
      log('error', 'saving chat failed', { error: err.message });
    }
    res.end();
  }
}

async function ownerOf(sid) {
  const session = await store.getSession(sid);
  return session?.sub || null;
}

async function listChats(req, res, sid) {
  const owner = await ownerOf(sid);
  if (!owner) return send(res, 401, { error: 'Sign in first' });
  send(res, 200, { chats: await store.listChats(owner) });
}

async function getChat(req, res, sid, chatId) {
  const owner = await ownerOf(sid);
  if (!owner) return send(res, 401, { error: 'Sign in first' });
  const chat = /^[A-Za-z0-9-]{8,64}$/.test(chatId) ? await store.getChat(owner, chatId) : null;
  if (!chat) return send(res, 404, { error: 'This chat no longer exists.' });
  send(res, 200, { chat });
}

async function deleteChat(req, res, sid, chatId) {
  const owner = await ownerOf(sid);
  if (!owner) return send(res, 401, { error: 'Sign in first' });
  if (/^[A-Za-z0-9-]{8,64}$/.test(chatId)) await store.deleteChat(owner, chatId);
  send(res, 200, { deleted: true });
}

// Agent-generated pages never run scripts: everything is escaped at the source and this CSP blocks script anyway.
const GUIDE_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data: https:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";

async function downloadFile(req, res, sid, id, download) {
  const owner = await ownerOf(sid);
  const item = owner && /^[0-9a-f-]{36}$/.test(id) ? await store.getExport(owner, id) : null;
  if (!item) return send(res, 404, 'This file has expired. Ask the concierge to create it again.');
  const filename = item.filename.replace(/[^A-Za-z0-9._-]/g, '-');
  const isHtml = item.contentType.startsWith('text/html');
  res.writeHead(200, {
    'Content-Type': item.contentType,
    'Content-Disposition': `${isHtml && !download ? 'inline' : 'attachment'}; filename="${filename}"`,
    'Cache-Control': 'private, max-age=3600',
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
    ...(isHtml && { 'Content-Security-Policy': GUIDE_CSP }),
  });
  res.end(item.body);
}

// ---- Server -----------------------------------------------------------------------------

const server = createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  const started = Date.now();
  // Name transactions by route (ids collapsed) so New Relic groups them sensibly.
  telemetry.nameTransaction(STATIC[url.pathname] ? 'static' : `${req.method} ${url.pathname.replace(/\/[0-9a-f-]{36}$/, '/:id').replace(/^(\/api\/chats\/)[^/]+$/, '$1:id')}`);
  try {
    if (req.method === 'GET' && STATIC[url.pathname]) {
      telemetry.ignoreTransaction();
      sessionId(req, res);
      return await serveStatic(res, ...STATIC[url.pathname]);
    }
    if (url.pathname === '/healthz') {
      telemetry.ignoreTransaction();
      return send(res, 200, { ok: true });
    }
    const sid = sessionId(req, res);
    if (req.method === 'POST' && !sameOrigin(req)) return send(res, 403, { error: 'Cross-site request refused' });

    if (req.method === 'GET' && url.pathname === '/api/me') return await me(req, res, sid);
    if (req.method === 'POST' && url.pathname === '/auth/start') return await authStart(req, res, sid);
    if (req.method === 'POST' && url.pathname === '/auth/complete') return await authComplete(req, res, sid);
    if (req.method === 'POST' && url.pathname === '/auth/signout') return await signOut(req, res, sid);
    if (req.method === 'POST' && url.pathname === '/api/chat') return await chat(req, res, sid);
    if (req.method === 'POST' && url.pathname === '/auth/dev-login' && DEV_LOGIN) {
      // Local development only: a fake session for exercising the UI against a public event catalog.
      await store.saveSession(sid, { tokens: { accessToken: 'dev', refreshToken: 'dev', expiresAt: Date.now() + 864e5 }, email: 'dev@localhost', sub: 'dev' });
      return send(res, 200, { signedIn: true, email: 'dev@localhost' });
    }
    if (req.method === 'GET' && url.pathname === '/api/chats') return await listChats(req, res, sid);
    const chatPath = url.pathname.match(/^\/api\/chats\/([^/]+)$/);
    if (chatPath && req.method === 'GET') return await getChat(req, res, sid, chatPath[1]);
    if (chatPath && req.method === 'DELETE') {
      if (!sameOrigin(req)) return send(res, 403, { error: 'Cross-site request refused' });
      return await deleteChat(req, res, sid, chatPath[1]);
    }
    const file = url.pathname.match(/^\/api\/files\/([^/]+)$/);
    if (req.method === 'GET' && file) return await downloadFile(req, res, sid, file[1], url.searchParams.has('download'));
    send(res, 404, { error: 'Not found' });
  } catch (err) {
    const status = err instanceof auth.AuthError ? err.status : 500;
    if (status === 500) log('error', 'request failed', { path: url.pathname, error: err.message, stack: err.stack });
    if (!res.headersSent) send(res, status, { error: status === 500 ? 'Something went wrong.' : err.message });
    else res.end();
  } finally {
    if (url.pathname.startsWith('/api') || url.pathname.startsWith('/auth')) {
      log('info', 'request', { method: req.method, path: url.pathname.replace(/[0-9a-f-]{36}$/, ':id'), status: res.statusCode, ms: Date.now() - started });
    }
  }
});

const [host, port] = (process.env.AWS_LAMBDA_HTTP_ENDPOINT || 'localhost:3000').split(':');
server.listen(Number(port), host, () => {
  log('info', 'listening', { host, port });
  // One event per execution environment: Web Functions don't report cold starts to the app, so record them.
  telemetry.recordEvent('ConciergeEnvironment', {
    phase: 'ready',
    startupMs: Math.round(process.uptime() * 1000),
    nodeVersion: process.version,
    region: process.env.AWS_REGION || 'local',
    endpoint: process.env.AWS_LAMBDA_HTTP_ENDPOINT ? 'lambda-web' : 'local',
  });
});

// Lambda sends SIGTERM before shutting an environment down.
process.on('SIGTERM', () => {
  server.close();
  telemetry.flush(800).finally(() => process.exit(0));
});
