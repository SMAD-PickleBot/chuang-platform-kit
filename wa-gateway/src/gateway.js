// The WhatsApp gateway: GREEN-API's REST shapes over Baileys (WhiskeySockets/Baileys, WhatsApp's multi-device
// protocol, no browser), linked as one device of the host's own WhatsApp number. A host on the kit's Python
// `wa_gateway` module points WA_GATEWAY_URL here and changes nothing else (README.md).
//
// Configuration, all from the environment (nothing project-specific in code):
//   WA_GATEWAY_INSTANCE       the instance id callers put in the path (`/waInstance<id>/...`); unset, any id is taken
//   WA_GATEWAY_TOKEN          the token callers put in the path; a request with another is refused, 401
//   WA_GATEWAY_TOKEN_ALSO     a second value taken beside it while the token is rotated (the new one first, then
//                             the old); unset, only WA_GATEWAY_TOKEN is taken
//   WA_GATEWAY_PORT           default 8790; WA_GATEWAY_BIND default 127.0.0.1 (a host that must reach it from a
//                             container binds 0.0.0.0 on a private network, never a public address)
//   WA_GATEWAY_DIR            the device's keys and the journal; default ~/.wa-gateway. Whoever holds it can read and
//                             send as the account: never in a repo, a log or a copy
//   WA_GATEWAY_WEBHOOK_URL    where incoming events go, in GREEN-API's webhook JSON (none: not posted)
//   WA_GATEWAY_WEBHOOK_TOKEN  sent as `Authorization: Bearer <it>`, as GREEN-API sends its webhook token
//   WA_GATEWAY_PAIR           the account's number (digits): link by an 8-letter code, written to <dir>/link-code.txt
//   WA_GATEWAY_MEDIA_URL      the gateway's own address for incoming files (`<it>/media/<id>`); none: no downloadUrl
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const http = require('http');
const pino = require('pino');
const {
  default: makeWASocket, DisconnectReason, fetchLatestBaileysVersion, Browsers,
  downloadMediaMessage,
} = require('baileys');
const shapes = require('./shapes');
const { Journal } = require('./journal');
const { session } = require('./session');

const CONF = {
  instance: process.env.WA_GATEWAY_INSTANCE || '',
  token: process.env.WA_GATEWAY_TOKEN || '',
  tokenAlso: process.env.WA_GATEWAY_TOKEN_ALSO || '',
  port: Number(process.env.WA_GATEWAY_PORT) || 8790,
  bind: process.env.WA_GATEWAY_BIND || '127.0.0.1',
  dir: process.env.WA_GATEWAY_DIR || path.join(os.homedir(), '.wa-gateway'),
  webhook: process.env.WA_GATEWAY_WEBHOOK_URL || '',
  webhookToken: process.env.WA_GATEWAY_WEBHOOK_TOKEN || '',
  pair: (process.env.WA_GATEWAY_PAIR || '').replace(/\D/g, ''),
  mediaUrl: (process.env.WA_GATEWAY_MEDIA_URL || '').replace(/\/$/, ''),
};
const log = pino({ level: process.env.WA_GATEWAY_LOG || 'info' });
// Errors to Sentry (SMADPickleBot #3016); with no SENTRY_DSN every report does nothing. Never a chat id or words.
const sentry = require('./sentry').reporter();

// Whether `given` is the gateway's token or its second value during a rotation, each compared in constant time.
function tokenFits(given) {
  const crypto = require('crypto');
  const digest = (text) => crypto.createHash('sha256').update(String(text)).digest();
  let fits = false;
  for (const known of [CONF.token, CONF.tokenAlso]) {
    if (known && crypto.timingSafeEqual(digest(given), digest(known))) fits = true;
  }
  return fits;
}
const masked = (s) => String(s || '').replace(/\d(?=\d{4})/g, '*');

const state = { sock: null, connection: 'close', wid: '', sentIds: new Set(), started: Date.now() };
const unread = require('./undecrypted').tracker(log);
// Whether a closed link is an alarm (SMADPickleBot #3068): down a minute, or dropping again and again; one close is not.
const link = require('./link');
const linkWatch = new link.LinkWatch({ log, report: (name, extra) => sentry.capture(name, extra) });
setInterval(() => unread.sweep(), 30000).unref();   // a message no retry brought in two minutes is said at error
const journal = new Journal(path.join(CONF.dir, 'journal.json'));

