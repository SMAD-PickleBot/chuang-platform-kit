'use strict';
// The log shipper's pure parts: which lines leave the box, what is cut from them, and the write's shape.
const test = require('node:test');
const assert = require('node:assert/strict');
const S = require('../src/ship-logs');

test('a structured line is sent with its severity, and its digits are cut', () => {
  const got = S.entry(JSON.stringify({ level: 40, time: 1796676049000, pid: 1059, hostname: 'wa-gateway',
    method: 'sendMessage', err: 'bad-request', stack: ['at relay (15550002222@s.whatsapp.net)'], msg: 'refused' }));
  assert.deepEqual(got, { severity: 'WARNING',
    payload: { method: 'sendMessage', err: 'bad-request', stack: ['at relay (<n>@s.whatsapp.net)'], message: 'refused' } });
  assert.equal(S.entry('{"level":50,"msg":"start failed"}').severity, 'ERROR');
  assert.equal(S.entry('{"level":30,"msg":"answered","method":"sendMessage"}').severity, 'INFO');
});

test('a line Baileys warns with on every healthy connect is sent at INFO, any other warning still as one', () => {
  const sync = '{"level":40,"msg":"Timeout in AwaitingInitialSync, forcing state to Online and flushing buffer"}';
  assert.equal(S.entry(sync).severity, 'INFO');
  assert.equal(S.entry('{"level":40,"msg":"USync fetch yielded no results"}').severity, 'INFO');
  assert.equal(S.entry('{"level":40,"msg":"refused","err":"bad-request"}').severity, 'WARNING');
  assert.equal(S.entry('{"level":50,"msg":"Timeout in AwaitingInitialSync"}').severity, 'ERROR');
});

test('one failed try at decrypting, which Baileys retries, is a WARNING; any other error is still an ERROR', () => {
  const err = '"err":{"code":"NO_SESSION","message":"decryptWhisper failed: SessionNotFound","name":"SignalError"}';
  assert.equal(S.entry(`{"level":50,"msg":"failed to decrypt message",${err}}`).severity, 'WARNING');
  assert.equal(S.entry(`{"level":50,"msg":"transactWith failed, rolling back",${err}}`).severity, 'WARNING');
  assert.equal(S.entry('{"level":50,"msg":"failed to decrypt message","err":{"message":"Bad MAC"}}').severity, 'WARNING');
  // the same words with a cause no retry cures, or with none, stay an error
  assert.equal(S.entry('{"level":50,"msg":"transactWith failed, rolling back","err":{"message":"ENOSPC: no space left"}}').severity, 'ERROR');
  assert.equal(S.entry('{"level":50,"msg":"failed to decrypt message"}').severity, 'ERROR');
  assert.equal(S.entry(`{"level":50,"msg":"send failed",${err}}`).severity, 'ERROR');
  assert.equal(S.entry('{"level":50,"msg":"an incoming message was never decrypted: no retry brought it","why":"No session record"}').severity, 'ERROR');
});

test("WhatsApp closing the stream (12/8/26 2:58 PM PT's 503) is a WARNING; link.js's own alarms stay ERRORs", () => {
  const closed = '{"level":50,"module":"baileys","fullErrorNode":{"tag":"stream:error","attrs":{"code":"503"}},"msg":"stream errored out"}';
  assert.equal(S.entry(closed).severity, 'WARNING');
  assert.equal(S.entry('{"level":50,"msg":"the WhatsApp link has been down a minute","down_s":60}').severity, 'ERROR');
  assert.equal(S.entry('{"level":50,"msg":"the WhatsApp link keeps dropping","closes":5}').severity, 'ERROR');
  assert.equal(S.entry('{"level":50,"msg":"stream errored out, and more"}').severity, 'ERROR');
});

test("a keep-alive that failed before a reconnect (12/9/26 2:02 AM PT's 428) is a WARNING too", () => {
  assert.equal(S.entry('{"level":50,"module":"baileys","msg":"error in sending keep alive"}').severity, 'WARNING');
  assert.equal(S.entry('{"level":50,"msg":"error in sending keep alive, and more"}').severity, 'ERROR');
});

test('anything that is not the gateway\'s structured log never leaves the box', () => {
  for (const line of ['Closing session: SessionEntry {', '  remoteIdentityKey: <Buffer 05 e6 8f>', '}', '',
                      '{not json', '[1,2]', '"text"', '{"msg":"no level"}', '{"level":99,"msg":"unknown level"}']) {
    assert.equal(S.entry(line), null, line);
  }
});

test('a long line is cut, and its message kept', () => {
  const got = S.entry(JSON.stringify({ level: 50, msg: 'boom', trace: 'x'.repeat(9000) }));
  assert.equal(got.payload.message, 'boom');
  assert.equal(got.payload.cut.length, S.MAX_CHARS);
});

test('scrub cuts every run of six or more digits, at any depth, and leaves the rest', () => {
  assert.deepEqual(S.scrub({ a: 'id 123456 and 12345', b: [{ c: '15550002222:28@lid' }], n: 7, t: true, z: null }),
    { a: 'id <n> and 12345', b: [{ c: '<n>:28@lid' }], n: 7, t: true, z: null });
});

test('the write names the log and carries each entry\'s severity and payload', async () => {
  const conf = { project: 'p', name: 'wa-gateway', service: 'wa-gateway', region: 'us-west1' };
  const batch = [S.entry('{"level":50,"msg":"start failed"}')];
  const body = S.body(batch, conf);
  assert.equal(body.logName, 'projects/p/logs/wa-gateway');
  assert.equal(body.resource.labels.service_name, 'wa-gateway');
  assert.deepEqual(body.entries, [{ severity: 'ERROR', jsonPayload: { message: 'start failed' } }]);
  const calls = [];
  const fetcher = async (url, opts) => {
    calls.push([url.split('?')[0], opts.method || 'GET', opts.headers.Authorization || opts.headers['Metadata-Flavor']]);
    return { ok: true, status: 200, json: async () => ({ access_token: 'tok' }) };
  };
  await S.send(batch, conf, fetcher);
  assert.deepEqual(calls.map((c) => [c[1], c[2]]), [['GET', 'Google'], ['POST', 'Bearer tok']]);
  await assert.rejects(S.send(batch, conf, async () => ({ ok: false, status: 403, json: async () => ({}) })), /no token \(403\)/);
});
