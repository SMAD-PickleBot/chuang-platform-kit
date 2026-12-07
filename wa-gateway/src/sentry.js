'use strict';
// The gateway's errors, in Sentry (SMADPickleBot #3016). Standard library only: Sentry's SDK for Node brings a tracing
// stack of dozens of packages, and the gateway runs on a small VM and keeps only what it uses. One event is one POST
// to the project's envelope endpoint.
//
// What leaves the box, and what never does:
//   - a name for what happened, a level, a few tags (the method, WhatsApp's answer) and stack frames;
//   - in every text, each run of six or more digits is cut (`<n>`), as ship-logs.js cuts them: a chat id, a phone
//     number, a message's stamp. No message text, chat id or request body is ever handed to this module.
//
// Environment:
//   SENTRY_DSN           the project's DSN; unset, every call does nothing
//   SENTRY_ENVIRONMENT   the environment the events carry (default prod)
//   SENTRY_RELEASE       the release (the host sets it to the commit it runs)
//
// A report never throws and never holds the gateway: 5 seconds at most, then dropped with one line. At most
// MAX_A_MINUTE events a minute, since a fault that repeats on every call must not become a flood.

const crypto = require('crypto');

const MAX_A_MINUTE = 20;
const TIMEOUT_MS = 5000;
const MAX_CHARS = 2000;

/** `text` with each run of six or more digits cut; an object or an array cut at every depth. */
function scrub(value) {
  if (typeof value === 'string') return value.replace(/\d{6,}/g, '<n>').slice(0, MAX_CHARS);
  if (Array.isArray(value)) return value.map(scrub);
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, scrub(v)]));
  }
  return value;
}

/** A DSN's parts: {key, url}, the envelope endpoint; null for none or one that is not a DSN. */
function parse(dsn) {
  try {
    const u = new URL(String(dsn || ''));
    const project = u.pathname.replace(/^\/+|\/+$/g, '');
    if (!u.username || !project) return null;
    return { key: u.username, dsn: String(dsn), url: `${u.protocol}//${u.host}/api/${project}/envelope/` };
  } catch (_) {
    return null;
  }
}

/** One Sentry event: `what` its title and its group, with the caller's level, tags and stack (an array of frames'
 * text, or an Error's own stack). Everything is scrubbed. */
function event(what, { level = 'error', tags = {}, stack = null, error = null, conf = {}, now = Date.now() } = {}) {
  const lines = stack || (error && error.stack ? String(error.stack).split('\n').slice(1, 12).map((s) => s.trim()) : []);
  const title = scrub(String(what || 'wa-gateway'));
  const out = {
    event_id: crypto.randomUUID().replace(/-/g, ''),
    timestamp: now / 1000,
    platform: 'node',
    level,
    logger: 'wa-gateway',
    server_name: 'wa-gateway',
    environment: conf.environment || 'prod',
    tags: scrub({ service: 'wa-gateway', ...tags }),
    fingerprint: ['wa-gateway', title, ...Object.values(scrub(tags)).map(String)],
    message: { formatted: error ? `${title}: ${scrub(String(error.message || error))}` : title },
  };
  if (conf.release) out.release = conf.release;
  if (lines.length) out.extra = { stack: scrub(lines) };
  return out;
}

/** The envelope's text for one event. */
function envelope(ev, parts) {
  const head = { event_id: ev.event_id, dsn: parts.dsn, sent_at: new Date(ev.timestamp * 1000).toISOString() };
  return `${JSON.stringify(head)}\n${JSON.stringify({ type: 'event' })}\n${JSON.stringify(ev)}\n`;
}

/** A reporter over one DSN: `capture(what, opts)` resolves true when Sentry took the event, false when it was not
 * sent (no DSN, over the minute's cap, refused, unreachable). `post` and `clock` are a suite's seams. */
function reporter({ dsn = process.env.SENTRY_DSN, environment = process.env.SENTRY_ENVIRONMENT || 'prod',
  release = process.env.SENTRY_RELEASE || '', post = null, clock = Date.now, say = console.error } = {}) {
  const parts = parse(dsn);
  const sent = [];
  let dropped = 0;
  const send = post || (async (url, headers, body) => {
    const r = await fetch(url, { method: 'POST', headers, body, signal: AbortSignal.timeout(TIMEOUT_MS) });
    return r.status;
  });
  async function capture(what, opts = {}) {
    if (!parts) return false;
    const now = clock();
    while (sent.length && now - sent[0] > 60000) sent.shift();
    if (sent.length >= MAX_A_MINUTE) {
      dropped += 1;
      if (dropped === 1) say(`sentry: over ${MAX_A_MINUTE} events a minute; the rest of this minute are dropped`);
      return false;
    }
    dropped = 0;
    sent.push(now);
    try {
      const ev = event(what, { ...opts, conf: { environment, release }, now });
      const status = await send(parts.url, {
        'Content-Type': 'application/x-sentry-envelope',
        'X-Sentry-Auth': `Sentry sentry_version=7, sentry_client=wa-gateway/1, sentry_key=${parts.key}`,
      }, envelope(ev, parts));
      if (status >= 300) say(`sentry: an event was refused, ${status}`);
      return status < 300;
    } catch (e) {
      say(`sentry: an event was not sent: ${scrub(String(e && e.message || e))}`);
      return false;
    }
  }
  return { capture, on: Boolean(parts) };
}

module.exports = { reporter, event, envelope, parse, scrub, MAX_A_MINUTE };

if (require.main === module) {
  // `node sentry.js test`: one event, environment dev unless set, to prove the DSN and the path from this box.
  const r = reporter({ environment: process.env.SENTRY_ENVIRONMENT || 'dev' });
  r.capture('wa-gateway test event', { level: 'info', tags: { test: 'yes' } })
    .then((ok) => { console.log(r.on ? (ok ? 'sent' : 'not sent') : 'no SENTRY_DSN'); process.exit(ok ? 0 : 1); });
}