// --- the socket -------------------------------------------------------------------------------------------------

let store = null;   // the device's keys (session.js), opened once and kept through every reconnect

async function start() {
  fs.mkdirSync(CONF.dir, { recursive: true });
  store = store || await session(CONF.dir, log);
  const { state: auth, saveCreds } = store;
  const { version } = await fetchLatestBaileysVersion();
  let asked = false;
  const sock = makeWASocket({
    version, auth, logger: log.child({ module: 'baileys' }, { level: 'warn' }),
    browser: Browsers.macOS('Chrome'),   // a link code is refused for a browser name WhatsApp does not know
    syncFullHistory: false, markOnlineOnConnect: false,
    getMessage: async (key) => journal.content(key.id),   // a device's resend request reads what we sent
  });
  state.sock = sock;
  sock.ev.on('creds.update', saveCreds);
  sock.ev.on('connection.update', async ({ connection, lastDisconnect, qr }) => {
    if (qr && CONF.pair && !asked && !auth.creds.registered) {
      asked = true;
      const code = await sock.requestPairingCode(CONF.pair);
      fs.writeFileSync(path.join(CONF.dir, 'link-code.txt'), `${code}\n`);
      log.info('a link code is ready in link-code.txt: Linked devices, Link a device, Link with phone number instead');
    } else if (qr && !CONF.pair) {
      log.warn('not linked: set WA_GATEWAY_PAIR to the account number to link by code');
    }
    const code = connection === 'close' ? lastDisconnect?.error?.output?.statusCode : undefined;
    if (connection) {
      // A logout is its own state: a plain close is reconnected from below and reads as `starting` (#2919).
      state.connection = code === DisconnectReason.loggedOut ? 'loggedOut' : connection;
      if (connection === 'open') {
        state.wid = sock.user?.id || '';
        linkWatch.opened();
        store.settled();
      }
      post(shapes.stateWebhook(state.connection, { instance: CONF.instance, wid: state.wid }));
      log.info({ connection, as: masked(state.wid) }, 'connection');
    }
    if (connection === 'close') {
      if (code === DisconnectReason.loggedOut) {
        log.error('logged out by the phone: link again (stop, move session.db and its -wal and -shm aside, then start with WA_GATEWAY_PAIR)');
        sentry.capture('logged out by the phone: the gateway must be linked again');
        return;
      }
      const wait = linkWatch.closed(code);   // 3 s; minutes when WhatsApp refuses the account (#3112)
      log.warn({ code, wait_s: Math.round(wait / 1000) }, `connection closed; reconnecting in ${Math.round(wait / 1000)} s`);
      setTimeout(() => start().catch((e) => log.error({ err: e.message }, 'reconnect failed')), wait);
    }
  });
  sock.ev.on('contacts.upsert', (cs) => journal.contacts(cs));
  sock.ev.on('contacts.update', (cs) => journal.contacts(cs));
  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    for (const m of messages) unread.see(m);   // what could not be decrypted, and what a retry then brought
    if (type !== 'notify') return;   // 'append' is history the phone syncs
    for (const m of messages) {
      if (!m.message || m.key?.remoteJid === 'status@broadcast') continue;
      const ours = Boolean(m.key?.fromMe && state.sentIds.has(m.key.id));
      journal.add(m, ours);
      const media = await mediaFor(m);
      const hook = shapes.webhookFor(m, { instance: CONF.instance, wid: state.wid, sentByGateway: ours, media });
      if (hook) post(hook);
    }
  });
}

async function mediaFor(m) {
  if (!CONF.mediaUrl) return {};
  const body = m.message || {};
  const has = body.imageMessage || body.documentMessage || body.videoMessage || body.audioMessage || body.stickerMessage;
  if (!has) return {};
  try {
    const buf = await downloadMediaMessage(m, 'buffer', {});
    fs.mkdirSync(path.join(CONF.dir, 'media'), { recursive: true });
    fs.writeFileSync(path.join(CONF.dir, 'media', m.key.id), buf);
    return { downloadUrl: `${CONF.mediaUrl}/media/${encodeURIComponent(m.key.id)}` };
  } catch (e) {
    log.warn({ err: e.message }, 'a file could not be downloaded');
    return {};
  }
}

