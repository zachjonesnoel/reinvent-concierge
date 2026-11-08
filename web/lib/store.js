// Server-side session store. Tokens are envelope-encrypted with a KMS data key
// before they reach DynamoDB; the browser only ever holds an opaque session id.
//
// STORE=memory keeps everything in process (local development only).

import { createCipheriv, createDecipheriv, randomBytes } from 'node:crypto';
import { gzipSync, gunzipSync } from 'node:zlib';
import { DynamoDBClient, GetItemCommand, PutItemCommand, DeleteItemCommand, UpdateItemCommand } from '@aws-sdk/client-dynamodb';
import { KMSClient, GenerateDataKeyCommand, DecryptCommand } from '@aws-sdk/client-kms';

const TABLE = process.env.TABLE_NAME;
const KEY_ID = process.env.KMS_KEY_ID;
const SESSION_DAYS = 30;
const useMemory = process.env.STORE === 'memory' || !TABLE;

const ddb = useMemory ? null : new DynamoDBClient({});
const kms = useMemory ? null : new KMSClient({});
const memory = new Map();
const localKey = randomBytes(32);
const dataKeyCache = new Map(); // ciphertext(base64) -> plaintext key, avoids a KMS call per request

async function encrypt(obj, { compress = false } = {}) {
  let key, wrapped;
  if (useMemory) {
    key = localKey;
    wrapped = 'local';
  } else {
    const out = await kms.send(new GenerateDataKeyCommand({ KeyId: KEY_ID, KeySpec: 'AES_256', EncryptionContext: { app: 'reinvent-concierge' } }));
    key = Buffer.from(out.Plaintext);
    wrapped = Buffer.from(out.CiphertextBlob).toString('base64');
    dataKeyCache.set(wrapped, key);
  }
  const iv = randomBytes(12);
  const cipher = createCipheriv('aes-256-gcm', key, iv);
  const plain = compress ? gzipSync(Buffer.from(JSON.stringify(obj), 'utf8')) : Buffer.from(JSON.stringify(obj), 'utf8');
  const data = Buffer.concat([cipher.update(plain), cipher.final()]);
  return JSON.stringify({ k: wrapped, iv: iv.toString('base64'), t: cipher.getAuthTag().toString('base64'), d: data.toString('base64'), ...(compress && { z: 1 }) });
}

async function decrypt(blob) {
  const { k, iv, t, d, z } = JSON.parse(blob);
  let key = k === 'local' ? localKey : dataKeyCache.get(k);
  if (!key) {
    const out = await kms.send(new DecryptCommand({ CiphertextBlob: Buffer.from(k, 'base64'), EncryptionContext: { app: 'reinvent-concierge' } }));
    key = Buffer.from(out.Plaintext);
    dataKeyCache.set(k, key);
  }
  const decipher = createDecipheriv('aes-256-gcm', key, Buffer.from(iv, 'base64'));
  decipher.setAuthTag(Buffer.from(t, 'base64'));
  const plain = Buffer.concat([decipher.update(Buffer.from(d, 'base64')), decipher.final()]);
  return JSON.parse((z ? gunzipSync(plain) : plain).toString('utf8'));
}

const ttl = (days) => Math.floor(Date.now() / 1000) + days * 86400;

async function getRaw(pk) {
  if (useMemory) {
    const item = memory.get(pk);
    return item && item.ttl > Date.now() / 1000 ? item : null;
  }
  const out = await ddb.send(new GetItemCommand({ TableName: TABLE, Key: { pk: { S: pk } }, ConsistentRead: true }));
  if (!out.Item || Number(out.Item.ttl?.N || 0) < Date.now() / 1000) return null;
  return Object.fromEntries(Object.entries(out.Item).map(([k, v]) => [k, v.S ?? (v.N !== undefined ? Number(v.N) : v.B)]));
}

async function putRaw(item) {
  if (useMemory) return void memory.set(item.pk, item);
  const Item = Object.fromEntries(
    Object.entries(item).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => [k, typeof v === 'number' ? { N: String(v) } : Buffer.isBuffer(v) ? { B: v } : { S: String(v) }]),
  );
  await ddb.send(new PutItemCommand({ TableName: TABLE, Item }));
}

async function deleteRaw(pk) {
  if (useMemory) return void memory.delete(pk);
  await ddb.send(new DeleteItemCommand({ TableName: TABLE, Key: { pk: { S: pk } } }));
}

// ---- Sign-in state ---------------------------------------------------------

