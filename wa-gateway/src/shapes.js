// The GREEN-API shapes, spoken over Baileys: pure translations with no socket, so each is tested alone.
//
// A host that calls GREEN-API through the kit's Python `greenapi` module swaps to this gateway by one setting,
// GREENAPI_API_URL (`greenapi.api_host`), with no caller changed: the gateway answers GREEN-API's own paths
// (`/waInstance<id>/<method>/<token>`), request bodies and response shapes, and posts incoming events to the host's
// webhook in GREEN-API's webhook JSON. Nothing here names a project.
'use strict';

// --- ids ---------------------------------------------------------------------------------------------------------

/** GREEN-API's chat id (`<digits>@c.us`, a group's `<id>@g.us`) as Baileys' jid (`<digits>@s.whatsapp.net`). */
function toJid(chatId) {
  const id = String(chatId || '').trim();
  if (!id) throw new Error('chatId is required');
  if (id.endsWith('@g.us') || id.endsWith('@s.whatsapp.net') || id.endsWith('@lid')) return id;
  if (id.endsWith('@c.us')) return `${id.slice(0, -5)}@s.whatsapp.net`;
  if (/^\d{6,}$/.test(id)) return `${id}@s.whatsapp.net`;
  throw new Error(`not a chat id: ${id.replace(/\d(?=\d{4})/g, '*')}`);
}

/** Baileys' jid as GREEN-API's chat id; a device suffix (`:28`) is dropped, as GREEN-API shows none. */
function toChatId(jid) {
  const id = String(jid || '');
  if (!id) return '';
  if (id.endsWith('@g.us') || id.endsWith('@lid') || id.endsWith('@broadcast')) return id;
  const user = id.split('@')[0].split(':')[0];
  return `${user}@c.us`;
}

// --- requests: GREEN-API body -> what to hand Baileys ----------------------------------------------------------

/** The GREEN-API methods this gateway answers, each to a plan: `{op, ...}` the socket layer carries out. */
const METHODS = {
  sendMessage: (b) => {
    requireText(b.message, 'message');
    return { op: 'send', jid: toJid(b.chatId), content: { text: b.message }, quoted: b.quotedMessageId || null };
  },
  sendFileByUrl: (b) => {
    if (!b.urlFile) throw new Error('urlFile is required');
    const name = b.fileName || 'file';
    const image = /\.(jpe?g|png|webp|gif)$/i.test(name);
    const content = image
      ? { image: { url: b.urlFile }, caption: b.caption || undefined }
      : { document: { url: b.urlFile }, fileName: name, caption: b.caption || undefined };
    return { op: 'send', jid: toJid(b.chatId), content, quoted: b.quotedMessageId || null };
  },
  sendReaction: (b) => ({
    op: 'react', jid: toJid(b.chatId), id: required(b.idMessage, 'idMessage'), text: b.reaction || '',
  }),
  editMessage: (b) => {
    requireText(b.message, 'message');
    return { op: 'edit', jid: toJid(b.chatId), id: required(b.idMessage, 'idMessage'), text: b.message };
  },
  deleteMessage: (b) => ({ op: 'delete', jid: toJid(b.chatId), id: required(b.idMessage, 'idMessage') }),
  sendPoll: (b) => {
    requireText(b.message, 'message');
    const values = (b.options || []).map((o) => o.optionName).filter(Boolean);
    if (values.length < 2) throw new Error('a poll needs at least two options');
    return {
      op: 'send', jid: toJid(b.chatId), quoted: null,
      content: { poll: { name: b.message, values, selectableCount: b.multipleAnswers === false ? 1 : 0 } },
    };
  },
  getGroupData: (b) => ({ op: 'group', jid: toJid(required(b.groupId, 'groupId')) }),
  addGroupParticipant: (b) => ({
    op: 'participants', action: 'add', jid: toJid(required(b.groupId, 'groupId')),
    who: toJid(required(b.participantChatId, 'participantChatId')),
  }),
  removeGroupParticipant: (b) => ({
    op: 'participants', action: 'remove', jid: toJid(required(b.groupId, 'groupId')),
    who: toJid(required(b.participantChatId, 'participantChatId')),
  }),
  checkWhatsapp: (b) => ({ op: 'exists', number: String(required(b.phoneNumber, 'phoneNumber')).replace(/\D/g, '') }),
  getContactInfo: (b) => ({ op: 'contact', jid: toJid(required(b.chatId, 'chatId')) }),
  getContacts: () => ({ op: 'contacts' }),
  getChatHistory: (b) => ({ op: 'history', chatId: toChatId(toJid(b.chatId)), count: Number(b.count) || 100 }),
  lastIncomingMessages: (b) => ({ op: 'journal', direction: 'incoming', minutes: Number(b.minutes) || 1440 }),
  lastOutgoingMessages: (b) => ({ op: 'journal', direction: 'outgoing', minutes: Number(b.minutes) || 1440 }),
  getStateInstance: () => ({ op: 'state' }),
  getSettings: () => ({ op: 'settings' }),
};

