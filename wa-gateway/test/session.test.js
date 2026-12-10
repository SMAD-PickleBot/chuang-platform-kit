'use strict';
// The session in one SQLite file (chuang-platform-kit-tickets #206): the key folder moved in with every record the same,
// kept until the link opens, and a move that cannot be whole leaves the folder in use. No network.
const test = require('node:test');
const assert = require('node:assert/strict');
const os = require('os');
const path = require('path');
const fs = require('fs');
const { useMultiFileAuthState } = require('baileys');
const S = require('../src/session');

const LOG = { info() {} };
const bytes = (n) => Buffer.from([n, 0, 255, n]);
const RECORDS = {
  'pre-key': { 1: { public: bytes(1), private: bytes(2) }, 2: { public: bytes(3), private: bytes(4) } },
  session: { '15550002222.0': bytes(5) },
  'sender-key': { '15550001111-1600000000@g.us::15550002222_1.0': bytes(6) },
  'sender-key-memory': { '120363000000000000@g.us': { '15550002222:1@s.whatsapp.net': true } },
  'lid-mapping': { 15550002222: '99990000', '99990000_reverse': '15550002222' },
  'device-list': { 15550002222: ['0', '1'] },
  tctoken: { __index: { token: bytes(7) } },
  'identity-key': { '15550002222.0': bytes(8) },
  'app-state-sync-key': { 'AA/B+c=': { keyData: bytes(9), timestamp: '5' } },
  'app-state-sync-version': { regular: { version: 3, hash: bytes(10), indexValueMap: {} } },
};

async function folderOf() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-session-'));
  const files = await useMultiFileAuthState(path.join(dir, 'session'));
  delete files.state.creds.advSecretKey;   // a field an account linked by another version never had stays absent
  files.state.creds.registered = true;
  files.state.creds.me = { id: '15550001111:28@s.whatsapp.net' };
  await files.saveCreds();
  await files.state.keys.set(RECORDS);
  return { dir, files, folder: path.join(dir, 'session') };
}

test('the positive case: the folder is moved in whole, and read back the same after a restart', async () => {
  const { dir, files, folder } = await folderOf();
  const first = await S.session(dir, LOG);
  assert.equal(first.state.creds.me.id, '15550001111:28@s.whatsapp.net');
  assert.ok(fs.existsSync(folder), 'the folder stays until the link opens');
  first.close();
  const again = await S.session(dir, LOG);
  assert.deepEqual(await S.compare(files.state, again.state), { records: 13, differ: 0 });
  assert.deepEqual(await again.state.keys.get('session', ['15550002222.0', 'nobody']), { '15550002222.0': bytes(5) });
  again.close();
});

test('once the link opens the folder is set aside, and the next start never reads it', async () => {
  const { dir, folder } = await folderOf();
  const s = await S.session(dir, LOG);
  s.settled();
  s.settled();   // every later open link: nothing to do
  assert.ok(!fs.existsSync(folder));
  assert.ok(fs.existsSync(path.join(dir, 'session.before-sqlite', 'creds.json')));
  await s.state.keys.set({ session: { '15550002222.0': bytes(50), '15550003333.0': bytes(51) }, 'pre-key': { 1: null } });
  s.state.creds.nextPreKeyId = 77;
  await s.saveCreds();
  s.close();
  const again = await S.session(dir, LOG);
  assert.equal(again.state.creds.nextPreKeyId, 77);
  assert.deepEqual(await again.state.keys.get('session', ['15550002222.0', '15550003333.0']),
    { '15550002222.0': bytes(50), '15550003333.0': bytes(51) });
  assert.deepEqual(await again.state.keys.get('pre-key', ['1']), {});
  again.close();
});

test('one change is all or nothing: a record that cannot be written takes the rest of its change back', async () => {
  const { dir } = await folderOf();
  const s = await S.session(dir, LOG);
  await assert.rejects(s.state.keys.set({ session: { new: bytes(1) }, tctoken: { bad: undefined } }));
  assert.deepEqual(await s.state.keys.get('session', ['new']), {});
  await s.state.keys.set({ session: { new: bytes(1) } });   // and the store still takes the next one
  assert.deepEqual(await s.state.keys.get('session', ['new']), { new: bytes(1) });
  s.close();
});

test('a start killed halfway begins again from the folder', async () => {
  const { dir, files } = await folderOf();
  fs.writeFileSync(path.join(dir, 'session.db.new'), 'half a file');
  const s = await S.session(dir, LOG);
  assert.equal((await S.compare(files.state, s.state)).differ, 0);
  assert.ok(!fs.existsSync(path.join(dir, 'session.db.new')));
  s.close();
});

test('a move that cannot be whole is one error with no id in it, no session.db, and the gateway runs on the folder', async () => {
  const { dir, folder } = await folderOf();
  fs.writeFileSync(path.join(folder, 'newkind-15550002222.json'), '{}');
  const errors = [];
  const s = await S.session(dir, { info() {}, error: (o) => errors.push(o.err) });
  assert.equal(errors.length, 1);
  assert.match(errors[0], /14 files, 13 records, 0 differ/);
  assert.equal(s.state.creds.me.id, '15550001111:28@s.whatsapp.net');
  s.settled();
  await s.saveCreds();
  assert.ok(!fs.existsSync(path.join(dir, 'session.db')));
  assert.ok(fs.existsSync(path.join(folder, 'creds.json')));
});

test('with no folder and no file it is a new device, not registered', async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-session-'));
  const s = await S.session(dir, LOG);
  assert.equal(Boolean(s.state.creds.registered), false);
  s.settled();
  s.close();
});
