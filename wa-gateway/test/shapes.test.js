'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const S = require('../src/shapes');

const GROUP = '120363000000000000@g.us';
const ME = '15550001111:28@s.whatsapp.net';

test('the positive case: sendMessage is a send of its words to the chat', () => {
  assert.deepEqual(S.METHODS.sendMessage({ chatId: '15550002222@c.us', message: 'hi' }),
    { op: 'send', jid: '15550002222@s.whatsapp.net', content: { text: 'hi', linkPreview: null }, quoted: null });
});

test('a tag in a group message is listed in mentions, for a post, a caption and an edit (SMADPickleBot #3374)', () => {
  const words = 'see you there @15550003333 and @15550004444, thanks @15550003333!';
  const who = ['15550003333@s.whatsapp.net', '15550004444@s.whatsapp.net'];
  const post = S.METHODS.sendMessage({ chatId: GROUP, message: words });
  assert.deepEqual(post.content, { text: words, linkPreview: null, mentions: who });
  const picture = S.METHODS.sendFileByUrl({ chatId: GROUP, urlFile: 'https://x/a.png', fileName: 'a.png', caption: words });
  assert.deepEqual(picture.content.mentions, who);
  assert.deepEqual(S.METHODS.editMessage({ chatId: GROUP, idMessage: 'X', message: words }).mentions, who);
});

test('a marked @all in a group message tags everyone, the mark taken out, for a post, a caption and an edit (SMADPickleBot #3390)', async () => {
  const words = 'Courts open @\u2060all, ask @15550003333';
  const reads = 'Courts open @all, ask @15550003333';
  const post = S.METHODS.sendMessage({ chatId: GROUP, message: words }).content;
  assert.deepEqual(post, { text: reads, linkPreview: null, mentions: ['15550003333@s.whatsapp.net'], mentionAll: true });
  const picture = S.METHODS.sendFileByUrl({ chatId: GROUP, urlFile: 'https://x/a.png', fileName: 'a.png', caption: '@\u2060All hi' }).content;
  assert.deepEqual([picture.caption, picture.mentionAll], ['@All hi', true]);
  const edited = S.METHODS.editMessage({ chatId: GROUP, idMessage: 'X', message: words });
  assert.deepEqual([edited.text, edited.mentionAll], [reads, true]);
  // what goes on the wire, by the library's own builder: WhatsApp's everyone tag beside the numbers
  const { generateWAMessageContent } = await import('baileys');
  const wire = (await generateWAMessageContent(post, {})).extendedTextMessage;
  assert.deepEqual([wire.text, wire.contextInfo.nonJidMentions, wire.contextInfo.mentionedJid], [reads, 1, ['15550003333@s.whatsapp.net']]);
});

test('no everyone tag: a plain @all, a longer word, and a direct message, whose mark is still taken out', () => {
  for (const words of ['Hey @all', 'ask @\u2060allen', 'mail x@all.example']) {
    const { content } = S.METHODS.sendMessage({ chatId: GROUP, message: words });
    assert.deepEqual([content.text, 'mentionAll' in content], [words, false], words);
  }
  assert.deepEqual(S.METHODS.sendMessage({ chatId: '15550002222@c.us', message: 'hi @\u2060all' }).content, { text: 'hi @all', linkPreview: null });
});

test('no tag, no mentions: a name, an email address, a short or joined number, and any direct message', () => {
  for (const words of ['hi @Ann Alpha', 'write to ann@15550003333.example', '@123456', '@15550003333abc', '5 @ 7pm']) {
    assert.equal('mentions' in S.METHODS.sendMessage({ chatId: GROUP, message: words }).content, false, words);
  }
  assert.equal('mentions' in S.METHODS.sendMessage({ chatId: '15550002222@c.us', message: '@15550003333' }).content, false);
  assert.equal('mentions' in S.METHODS.editMessage({ chatId: GROUP, idMessage: 'X', message: 'new' }), false);
});

test('ids: a group id stays, @c.us becomes @s.whatsapp.net and back, a device suffix is dropped', () => {
  assert.equal(S.toJid(GROUP), GROUP);
  assert.equal(S.toJid('15550002222'), '15550002222@s.whatsapp.net');
  assert.equal(S.toChatId(ME), '15550001111@c.us');
  assert.throws(() => S.toJid(''), /chatId is required/);
  assert.throws(() => S.toJid('nonsense'), /not a chat id/);
});

