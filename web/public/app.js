// re:Invent Concierge browser client: paste-back sign-in, streaming chat, calendar downloads.
'use strict';

const $ = (id) => document.getElementById(id);
const TOOL_LABELS = {
  list_events: 'Looking up events',
  search_sessions: 'Searching sessions',
  get_session_details: 'Reading session details',
  find_similar_sessions: 'Finding similar sessions',
  venue_guide: 'Checking venues',
  navigation_guide: 'Building navigation guide',
  find_parties: 'Finding evening events',
  check_itinerary: 'Checking the itinerary',
  get_my_schedule: 'Reading your schedule',
  export_calendar: 'Building calendar file',
  add_favorites: 'Adding favorites',
  remove_favorite: 'Removing favorite',
  reserve_sessions: 'Reserving seats',
  cancel_reservation: 'Cancelling reservation',
  add_personal_time: 'Adding personal time',
};


const CHAT_KEY = 'rc_chat';
let chatId = localStorage.getItem(CHAT_KEY) || newChatId();
let busy = false;
let chats = [];

function newChatId() {
  return crypto.randomUUID();
}

function setChatId(id) {
  chatId = id;
  localStorage.setItem(CHAT_KEY, id); // only the id: the conversation itself lives server-side, encrypted
  renderHistory();
}

// ---- Minimal, safe Markdown renderer (escape first, then format) -----------------

