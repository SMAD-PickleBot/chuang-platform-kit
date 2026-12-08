'use strict';
// A message this device could not decrypt is said once, and said again when a retry brings it.
const test = require('node:test');
const assert = require('node:assert/strict');
const U = require('../src/undecrypted');

function logger() {
  const lines = [];
  return { lines, warn: (o, m) => lines.push(['warn', o, m]), info: (o, m) => lines.push(['info', o, m]) };
}
const stub = (id, jid = '15550001111@s.whatsapp.net') => ({ key: { id, remoteJid: jid },
  messageStubType: U.CIPHERTEXT, messageStubParameters: ['No session record'] });

test('the positive case: a placeholder is said once, and its message arriving later says the seconds it took', () => {
  const log = logger();
  const t = U.tracker(log);
  assert.equal(t.see(stub('AB12'), 1000), 'undecrypted');
  assert.equal(t.see(stub('AB12'), 1500), '');   // the same placeholder again: no second line
  assert.equal(t.see({ key: { id: 'AB12', remoteJid: '15550001111@s.whatsapp.net' }, message: { conversation: 'hi' } }, 4000),
    'recovered');
  assert.deepEqual(log.lines, [
    ['warn', { id: 'AB12', group: false, why: 'No session record' },
      'an incoming message could not be decrypted; its sender is asked to send it again'],
    ['info', { id: 'AB12', group: false, after_s: 3 }, 'a message that could not be decrypted arrived on a retry'],
  ]);
  assert.equal(t.waiting.size, 0);
});

test('an ordinary message says nothing, a group is named as one, and no chat id or word is ever logged', () => {
  const log = logger();
  const t = U.tracker(log);
  assert.equal(t.see({ key: { id: 'X1', remoteJid: '15550001111@s.whatsapp.net' }, message: { conversation: 'secret' } }), '');
  assert.equal(t.see(stub('G1', '120363000000000000@g.us')), 'undecrypted');
  assert.equal(t.see({}), '');
  assert.equal(log.lines.length, 1);
  assert.equal(log.lines[0][1].group, true);
  assert.ok(!JSON.stringify(log.lines).includes('1555') && !JSON.stringify(log.lines).includes('secret'));
});

test('only so many ids are remembered, the oldest forgotten first', () => {
  const t = U.tracker(logger(), 2);
  for (const id of ['A', 'B', 'C']) t.see(stub(id));
  assert.deepEqual([...t.waiting.keys()], ['B', 'C']);
});

test('a message no retry brought in two minutes is said once at error, and a late arrival after that is said too', () => {
  const lines = [];
  const log = { warn: () => {}, info: (o, m) => lines.push(['info', o, m]), error: (o, m) => lines.push(['error', o, m]) };
  const t = U.tracker(log);
  t.see(stub('LATE', '120363000000000000@g.us'), 0);
  t.see(stub('SOON'), 100000);
  assert.equal(t.sweep(119999), 0);                 // not two minutes yet: nothing said
  assert.equal(t.sweep(U.GIVE_UP_MS), 1);           // LATE has waited two minutes, SOON has not
  assert.equal(t.sweep(U.GIVE_UP_MS + 1000), 0);    // said once, never again
  assert.deepEqual(lines, [['error', { id: 'LATE', group: true, why: 'No session record', waited_s: 120 },
    'an incoming message was never decrypted: no retry brought it']]);
  assert.deepEqual([...t.waiting.keys()], ['SOON']);
  assert.equal(t.see({ key: { id: 'LATE', remoteJid: '120363000000000000@g.us' }, message: { conversation: 'x' } }, 400000),
    'recovered');
  assert.deepEqual(lines[1], ['info', { id: 'LATE', group: true }, 'a message given up on as never decrypted arrived after all']);
  assert.equal(t.lost.size, 0);
});
