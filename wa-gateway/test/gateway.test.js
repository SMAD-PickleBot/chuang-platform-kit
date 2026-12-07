'use strict';
// The HTTP side against a fake socket: GREEN-API's paths, the token check, and each method's answer shape.
const test = require('node:test');
const assert = require('node:assert/strict');
const os = require('os');
const path = require('path');
const fs = require('fs');

process.env.WA_GATEWAY_INSTANCE = '7105000001';
process.env.WA_GATEWAY_TOKEN = 'tok';
process.env.WA_GATEWAY_DIR = fs.mkdtempSync(path.join(os.tmpdir(), 'wa-gw-'));
process.env.WA_GATEWAY_LOG = 'silent';
const gw = require('../src/gateway');

const GROUP = '120363000000000000@g.us';
const sent = [];
gw.state.connection = 'open';
gw.state.wid = '15550001111:28@s.whatsapp.net';
gw.state.sock = {
  sendMessage: async (jid, content) => { sent.push({ jid, content }); return { key: { id: `ID${sent.length}`, remoteJid: jid, fromMe: true }, message: { conversation: content.text || '' } }; },
  groupMetadata: async (jid) => ({ id: jid, subject: 'S', desc: 'D', participants: [{ id: '15550002222@s.whatsapp.net', admin: 'admin' }] }),
  groupParticipantsUpdate: async () => [{ status: '200' }],
  onWhatsApp: async () => [{ exists: true }],
};

function call(method, body, { token = 'tok', instance = '7105000001', verb = 'POST' } = {}) {
  return new Promise((resolve) => {
    const req = new (require('stream').Readable)({ read() {} });
    req.method = verb;
    req.url = `/waInstance${instance}/${method}/${token}`;
    const res = {
      writeHead(status) { this.status = status; },
      end(text) { resolve({ status: this.status, body: text ? JSON.parse(text) : null }); },
    };
    gw.handle(req, res);
    req.push(body ? JSON.stringify(body) : null);
    if (body) req.push(null);
  });
}

test('the positive case: sendMessage answers {idMessage} and sends the words to the jid', async () => {
  const r = await call('sendMessage', { chatId: '15550002222@c.us', message: 'hello' });
  assert.equal(r.status, 200);
  assert.equal(r.body.idMessage, 'ID1');
  assert.deepEqual(sent.at(-1), { jid: '15550002222@s.whatsapp.net', content: { text: 'hello', linkPreview: null } });
});

test('during a rotation the old token is taken beside the new one, and only once it is configured', async () => {
  assert.equal((await call('getStateInstance', null, { verb: 'GET', token: 'the-value-before' })).status, 401);
  gw.CONF.tokenAlso = 'the-value-before';
  try {
    assert.equal((await call('getStateInstance', null, { verb: 'GET', token: 'the-value-before' })).status, 200);
    assert.equal((await call('getStateInstance', null, { verb: 'GET' })).status, 200);
    assert.equal((await call('getStateInstance', null, { verb: 'GET', token: 'nope' })).status, 401);
  } finally { gw.CONF.tokenAlso = ''; }
});

test('a wrong token or instance is refused, 401, and nothing is sent', async () => {
  const before = sent.length;
  assert.equal((await call('sendMessage', { chatId: GROUP, message: 'x' }, { token: 'nope' })).status, 401);
  assert.equal((await call('sendMessage', { chatId: GROUP, message: 'x' }, { instance: '1' })).status, 401);
  assert.equal(sent.length, before);
});

test('with no instance configured any instance id is taken, the token still checked', async () => {
  const kept = gw.CONF.instance;
  gw.CONF.instance = '';
  try {
    assert.equal((await call('getStateInstance', null, { verb: 'GET', instance: '42' })).status, 200);
    assert.equal((await call('getStateInstance', null, { verb: 'GET', instance: '42', token: 'nope' })).status, 401);
  } finally { gw.CONF.instance = kept; }
});

test('an unsupported method is 501 and a bad body 400', async () => {
  assert.equal((await call('setProfilePicture', {})).status, 501);
  assert.equal((await call('sendMessage', { chatId: GROUP })).status, 400);
});

test('delete answers 200 with no body, as GREEN-API does', async () => {
  const r = await call('deleteMessage', { chatId: GROUP, idMessage: 'UNSEEN' });
  assert.deepEqual(r, { status: 200, body: null });
  assert.deepEqual(sent.at(-1).content, { delete: { remoteJid: GROUP, id: 'UNSEEN', fromMe: true } });
});

test('a message the journal holds is named by its own key, chat and all', async () => {
  await call('deleteMessage', { chatId: GROUP, idMessage: 'ID1' });
  assert.equal(sent.at(-1).content.delete.remoteJid, '15550002222@s.whatsapp.net');
});

test('getGroupData, addGroupParticipant and getStateInstance answer in GREEN-API words', async () => {
  assert.equal((await call('getGroupData', { groupId: GROUP })).body.participants[0].isAdmin, true);
  assert.deepEqual((await call('addGroupParticipant', { groupId: GROUP, participantChatId: '15550003333@c.us' })).body, { addParticipant: true });
  assert.deepEqual((await call('getStateInstance', null, { verb: 'GET' })).body, { stateInstance: 'authorized' });
});

test('a refused call says the step and WhatsApp\'s answer, and never a chat id', () => {
  const e = Object.assign(new Error('bad-request'), {
    output: { statusCode: 400 },
    data: { tag: 'iq', attrs: { type: 'error', from: '15550002222@s.whatsapp.net' },
            content: [{ tag: 'error', attrs: { code: '400', text: 'bad-request' }, content: Buffer.from('k') }] },
  });
  e.stack = 'Error: bad-request\n    at assertSessions (messages-send.js:10:5)\n    at relayMessage (messages-send.js:20:9)\n'
    + '    at sendTo 15550002222 (x.js:1:1)';
  const got = gw.why(e);
  assert.equal(got.err, 'bad-request');
  assert.equal(got.code, 400);
  assert.match(got.answer, /"code":"400","text":"bad-request"/);
  assert.match(got.answer, /<bytes>/);
  assert.equal(got.stack[0], 'at assertSessions (messages-send.js:10:5)');
  assert.doesNotMatch(JSON.stringify(got), /15550002222/);
  assert.deepEqual(gw.why(new Error('not connected')).err, 'not connected');
  assert.deepEqual(gw.why(Object.assign(new Error('x'), { stack: undefined })), { err: 'x' });
});

test('not connected: a send is 503, the state still answers', async () => {
  gw.state.connection = 'close';
  try {
    assert.equal((await call('sendMessage', { chatId: GROUP, message: 'x' })).status, 503);
    // #2919: a close is reconnected from, so it answers starting; a logout answers notAuthorized.
    assert.deepEqual((await call('getStateInstance', null, { verb: 'GET' })).body, { stateInstance: 'starting' });
    gw.state.connection = 'loggedOut';
    assert.equal((await call('sendMessage', { chatId: GROUP, message: 'x' })).status, 503);
    assert.deepEqual((await call('getStateInstance', null, { verb: 'GET' })).body, { stateInstance: 'notAuthorized' });
  } finally { gw.state.connection = 'open'; }
});