function escapeHtml(s) {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function inline(s) {
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`);
  s = s
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>')
    .replace(/(^|\W)_([^_\s][^_]*)_(?=\W|$)/g, '$1<em>$2</em>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

function renderMarkdown(src) {
  const lines = escapeHtml(src).split('\n');
  const out = [];
  let i = 0;
  const isTableSep = (l) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(l);
  const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => inline(c.trim()));
  while (i < lines.length) {
    const line = lines[i];
    if (/^```/.test(line)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      out.push(`<pre><code>${buf.join('\n')}</code></pre>`);
      continue;
    }
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) { out.push(`<h${h[1].length + 1}>${inline(h[2])}</h${h[1].length + 1}>`); i++; continue; }
    if (/^\s*(---|\*\*\*)\s*$/.test(line)) { out.push('<hr>'); i++; continue; }
    if (line.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(cells(lines[i++]));
      out.push(`<div class="table-wrap"><table><thead><tr>${head.map((c) => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
      continue;
    }
    if (/^\s*([-*+]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const items = [];
      while (i < lines.length && /^\s*([-*+]|\d+\.)\s+/.test(lines[i])) {
        let item = lines[i++].replace(/^\s*([-*+]|\d+\.)\s+/, '');
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+\.)\s+/.test(lines[i])) item += ' ' + lines[i++].trim();
        items.push(`<li>${inline(item)}</li>`);
      }
      out.push(ordered ? `<ol>${items.join('')}</ol>` : `<ul>${items.join('')}</ul>`);
      continue;
    }
    if (!line.trim()) { i++; continue; }
    const para = [line];
    i++;
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|\s*([-*+]|\d+\.)\s+)/.test(lines[i]) && !(lines[i].includes('|') && isTableSep(lines[i + 1] || ''))) para.push(lines[i++]);
    out.push(`<p>${inline(para.join('<br>'))}</p>`);
  }
  return out.join('');
}

// ---- API ------------------------------------------------------------------------------

async function api(path, body, method) {
  const resp = await fetch(path, {
    method: method || (body === undefined ? 'GET' : 'POST'),
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: 'same-origin',
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.error || `Request failed (${resp.status})`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

// ---- Views ------------------------------------------------------------------------------

const SEEN_KEY = 'rc_signed_in'; // a hint only, so the right view paints before /api/me answers

function showApp(email) {
  localStorage.setItem(SEEN_KEY, '1');
  $('landing').hidden = true;
  $('signed-out-nav').hidden = true;
  $('app').hidden = false;
  $('account').hidden = false;
  $('account-email').textContent = email || 'Signed in';
}

function showLanding() {
  localStorage.removeItem(SEEN_KEY);
  $('app').hidden = true;
  $('account').hidden = true;
  $('landing').hidden = false;
  $('signed-out-nav').hidden = false;
  closeHistory();
}

function showSigninError(message) {
  const el = $('signin-error');
  el.textContent = message;
  el.hidden = !message;
  if (message) el.scrollIntoView({ block: 'nearest' });
}

async function init() {
  if (localStorage.getItem(SEEN_KEY)) showApp($('account-email').textContent);
  else showLanding();
  let me;
  try {
    me = await api('/api/me');
  } catch {
    me = { signedIn: false };
  }
  if (!me.signedIn) return showLanding();
  showApp(me.email);
  await loadHistory();
  if (chats.some((c) => c.id === chatId)) await openChat(chatId);
  else resetChat();
}

// ---- History ------------------------------------------------------------------------------

function when(ts) {
  const d = new Date(ts);
  const diff = (Date.now() - d) / 1000;
  if (diff < 60) return 'just now';
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400 && new Date().toDateString() === d.toDateString()) return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  return d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
}

async function loadHistory() {
  try {
    chats = (await api('/api/chats')).chats || [];
  } catch (err) {
    if (err.status === 401) return showLanding();
    chats = [];
  }
  renderHistory();
}

function renderHistory() {
  const list = $('history-list');
  list.replaceChildren(...chats.map((c) => {
    const li = document.createElement('li');
    if (c.id === chatId) li.className = 'active';
    const open = document.createElement('button');
    open.type = 'button';
    open.className = 'open';
    open.innerHTML = '<span class="title"></span><span class="when"></span>';
    open.querySelector('.title').textContent = c.title || 'New chat';
    open.querySelector('.when').textContent = when(c.updatedAt);
    open.addEventListener('click', () => openChat(c.id));
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'delete';
    del.setAttribute('aria-label', `Delete chat: ${c.title || 'New chat'}`);
    del.textContent = '×';
    del.addEventListener('click', () => removeChat(c));
    li.append(open, del);
    return li;
  }));
  $('history-empty').hidden = chats.length > 0;
}

async function openChat(id) {
  if (busy) return;
  closeHistory();
  try {
    const { chat } = await api(`/api/chats/${id}`);
    clearMessages();
    setChatId(id);
    for (const m of chat.messages) {
      if (m.role === 'user') addMessage('user').textContent = m.text;
      else renderSavedReply(m);
    }
    const box = $('messages');
    box.scrollTop = box.scrollHeight;
  } catch (err) {
    if (err.status === 401) return showLanding();
    resetChat();
  }
}

async function removeChat(c) {
  if (!confirm(`Delete "${c.title || 'this chat'}"? This can't be undone.`)) return;
  await api(`/api/chats/${c.id}`, undefined, 'DELETE').catch(() => {});
  chats = chats.filter((x) => x.id !== c.id);
  if (c.id === chatId) resetChat();
  renderHistory();
}

function openHistory() {
  $('history').classList.add('open');
  $('scrim').hidden = false;
  $('history-toggle').setAttribute('aria-expanded', 'true');
}

function closeHistory() {
  $('history').classList.remove('open');
  $('scrim').hidden = true;
  $('history-toggle').setAttribute('aria-expanded', 'false');
}

$('history-toggle').addEventListener('click', openHistory);
$('history-close').addEventListener('click', closeHistory);
$('scrim').addEventListener('click', closeHistory);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeHistory(); });

// ---- Sign-in ------------------------------------------------------------------------------

$('start-signin').addEventListener('click', async (e) => {
  const btn = e.currentTarget;
  showSigninError('');
  // Open the tab synchronously so pop-up blockers allow it, then point it at the authorize URL.
  const tab = window.open('about:blank', '_blank');
  btn.disabled = true;
  try {
    const { authorizeUrl, redirectUri } = await api('/auth/start', {});
    $('redirect-hint').textContent = `${redirectUri}?code=…`;
    if (tab) tab.location.href = authorizeUrl;
    else showSigninError('Your browser blocked the sign-in tab. Allow pop-ups for this site and try again.');
    $('callback-url').focus();
  } catch (err) {
    if (tab) tab.close();
    showSigninError(err.message);
  } finally {
    btn.disabled = false;
  }
});

$('complete-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  showSigninError('');
  const button = e.currentTarget.querySelector('button');
  button.disabled = true;
  try {
    const { email } = await api('/auth/complete', { callbackUrl: $('callback-url').value });
    $('callback-url').value = '';
    showApp(email);
    await loadHistory();
    resetChat();
  } catch (err) {
    showSigninError(err.message);
  } finally {
    button.disabled = false;
  }
});