// --- the webhook ------------------------------------------------------------------------------------------------

async function post(body) {
  if (!CONF.webhook || !body) return;
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      const r = await fetch(CONF.webhook, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(CONF.webhookToken ? { Authorization: `Bearer ${CONF.webhookToken}` } : {}) },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(15000),
      });
      if (r.ok) return;
      log.warn({ status: r.status, type: body.typeWebhook, attempt }, 'webhook refused');
      if (r.status < 500 && r.status !== 429) return;
    } catch (e) {
      log.warn({ err: e.message, type: body.typeWebhook, attempt }, 'webhook unreachable');
    }
    await new Promise((res) => setTimeout(res, attempt * 2000));
  }
  log.error({ type: body.typeWebhook, id: body.idMessage }, 'webhook lost an event after 3 tries');
  sentry.capture('webhook lost an event after 3 tries', { tags: { type: String(body.typeWebhook || '') } });
}

// --- why a call was refused ---------------------------------------------------------------------------------------

/** What a refused call says in the log (SMADPickleBot #3013): the error's message, its status when it carries one
 *  (Baileys' Boom), WhatsApp's own answer when Baileys attached it (`data`, the stanza, its bytes named and not
 *  shown), and the first frames of the stack, which name the step that failed. Never a chat id: every run of six or
 *  more digits is cut, in all of them. On 12/7/26 37 sends were refused as "bad-request" and the log held that word
 *  alone, so the step WhatsApp refused could not be told. */
function why(e) {
  const scrub = (s) => String(s == null ? '' : s).replace(/\d{6,}/g, '<n>');
  const bytes = (k, v) => ((v && v.type === 'Buffer') || v instanceof Uint8Array ? '<bytes>' : v);
  const out = { err: scrub(e && e.message) };
  const code = e && e.output && e.output.statusCode;
  if (code) out.code = code;
  if (e && e.data && typeof e.data === 'object') {
    try { out.answer = scrub(JSON.stringify(e.data, bytes)).slice(0, 600); } catch (_) { out.answer = 'unreadable'; }
  } else if (e && e.data != null) {
    out.answer = scrub(e.data).slice(0, 200);
  }
  if (e && e.stack) out.stack = scrub(e.stack).split('\n').slice(1, 7).map((l) => l.trim());
  return out;
}

// --- carrying out a plan -----------------------------------------------------------------------------------------

async function carry(plan) {
  const sock = state.sock;
  const needsSocket = plan.op !== 'state';
  if (needsSocket && (!sock || state.connection !== 'open')) throw Object.assign(new Error('not connected'), { status: 503 });
  switch (plan.op) {
    case 'send': {
      const opts = plan.quoted ? { quoted: journal.raw(plan.quoted) } : {};
      if (plan.quoted && !opts.quoted) delete opts.quoted;
      const sent = await sock.sendMessage(plan.jid, plan.content, opts);
      state.sentIds.add(sent.key.id);
      journal.add(sent, true);
      return { idMessage: sent.key.id };
    }
    case 'react': {
      const key = journal.key(plan.id, plan.jid);
      await sock.sendMessage(plan.jid, { react: { text: plan.text, key } });
      return { sendReaction: true };
    }
    case 'edit': {
      const key = journal.key(plan.id, plan.jid);
      const sent = await sock.sendMessage(plan.jid, { text: plan.text, edit: key,
        ...(plan.mentions ? { mentions: plan.mentions } : {}), ...(plan.mentionAll ? { mentionAll: true } : {}) });
      return { idMessage: sent?.key?.id || plan.id };
    }
    case 'delete': {
      const key = journal.key(plan.id, plan.jid);
      await sock.sendMessage(plan.jid, { delete: key });
      return null;   // GREEN-API answers a delete 200 with no body
    }
    case 'group':
      return shapes.groupData(await sock.groupMetadata(plan.jid));
    case 'participants': {
      const [r] = await sock.groupParticipantsUpdate(plan.jid, [plan.who], plan.action);
      const ok = String(r?.status) === '200';
      return plan.action === 'add' ? { addParticipant: ok } : { removeParticipant: ok };
    }
    case 'contact': {
      const [r] = await sock.onWhatsApp(plan.jid.split('@')[0]);
      const c = journal.contact(plan.jid) || {};
      return {
        avatar: '', name: c.notify || c.name || '', contactName: c.name || '', email: '', category: '',
        description: '', products: [], chatId: shapes.toChatId(plan.jid), lastSeen: null,
        isArchive: false, isDisappearing: false, isMute: false, messageExpiration: 0, muteExpiration: null,
        isBusiness: false, exists: Boolean(r?.exists),
      };
    }
    case 'state':
      return { stateInstance: shapes.stateWord(state.connection) };
    default:
      throw Object.assign(new Error(`unknown op ${plan.op}`), { status: 500 });
  }
}

