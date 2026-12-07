'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const S = require('../src/sentry');

const DSN = 'https://abc123@o99.ingest.us.sentry.io/4242';

test('a refused call is one event to the project\'s envelope endpoint, scrubbed, grouped by method and answer', async () => {
  const posts = [];
  const r = S.reporter({ dsn: DSN, release: 'deadbeef', post: async (url, headers, body) => { posts.push({ url, headers, body }); return 200; },
    clock: () => 1796334000000 });
  const ok = await r.capture('refused', { level: 'warning', tags: { method: 'sendMessage', answer: '400' },
    stack: ['at assertSessions (messages-send.js:176:28) to 15550002222'] });
  assert.equal(ok, true);
  assert.equal(posts[0].url, 'https://o99.ingest.us.sentry.io/api/4242/envelope/');
  assert.match(posts[0].headers['X-Sentry-Auth'], /sentry_key=abc123/);
  const [head, item, ev] = posts[0].body.trim().split('\n').map((l) => JSON.parse(l));
  assert.equal(head.event_id, ev.event_id);
  assert.equal(item.type, 'event');
  assert.deepEqual([ev.level, ev.environment, ev.release, ev.message.formatted], ['warning', 'prod', 'deadbeef', 'refused']);
  assert.deepEqual(ev.tags, { service: 'wa-gateway', method: 'sendMessage', answer: '400' });
  assert.deepEqual(ev.fingerprint, ['wa-gateway', 'refused', 'sendMessage', '400']);
  assert.deepEqual(ev.extra.stack, ['at assertSessions (messages-send.js:176:28) to <n>']);
  assert.equal(/\d{6,}/.test(JSON.stringify({ ...ev, event_id: '', timestamp: 0 })), false);
});

test('an Error is reported with its message and stack, digits cut', () => {
  const ev = S.event('uncaught', { error: new Error('no session for 15550002222@s.whatsapp.net'), now: 0 });
  assert.equal(ev.level, 'error');
  assert.equal(ev.message.formatted, 'uncaught: no session for <n>@s.whatsapp.net');
  assert.ok(ev.extra.stack.length > 0);
});

test('no DSN, or text that is not one: nothing is sent and nothing throws', async () => {
  let posts = 0;
  for (const dsn of ['', 'not a dsn', 'https://o99.ingest.us.sentry.io/4242']) {
    const r = S.reporter({ dsn, post: async () => { posts += 1; return 200; } });
    assert.equal(r.on, false);
    assert.equal(await r.capture('x'), false);
  }
  assert.equal(posts, 0);
});

test('a post that fails or is refused is said once and never thrown', async () => {
  const said = [];
  const down = S.reporter({ dsn: DSN, post: async () => { throw new Error('connect ECONNREFUSED 15550002222'); }, say: (s) => said.push(s) });
  assert.equal(await down.capture('x'), false);
  const refused = S.reporter({ dsn: DSN, post: async () => 429, say: (s) => said.push(s) });
  assert.equal(await refused.capture('x'), false);
  assert.deepEqual(said, ['sentry: an event was not sent: connect ECONNREFUSED <n>', 'sentry: an event was refused, 429']);
});

test('at most twenty events a minute; the rest are dropped with one line, and the next minute sends again', async () => {
  let now = 0;
  let posts = 0;
  const said = [];
  const r = S.reporter({ dsn: DSN, post: async () => { posts += 1; return 200; }, clock: () => now, say: (s) => said.push(s) });
  for (let i = 0; i < 25; i += 1) await r.capture('same fault');
  assert.deepEqual([posts, said.length], [S.MAX_A_MINUTE, 1]);
  now = 61000;
  assert.equal(await r.capture('same fault'), true);
});