$('sign-out').addEventListener('click', async () => {
  const { builderIdLogoutUrl } = await api('/auth/signout', {}).catch(() => ({}));
  if (builderIdLogoutUrl) {
    const link = $('builder-logout');
    link.href = builderIdLogoutUrl;
    link.hidden = false;
  }
  localStorage.removeItem(CHAT_KEY);
  chats = [];
  clearMessages();
  showLanding();
  showSigninError('');
});

$('new-chat').addEventListener('click', resetChat);
$('history-new').addEventListener('click', () => { resetChat(); closeHistory(); });

function clearMessages() {
  $('messages').querySelectorAll('.msg').forEach((m) => m.remove());
  $('empty').hidden = false;
}

function resetChat() {
  if (busy) return;
  clearMessages();
  setChatId(newChatId());
  $('prompt').focus();
}

// ---- Links: everything opens in a new tab so the chat stays put ---------------------------

document.addEventListener('click', (e) => {
  const a = e.target.closest('a[href]');
  if (!a || a.hasAttribute('download')) return;
  const href = a.getAttribute('href');
  if (!href || href.startsWith('#') || href === '/' || e.defaultPrevented) return; // in-page anchors and the home link
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; // let modified clicks do their own thing
  e.preventDefault();
  window.open(a.href, '_blank', 'noopener');
});

// ---- Chat ----------------------------------------------------------------------------

$('suggestions').addEventListener('click', (e) => {
  if (e.target.tagName === 'BUTTON') {
    $('prompt').value = e.target.textContent;
    $('composer').requestSubmit();
  }
});

const prompt = $('prompt');
prompt.addEventListener('input', () => {
  prompt.style.height = 'auto';
  prompt.style.height = `${Math.min(prompt.scrollHeight, 180)}px`;
});
prompt.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $('composer').requestSubmit();
  }
});

$('composer').addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = prompt.value.trim();
  if (!text || busy) return;
  prompt.value = '';
  prompt.style.height = 'auto';
  await send(text);
});

function addMessage(role) {
  $('empty').hidden = true;
  const el = document.createElement('div');
  el.className = `msg ${role}`;
  $('messages').appendChild(el);
  return el;
}

function scrollToBottom() {
  const m = $('messages');
  if (m.scrollHeight - m.scrollTop - m.clientHeight < 200) m.scrollTop = m.scrollHeight;
}

function replyShell() {
  const reply = addMessage('assistant');
  const activity = document.createElement('div');
  activity.className = 'activity';
  const body = document.createElement('div');
  body.className = 'body';
  const extras = document.createElement('div');
  reply.append(activity, body, extras);
  return { activity, body, extras };
}

function chip(activity, name, done) {
  const el = document.createElement('span');
  el.className = done ? 'chip done' : 'chip live';
  el.textContent = TOOL_LABELS[name] || name;
  activity.appendChild(el);
  return el;
}

function notice(extras, message) {
  const p = document.createElement('p');
  p.className = 'notice';
  p.textContent = message;
  extras.appendChild(p);
}

function card(event) {
  return event.type === 'guide' ? guideCard(event) : calendarCard(event);
}

function renderSavedReply(m) {
  const { activity, body, extras } = replyShell();
  for (const name of m.tools || []) chip(activity, name, true);
  body.innerHTML = renderMarkdown(m.text || '');
  for (const c of m.cards || []) extras.appendChild(card(c));
  if (m.error) notice(extras, m.error);
  if (!m.text && !(m.cards || []).length && !m.error) body.textContent = 'No response.';
}