export async function savePending(sid, pending) {
  await putRaw({ pk: `pkce#${sid}`, enc: await encrypt(pending), ttl: ttl(1 / 96) }); // 15 minutes
}

export async function takePending(sid) {
  const item = await getRaw(`pkce#${sid}`);
  if (!item) return null;
  await deleteRaw(`pkce#${sid}`); // single use
  return decrypt(item.enc);
}

// ---- Signed-in sessions ------------------------------------------------------

export async function saveSession(sid, { tokens, email, sub }) {
  await putRaw({ pk: `sess#${sid}`, enc: await encrypt(tokens), email: email || undefined, sub, updatedAt: Date.now(), ttl: ttl(SESSION_DAYS) });
}

export async function updateTokens(sid, tokens) {
  if (useMemory) {
    const item = memory.get(`sess#${sid}`);
    if (item) Object.assign(item, { enc: await encrypt(tokens), updatedAt: Date.now() });
    return;
  }
  await ddb.send(new UpdateItemCommand({
    TableName: TABLE,
    Key: { pk: { S: `sess#${sid}` } },
    UpdateExpression: 'SET enc = :e, updatedAt = :u',
    ConditionExpression: 'attribute_exists(pk)',
    ExpressionAttributeValues: { ':e': { S: await encrypt(tokens) }, ':u': { N: String(Date.now()) } },
  }));
}

export async function getSession(sid) {
  if (!sid) return null;
  const item = await getRaw(`sess#${sid}`);
  if (!item) return null;
  return { email: item.email, sub: item.sub, updatedAt: item.updatedAt, tokens: await decrypt(item.enc) };
}

export async function deleteSession(sid) {
  await deleteRaw(`sess#${sid}`);
}

// ---- Exports (calendar files, navigation guides) ------------------------------------

export async function saveExport(sid, id, { filename, body, contentType, days = 2 }) {
  await putRaw({ pk: `file#${sid}#${id}`, filename, contentType, body: gzipSync(Buffer.from(body, 'utf8')), ttl: ttl(days) });
}

export async function getExport(sid, id) {
  const item = await getRaw(`file#${sid}#${id}`);
  if (!item) return null;
  return { filename: item.filename, contentType: item.contentType, body: gunzipSync(Buffer.from(item.body)).toString('utf8') };
}

// ---- Chat history (per Builder ID, so it follows the attendee across devices) ----------------

const CHAT_DAYS = 90;
const MAX_CHATS = 100;
const MAX_MESSAGES = 120;
const MAX_ITEM_BYTES = 350 * 1024; // DynamoDB items cap at 400 KB

export async function listChats(owner) {
  const item = await getRaw(`chats#${owner}`);
  return item ? decrypt(item.enc) : [];
}

async function saveIndex(owner, chats) {
  await putRaw({ pk: `chats#${owner}`, enc: await encrypt(chats.slice(0, MAX_CHATS), { compress: true }), ttl: ttl(CHAT_DAYS) });
}

export async function getChat(owner, chatId) {
  const item = await getRaw(`chat#${owner}#${chatId}`);
  return item ? decrypt(item.enc) : null;
}

/** Append messages to a chat (creating it if needed) and move it to the top of the index. */
export async function appendToChat(owner, chatId, newMessages) {
  const chat = (await getChat(owner, chatId)) || { id: chatId, title: '', createdAt: Date.now(), messages: [] };
  chat.messages.push(...newMessages);
  chat.messages = chat.messages.slice(-MAX_MESSAGES);
  if (!chat.title) {
    const first = chat.messages.find((m) => m.role === 'user');
    chat.title = (first?.text || 'New chat').replace(/\s+/g, ' ').slice(0, 70);
  }
  chat.updatedAt = Date.now();
  let enc = await encrypt(chat, { compress: true });
  while (Buffer.byteLength(enc) > MAX_ITEM_BYTES && chat.messages.length > 2) {
    chat.messages.splice(0, 2); // drop the oldest exchange until it fits
    enc = await encrypt(chat, { compress: true });
  }
  await putRaw({ pk: `chat#${owner}#${chatId}`, enc, ttl: ttl(CHAT_DAYS) });
  const chats = (await listChats(owner)).filter((c) => c.id !== chatId);
  chats.unshift({ id: chatId, title: chat.title, createdAt: chat.createdAt, updatedAt: chat.updatedAt, count: chat.messages.length });
  await saveIndex(owner, chats);
  return chat;
}

export async function deleteChat(owner, chatId) {
  await deleteRaw(`chat#${owner}#${chatId}`);
  await saveIndex(owner, (await listChats(owner)).filter((c) => c.id !== chatId));
}