test('refusals happen before anything is sent: empty words, a missing id', () => {
  assert.throws(() => S.METHODS.sendMessage({ chatId: GROUP, message: '  ' }), /message is required/);
  assert.throws(() => S.METHODS.sendReaction({ chatId: GROUP }), /idMessage is required/);
});

test('what no host calls is not carried: polls, checkWhatsapp, getSettings, getContacts, the journals (#2874)', () => {
  for (const m of ['sendPoll', 'checkWhatsapp', 'getSettings', 'getContacts', 'lastIncomingMessages', 'lastOutgoingMessages']) {
    assert.equal(S.METHODS[m], undefined, m);
  }
  assert.equal(S.messageData({ pollCreationMessage: { name: 'q', options: [] } }), null);
});

test('reaction, edit and delete carry the id; an empty reaction takes it off', () => {
  assert.deepEqual(S.METHODS.sendReaction({ chatId: GROUP, idMessage: 'X', reaction: '' }),
    { op: 'react', jid: GROUP, id: 'X', text: '' });
  assert.equal(S.METHODS.editMessage({ chatId: GROUP, idMessage: 'X', message: 'new' }).text, 'new');
  assert.deepEqual(S.METHODS.deleteMessage({ chatId: GROUP, idMessage: 'X' }), { op: 'delete', jid: GROUP, id: 'X' });
});

test('a file by url is an image when its name says so, else a document', () => {
  assert.ok(S.METHODS.sendFileByUrl({ chatId: GROUP, urlFile: 'https://x/a.png', fileName: 'a.png' }).content.image);
  assert.ok(S.METHODS.sendFileByUrl({ chatId: GROUP, urlFile: 'https://x/a.pdf', fileName: 'a.pdf' }).content.document);
});

test("getGroupData's answer: participants with GREEN-API's admin flags and the description", () => {
  const got = S.groupData({ id: GROUP, subject: 'S', desc: 'D', owner: ME, participants: [
    { id: '15550002222@s.whatsapp.net', admin: 'superadmin' }, { id: '15550003333@s.whatsapp.net', admin: null }] });
  assert.equal(got.description, 'D');
  assert.deepEqual(got.participants, [
    { id: '15550002222@c.us', isAdmin: true, isSuperAdmin: true },
    { id: '15550003333@c.us', isAdmin: false, isSuperAdmin: false }]);
});

const incoming = (message, extra = {}) => ({
  key: { remoteJid: GROUP, id: 'M1', fromMe: false, participant: '15550002222@s.whatsapp.net' },
  messageTimestamp: 1796334000, pushName: 'Pat', message, ...extra,
});

test('incoming on Baileys 7: a sender or a chat named by WhatsApp\'s own id is reported by its phone number when given', () => {
  const inGroup = S.webhookFor({ ...incoming({ conversation: 'In!' }),
    key: { remoteJid: GROUP, id: 'M7', fromMe: false, participant: '99887766@lid', participantAlt: '15550002222@s.whatsapp.net' } },
  { instance: '7105', wid: ME });
  assert.equal(inGroup.senderData.sender, '15550002222@c.us');
  const direct = S.webhookFor({ ...incoming({ conversation: 'hi' }),
    key: { remoteJid: '99887766@lid', remoteJidAlt: '15550002222@s.whatsapp.net', id: 'M8', fromMe: false } },
  { instance: '7105', wid: ME });
  assert.deepEqual([direct.senderData.chatId, direct.senderData.sender], ['15550002222@c.us', '15550002222@c.us']);
  // with no phone number given, the id is passed on as it came
  assert.equal(S.phoneFirst('99887766@lid', ''), '99887766@lid');
  assert.equal(S.phoneFirst('15550002222@s.whatsapp.net', '99887766@lid'), '15550002222@s.whatsapp.net');
});

test('incoming: a plain text is incomingMessageReceived textMessage with sender and chat', () => {
  const hook = S.webhookFor(incoming({ conversation: 'In!' }), { instance: '7105', wid: ME });
  assert.equal(hook.typeWebhook, 'incomingMessageReceived');
  assert.equal(hook.idMessage, 'M1');
  assert.deepEqual(hook.senderData, { chatId: GROUP, chatName: '', sender: '15550002222@c.us', senderName: 'Pat', senderContactName: '' });
  assert.deepEqual(hook.messageData, { typeMessage: 'textMessage', textMessageData: { textMessage: 'In!' } });
});