// --- the HTTP side -----------------------------------------------------------------------------------------------

const PATH = /^\/waInstance([^/]+)\/([A-Za-z]+)\/([^/?]+)\/?(\?.*)?$/;

function send(res, status, body) {
  res.writeHead(status, { 'Content-Type': 'application/json' });
  res.end(body === null || body === undefined ? '' : JSON.stringify(body));
}

async function handle(req, res) {
  if (req.method === 'GET' && req.url === '/health') {
    return send(res, state.connection === 'open' ? 200 : 503, { state: shapes.stateWord(state.connection) });
  }
  const media = /^\/media\/([^/?]+)$/.exec(req.url);
  if (media && req.method === 'GET') {
    const file = path.join(CONF.dir, 'media', path.basename(decodeURIComponent(media[1])));
    if (!fs.existsSync(file)) return send(res, 404, { message: 'no such file' });
    res.writeHead(200);
    return fs.createReadStream(file).pipe(res);
  }
  const m = PATH.exec(req.url || '');
  if (!m) return send(res, 404, { message: 'not a GREEN-API path' });
  const [, instance, method, token, query] = m;
  // The token is the secret; the instance id is a name, checked only when one is configured.
  if ((CONF.instance && instance !== CONF.instance) || !tokenFits(token)) {
    return send(res, 401, { message: 'wrong instance or token' });
  }
  const make = shapes.METHODS[method];
  if (!make) return send(res, 501, { message: `${method} is not supported by this gateway` });
  let body = {};
  if (req.method === 'POST') {
    const text = await new Promise((ok) => { let s = ''; req.on('data', (c) => { s += c; }); req.on('end', () => ok(s)); });
    try { body = text ? JSON.parse(text) : {}; } catch (_) { return send(res, 400, { message: 'body is not JSON' }); }
  }
  for (const [k, v] of new URLSearchParams((query || '').slice(1))) body[k] = v;
  let plan;
  try { plan = make(body); } catch (e) { return send(res, 400, { message: e.message }); }
  try {
    const out = await carry(plan);
    log.info({ method }, 'answered');   // the method alone: never a chat id or words
    return send(res, 200, out);
  } catch (e) {
    const said = why(e);
    log.warn({ method, ...said }, 'refused');   // the step and WhatsApp's answer, never a chat id (why)
    sentry.capture('a call was refused', { level: 'warning', stack: said.stack,
      tags: { method, err: String(said.err || ''), answer: String(said.answer || '').slice(0, 190) } });
    return send(res, e.status || 500, { message: e.message });
  }
}

if (require.main === module) {
  if (!CONF.token) {
    console.error('WA_GATEWAY_TOKEN is required');
    process.exit(2);
  }
  http.createServer((req, res) => handle(req, res).catch((e) => send(res, 500, { message: e.message })))
    .listen(CONF.port, CONF.bind, () => log.info({ port: CONF.port, bind: CONF.bind }, 'gateway listening'));
  // An error nothing caught: reported, then the process ends as Node would end it, and the host starts it again.
  const fatal = (what) => (e) => {
    log.error({ err: e && e.message }, what);
    sentry.capture(what, { error: e instanceof Error ? e : new Error(String(e)) }).finally(() => process.exit(1));
  };
  process.on('uncaughtException', fatal('an uncaught exception'));
  process.on('unhandledRejection', fatal('an unhandled rejection'));
  start().catch(fatal('start failed'));
}

module.exports = { handle, carry, CONF, state, journal, why };
