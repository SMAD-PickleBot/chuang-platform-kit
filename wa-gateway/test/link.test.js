'use strict';
// A closed WhatsApp link is a warning; one that stays down a minute or keeps dropping is the alarm (SMADPickleBot #3068).
const test = require('node:test');
const assert = require('node:assert/strict');
const L = require('../src/link');

function world() {
  const w = { t: 0, lines: [], reports: [], timers: [] };
  w.log = { warn: (o, m) => w.lines.push(['warn', m]), error: (o, m) => w.lines.push(['error', m]) };
  w.watch = new L.LinkWatch({ log: w.log, report: (name) => w.reports.push(name), now: () => w.t,
    later: (fn, ms) => w.timers.push([w.t + ms, fn]) });
  w.run = (to) => {   // the clock to `to`, firing every timer due by then
    w.t = to;
    for (const [at, fn] of w.timers.splice(0)) if (at <= to) fn(); else w.timers.push([at, fn]);
  };
  return w;
}
const errors = (w) => w.lines.filter(([lvl]) => lvl === 'error').map(([, m]) => m);

test("the positive case: a link down a minute is one alarm (ERROR and Sentry), and its return is said once", () => {
  const w = world();
  w.watch.closed(503);
  w.run(30 * 1000);
  assert.deepEqual(errors(w), []);   // half a minute: not yet
  w.run(L.DOWN_ALARM_MS);
  w.watch.check();                   // a second look in the same outage says nothing more
  assert.deepEqual(errors(w), ['the WhatsApp link has been down a minute']);
  assert.deepEqual(w.reports, ['the WhatsApp link has been down a minute']);
  w.t = 90 * 1000;
  w.watch.opened();
  assert.deepEqual(w.lines.at(-1), ['warn', 'the WhatsApp link is open again']);
});

test('12/10/26 7:39 AM PT: a 503, then 403 on every try, is one alarm that names the phone, and each try waits longer', () => {
  const w = world();
  const waits = [w.watch.closed(503)];
  for (let i = 0; i < 6; i += 1) {
    w.run(w.t + waits.at(-1));
    waits.push(w.watch.closed(L.FORBIDDEN));
  }
  assert.deepEqual(waits.map((ms) => ms / 1000), [3, 300, 600, 1200, 2400, 3600, 3600]);
  assert.deepEqual(errors(w), [L.REFUSED_WORDS]);   // neither "down a minute" nor "keeps dropping" beside it
  assert.deepEqual(w.reports, ['WhatsApp refuses the account']);
  w.watch.opened();
  assert.deepEqual(w.lines.at(-1), ['warn', 'the WhatsApp link is open again']);
  assert.equal(w.watch.closed(503), L.RETRY_MS);          // open again: a routine drop is back to 3 s
  assert.equal(w.watch.closed(L.FORBIDDEN), L.REFUSED_MS);   // and a later refusal starts over, told afresh
  assert.equal(errors(w).length, 2);
});

test("12/8/26 2:58 PM PT's 503: a close that reopens 5 s later says no ERROR and reports nothing", () => {
  const w = world();
  w.watch.closed(503);
  w.t = 5000;
  w.watch.opened();
  w.run(L.DOWN_ALARM_MS + 1000);   // the minute's check finds the link open
  assert.deepEqual(errors(w), []);
  assert.deepEqual(w.reports, []);
  assert.deepEqual(w.lines, []);   // the gateway's own "reconnecting" warning is gateway.js's, not this module's
});

test('five closes in ten minutes, each reopened, is one flapping alarm; a quiet window lets the next run be told', () => {
  const w = world();
  for (let i = 0; i < L.FLAP_COUNT; i += 1) {
    w.t = i * 60 * 1000;
    w.watch.closed(503);
    w.t += 5000;
    w.watch.opened();
  }
  w.t = 6 * 60 * 1000;
  w.watch.closed(503);   // a sixth in the same run: told already
  w.watch.opened();
  assert.deepEqual(errors(w), ['the WhatsApp link keeps dropping']);
  w.t = 30 * 60 * 1000;  // a quiet twenty minutes, then a single close: no alarm, and the flag is down
  w.watch.closed(503);
  w.watch.opened();
  assert.equal(w.watch.toldFlap, false);
  assert.equal(errors(w).length, 1);
});