function guideCard(event) {
  const wrap = document.createElement('div');
  wrap.innerHTML = `
    <div class="calendar-card guide-card">
      <div class="cal-icon guide-icon" aria-hidden="true"><svg viewBox="0 0 24 24" width="26" height="26"><path fill="currentColor" d="M15 4.5 9 2.4 3 4.6v17l6-2.2 6 2.1 6-2.2v-17zM10 4.8l4 1.4v13l-4-1.4zM5 6l3-1.1v13l-3 1.1zm14 12-3 1.1v-13L19 5z"/></svg></div>
      <div class="cal-info"><strong></strong><span></span></div>
      <a class="button gold small" target="_blank" rel="noopener">Open guide</a>
    </div>
    <p class="import-help">Route map, leave-by times and step-by-step directions. Add it to your home screen or <a class="dl" target="_blank" rel="noopener">download it</a> to keep it offline.</p>`;
  wrap.querySelector('strong').textContent = event.title || 'Navigation guide';
  wrap.querySelector('.cal-info span').textContent = `${event.stops} ${event.stops === 1 ? 'stop' : 'stops'} · map + directions`;
  wrap.querySelector('a.button').href = event.url;
  const dl = wrap.querySelector('a.dl');
  dl.href = `${event.url}?download=1`;
  dl.setAttribute('download', event.filename);
  return wrap;
}

function calendarCard(event) {
  const wrap = document.createElement('div');
  const now = new Date();
  wrap.innerHTML = `
    <div class="calendar-card">
      <div class="cal-icon"><b>${now.toLocaleString('en', { month: 'short' }).toUpperCase()}</b><i>${event.events}</i></div>
      <div class="cal-info"><strong></strong><span>${event.events} calendar ${event.events === 1 ? 'event' : 'events'} · .ics</span></div>
      <a class="button gold small" download target="_blank" rel="noopener">Download</a>
    </div>
    <details class="import-help"><summary>How to import</summary>
      <p><b>Google Calendar:</b> Settings → Import &amp; export → Import, pick the file and calendar.<br>
      <b>Outlook:</b> Calendar → Add calendar → Upload from file.<br>
      <b>Apple Calendar / iPhone:</b> open the downloaded file and choose Add All.</p>
    </details>`;
  wrap.querySelector('strong').textContent = event.filename;
  const link = wrap.querySelector('a');
  link.href = event.url;
  link.setAttribute('download', event.filename);
  return wrap;
}

async function send(text) {
  busy = true;
  $('send').disabled = true;
  addMessage('user').textContent = text;
  const { activity, body, extras } = replyShell();
  body.innerHTML = '<span class="typing"><span></span><span></span><span></span></span>';
  scrollToBottom();

  let markdown = '';
  let pending = false;
  let liveChip = null;
  const render = () => {
    pending = false;
    body.innerHTML = renderMarkdown(markdown);
    scrollToBottom();
  };
  const settleChip = () => {
    if (liveChip) liveChip.className = 'chip done';
    liveChip = null;
  };

  try {
    const resp = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin',
      body: JSON.stringify({ message: text, chatId }),
    });
    if (resp.status === 401) {
      showLanding();
      showSigninError('Your sign-in expired. Sign in again; your chats are saved.');
      return;
    }
    if (!resp.ok || !resp.body) throw new Error((await resp.json().catch(() => ({}))).error || `Request failed (${resp.status})`);
    const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let idx;
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        const data = frame.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim()).join('');
        if (!data) continue;
        const event = JSON.parse(data);
        if (event.type === 'text') {
          settleChip();
          markdown += event.data;
          if (!pending) { pending = true; requestAnimationFrame(render); }
        } else if (event.type === 'tool') {
          settleChip();
          liveChip = chip(activity, event.name, false);
          if (!markdown) body.innerHTML = '<span class="typing"><span></span><span></span><span></span></span>';
          markdown += markdown && !markdown.endsWith('\n') ? '\n\n' : '';
        } else if (event.type === 'calendar' || event.type === 'guide') {
          extras.appendChild(card(event));
        } else if (event.type === 'saved') {
          const existing = chats.find((c) => c.id === event.chatId);
          if (existing) Object.assign(existing, { title: event.title, updatedAt: Date.now() });
          chats = [existing || { id: event.chatId, title: event.title, updatedAt: Date.now() }, ...chats.filter((c) => c.id !== event.chatId)];
          renderHistory();
        } else if (event.type === 'error' || event.type === 'auth') {
          notice(extras, event.message);
          if (event.type === 'auth') setTimeout(showLanding, 1500);
        }
      }
    }
  } catch (err) {
    notice(extras, err.message || 'The request failed. Check your connection and try again.');
  } finally {
    settleChip();
    render();
    if (!markdown.trim() && !extras.childElementCount) body.textContent = 'No response.';
    busy = false;
    $('send').disabled = false;
    scrollToBottom();
  }
}

init();