test('incoming: a reply is quotedMessage with the stanza id it answers', () => {
  const hook = S.webhookFor(incoming({ extendedTextMessage: { text: 'me too', contextInfo: {
    stanzaId: 'Q1', participant: '15550003333@s.whatsapp.net', quotedMessage: { conversation: 'who is in?' } } } }),
  { instance: '7105', wid: ME });
  assert.equal(hook.messageData.typeMessage, 'quotedMessage');
  assert.equal(hook.messageData.quotedMessage.stanzaId, 'Q1');
  assert.equal(hook.messageData.quotedMessage.textMessage, 'who is in?');
});

test('incoming: a reaction names the message it is on', () => {
  const hook = S.webhookFor(incoming({ reactionMessage: { text: '👍', key: { id: 'Q2', remoteJid: GROUP, participant: ME } } }),
    { instance: '7105', wid: ME });
  assert.equal(hook.messageData.typeMessage, 'reactionMessage');
  assert.equal(hook.messageData.extendedTextMessageData.text, '👍');
  assert.equal(hook.messageData.quotedMessage.stanzaId, 'Q2');
});

test('incoming: an edit is the editedMessage webhook with the new words and the edited id', () => {
  const hook = S.webhookFor(incoming({ protocolMessage: { key: { id: 'E1' }, editedMessage: { conversation: 'fixed' } } }),
    { instance: '7105', wid: ME });
  assert.equal(hook.typeWebhook, 'editedMessage');
  assert.deepEqual(hook.messageData.editedMessageData, { textMessage: 'fixed', stanzaId: 'E1' });
});

test("this account's own post: from the phone outgoingMessageReceived, from the gateway outgoingAPIMessageReceived", () => {
  const own = incoming({ conversation: 'x' }, { key: { remoteJid: GROUP, id: 'O1', fromMe: true } });
  assert.equal(S.webhookFor(own, { instance: '7105', wid: ME }).typeWebhook, 'outgoingMessageReceived');
  assert.equal(S.webhookFor(own, { instance: '7105', wid: ME, sentByGateway: true }).typeWebhook, 'outgoingAPIMessageReceived');
  assert.equal(S.webhookFor(own, { instance: '7105', wid: ME }).senderData.sender, '15550001111@c.us');
});

test('an image carries its caption and the downloadUrl the host stored it at', () => {
  const hook = S.webhookFor(incoming({ imageMessage: { caption: 'court 2', mimetype: 'image/jpeg' } }),
    { instance: '7105', wid: ME, media: { downloadUrl: 'http://gw/media/M1' } });
  assert.equal(hook.messageData.typeMessage, 'imageMessage');
  assert.equal(hook.messageData.fileMessageData.caption, 'court 2');
  assert.equal(hook.messageData.fileMessageData.downloadUrl, 'http://gw/media/M1');
});

test("a delete for everyone (a REVOKE) is GREEN-API's deletedMessage naming the deleted message", () => {
  const hook = S.webhookFor(incoming({ protocolMessage: { type: 0, key: { id: 'GONE1', remoteJid: GROUP } } }),
    { instance: '7105', wid: ME });
  assert.equal(hook.typeWebhook, 'incomingMessageReceived');
  assert.deepEqual(hook.messageData, { typeMessage: 'deletedMessage', deletedMessageData: { stanzaId: 'GONE1' } });
});

test('a protocol or key message is no webhook (GREEN-API reports none)', () => {
  assert.equal(S.webhookFor(incoming({ protocolMessage: { type: 3 } }), { instance: '7105', wid: ME }), null);
  assert.equal(S.webhookFor(incoming(null), { instance: '7105', wid: ME }), null);
});

test('state: open is authorized, a close or a connect is starting, only a logout is notAuthorized', () => {
  assert.equal(S.stateWebhook('open', { instance: '7105', wid: ME }).stateInstance, 'authorized');
  // #2919: a socket the server closed is reconnected in 3 s, so it is GREEN-API's starting, never an outage.
  assert.equal(S.stateWebhook('close', { instance: '7105', wid: ME }).stateInstance, 'starting');
  assert.equal(S.stateWord('connecting'), 'starting');
  assert.equal(S.stateWord('loggedOut'), 'notAuthorized');
  assert.equal(S.stateWord(undefined), 'notAuthorized');   // before the first connect: not linked yet
});