function required(v, name) {
  if (v === undefined || v === null || v === '') throw new Error(`${name} is required`);
  return v;
}

function requireText(v, name) {
  if (!String(v || '').trim()) throw new Error(`${name} is required`);
}

// --- answers: Baileys results -> GREEN-API response JSON --------------------------------------------------------

/** GREEN-API's getGroupData answer from Baileys' groupMetadata. */
function groupData(meta) {
  return {
    groupId: meta.id,
    owner: toChatId(meta.owner || ''),
    subject: meta.subject || '',
    creation: meta.creation || 0,
    participants: (meta.participants || []).map((p) => ({
      id: toChatId(p.phoneNumber || p.jid || p.id),
      isAdmin: p.admin === 'admin' || p.admin === 'superadmin',
      isSuperAdmin: p.admin === 'superadmin',
    })),
    subjectTime: meta.subjectTime || 0,
    subjectOwner: toChatId(meta.subjectOwner || ''),
    description: meta.desc || '',
  };
}

/** GREEN-API's state words from the socket's connection state. */
function stateWord(connection) {
  return { open: 'authorized', connecting: 'starting', close: 'notAuthorized' }[connection] || 'notAuthorized';
}

// --- incoming: a Baileys message -> GREEN-API webhook JSON -----------------------------------------------------

const unwrap = (m) => m?.ephemeralMessage?.message || m?.viewOnceMessage?.message || m?.viewOnceMessageV2?.message
  || m?.documentWithCaptionMessage?.message || m;

/** The messageData of GREEN-API's webhook for one Baileys message body, or null for one GREEN-API never reports
 * (a protocol, key or typing message). `media` is {downloadUrl} when the host stored the file. */
function messageData(body, media = {}) {
  const m = unwrap(body);
  if (!m) return null;
  if (m.conversation !== undefined && m.conversation !== null) {
    return { typeMessage: 'textMessage', textMessageData: { textMessage: m.conversation } };
  }
  if (m.reactionMessage) {
    const k = m.reactionMessage.key || {};
    return {
      typeMessage: 'reactionMessage',
      extendedTextMessageData: { text: m.reactionMessage.text || '' },
      quotedMessage: { stanzaId: k.id, participant: toChatId(k.participant || k.remoteJid || ''), typeMessage: 'textMessage' },
    };
  }
  if (m.editedMessage || m.protocolMessage?.editedMessage) {
    const p = m.protocolMessage || m.editedMessage?.message?.protocolMessage || {};
    const edited = p.editedMessage || m.editedMessage?.message || {};
    const text = edited.conversation || edited.extendedTextMessage?.text || '';
    return { typeMessage: 'editedMessage', editedMessageData: { textMessage: text, stanzaId: p.key?.id || '' } };
  }
  // A delete for everyone is a protocol message of type REVOKE (0), naming the deleted message's key: GREEN-API's
  // deletedMessage (SMADPickleBot #2873). Any other protocol message (a key share, a history sync) it never reports.
  if (m.protocolMessage) {
    const p = m.protocolMessage;
    if ((p.type === 0 || p.type === 'REVOKE') && p.key?.id) {
      return { typeMessage: 'deletedMessage', deletedMessageData: { stanzaId: p.key.id } };
    }
    return null;
  }
  const ctx = (m.extendedTextMessage || m.imageMessage || m.videoMessage || m.documentMessage || m.audioMessage
    || m.stickerMessage || {}).contextInfo;
  const quoted = ctx?.stanzaId ? quotedFrom(ctx) : null;
  if (m.extendedTextMessage) {
    const e = m.extendedTextMessage;
    const data = {
      text: e.text || '', description: e.description || '', title: e.title || '',
      previewType: e.matchedText ? 'Link' : 'None', forwardingScore: ctx?.forwardingScore || 0,
      isForwarded: Boolean(ctx?.isForwarded),
    };
    if (quoted) {
      return {
        typeMessage: 'quotedMessage',
        extendedTextMessageData: { ...data, stanzaId: ctx.stanzaId, participant: toChatId(ctx.participant || '') },
        quotedMessage: quoted,
      };
    }
    return { typeMessage: 'extendedTextMessage', extendedTextMessageData: data };
  }
  for (const [kind, field] of [['imageMessage', 'imageMessage'], ['videoMessage', 'videoMessage'],
    ['documentMessage', 'documentMessage'], ['audioMessage', 'audioMessage'], ['stickerMessage', 'stickerMessage']]) {
    if (m[field]) {
      const f = m[field];
      const out = {
        typeMessage: kind,
        fileMessageData: {
          downloadUrl: media.downloadUrl || '', caption: f.caption || '', fileName: f.fileName || '',
          jpegThumbnail: f.jpegThumbnail ? Buffer.from(f.jpegThumbnail).toString('base64') : '',
          mimeType: f.mimetype || '', isAnimated: Boolean(f.isAnimated),
        },
      };
      if (quoted) out.quotedMessage = quoted;
      return out;
    }
  }
  if (m.pollCreationMessage || m.pollCreationMessageV3) {
    const p = m.pollCreationMessage || m.pollCreationMessageV3;
    return {
      typeMessage: 'pollMessage',
      pollMessageData: { name: p.name, options: (p.options || []).map((o) => ({ optionName: o.optionName })),
        multipleAnswers: (p.selectableOptionsCount || 0) !== 1 },
    };
  }
  return null;
}

function quotedFrom(ctx) {
  const q = unwrap(ctx.quotedMessage) || {};
  const text = q.conversation || q.extendedTextMessage?.text || q.imageMessage?.caption || '';
  const typeMessage = q.conversation !== undefined ? 'textMessage'
    : q.extendedTextMessage ? 'extendedTextMessage' : Object.keys(q)[0] || 'textMessage';
  return { stanzaId: ctx.stanzaId, participant: toChatId(ctx.participant || ''), typeMessage, textMessage: text };
}

/** The whole webhook for one Baileys message: incomingMessageReceived, or for this account's own message
 * outgoingMessageReceived (sent from another device, the phone) / outgoingAPIMessageReceived (sent by the gateway).
 * Null for a message GREEN-API would not report. */
function webhookFor(msg, { instance, wid, sentByGateway = false, chatName = '', media = {} } = {}) {
  const data = messageData(msg.message, media);
  if (!data) return null;
  const key = msg.key || {};
  const chatId = toChatId(key.remoteJid);
  const group = chatId.endsWith('@g.us');
  const sender = key.fromMe ? toChatId(wid) : toChatId(group ? (key.participant || '') : key.remoteJid);
  const typeWebhook = !key.fromMe ? 'incomingMessageReceived'
    : sentByGateway ? 'outgoingAPIMessageReceived' : 'outgoingMessageReceived';
  return {
    typeWebhook: data.typeMessage === 'editedMessage' ? 'editedMessage' : typeWebhook,
    instanceData: { idInstance: Number(instance) || instance, wid: toChatId(wid), typeInstance: 'whatsapp' },
    timestamp: Number(msg.messageTimestamp) || Math.floor(Date.now() / 1000),
    idMessage: key.id,
    senderData: {
      chatId, chatName: chatName || (group ? '' : msg.pushName || ''), sender,
      senderName: msg.pushName || '', senderContactName: '',
    },
    messageData: data,
  };
}

/** GREEN-API's stateInstanceChanged webhook. */
function stateWebhook(connection, { instance, wid }) {
  return {
    typeWebhook: 'stateInstanceChanged',
    instanceData: { idInstance: Number(instance) || instance, wid: toChatId(wid), typeInstance: 'whatsapp' },
    timestamp: Math.floor(Date.now() / 1000),
    stateInstance: stateWord(connection),
  };
}

module.exports = {
  toJid, toChatId, METHODS, groupData, stateWord, messageData, webhookFor, stateWebhook,
};
