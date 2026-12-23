// The GREEN-API shapes, spoken over Baileys: pure translations with no socket, so each is tested alone.
//
// A host that calls GREEN-API through the kit's Python `wa_gateway` module swaps to this gateway by one setting,
// WA_GATEWAY_URL (`wa_gateway.api_host`), with no caller changed: the gateway answers GREEN-API's own paths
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

/**
 * `{mentions}` for a group message whose words tag someone, `{}` otherwise (SMADPickleBot #3374). A tag is '@' and a
 * number, as WhatsApp writes one in an incoming message; WhatsApp shows and notifies it as a tag only when the message
 * also lists who was tagged, which Baileys takes as `mentions`. Without the list the group reads a bare number.
 */
function tagged(chatId, text) {
  if (!String(chatId || '').endsWith('@g.us')) return {};
  const numbers = [...String(text || '').matchAll(/(?<![\w@.])@(\d{7,15})(?!\w)/g)].map((m) => `${m[1]}@s.whatsapp.net`);
  return { ...(numbers.length ? { mentions: [...new Set(numbers)] } : {}),
           ...(marked(text) ? { mentionAll: true } : {}) };
}

/**
 * A host's own mark that an @all is to notify the whole group (SMADPickleBot #3390): '@', U+2060 (a word joiner, which
 * shows nothing) and 'all'. A plain '@all' stays words, so a host's automatic posts that say it notify nobody. It rides
 * in the words, as a tag's number does, so a post, a caption and an edit all carry it through every hop to here.
 */
const ALL_MARK = /@\u2060(all)(?!\w)/gi;
function marked(text) { return String(text || '').search(ALL_MARK) >= 0; }

/** The words as the chat reads them: every mark taken out, whatever the chat. */
function plain(text) { return typeof text === 'string' ? text.replace(ALL_MARK, '@$1') : text; }

// --- requests: GREEN-API body -> what to hand Baileys ----------------------------------------------------------

/** The GREEN-API methods this gateway answers, each to a plan: `{op, ...}` the socket layer carries out. */
const METHODS = {
  sendMessage: (b) => {
    requireText(b.message, 'message');
    // linkPreview null: Baileys otherwise fetches every address in the text to draw a preview, through
    // link-preview-js, which this gateway does not install; each send then logged "url generation failed" and went
    // with no preview anyway (SMADPickleBot #3013, 66 of 66 sends on 12/7/26). No preview is what members have had
    // since the gateway took over, now on purpose and with no fetch from the VM.
    return { op: 'send', jid: toJid(b.chatId),
             content: { text: plain(b.message), linkPreview: null, ...tagged(b.chatId, b.message) },
             quoted: b.quotedMessageId || null };
  },
  sendFileByUrl: (b) => {
    if (!b.urlFile) throw new Error('urlFile is required');
    const name = b.fileName || 'file';
    const image = /\.(jpe?g|png|webp|gif)$/i.test(name);
    const content = image
      ? { image: { url: b.urlFile }, caption: plain(b.caption) || undefined }
      : { document: { url: b.urlFile }, fileName: name, caption: plain(b.caption) || undefined };
    return { op: 'send', jid: toJid(b.chatId), content: { ...content, ...tagged(b.chatId, b.caption) },
             quoted: b.quotedMessageId || null };
  },
  sendReaction: (b) => ({
    op: 'react', jid: toJid(b.chatId), id: required(b.idMessage, 'idMessage'), text: b.reaction || '',
  }),
  editMessage: (b) => {
    requireText(b.message, 'message');
    return { op: 'edit', jid: toJid(b.chatId), id: required(b.idMessage, 'idMessage'), text: plain(b.message),
             ...tagged(b.chatId, b.message) };
  },
  deleteMessage: (b) => ({ op: 'delete', jid: toJid(b.chatId), id: required(b.idMessage, 'idMessage') }),
  getGroupData: (b) => ({ op: 'group', jid: toJid(required(b.groupId, 'groupId')) }),
  addGroupParticipant: (b) => ({
    op: 'participants', action: 'add', jid: toJid(required(b.groupId, 'groupId')),
    who: toJid(required(b.participantChatId, 'participantChatId')),
  }),
  removeGroupParticipant: (b) => ({
    op: 'participants', action: 'remove', jid: toJid(required(b.groupId, 'groupId')),
    who: toJid(required(b.participantChatId, 'participantChatId')),
  }),
  getContactInfo: (b) => ({ op: 'contact', jid: toJid(required(b.chatId, 'chatId')) }),
  getStateInstance: () => ({ op: 'state' }),
  // Deliberately not carried (SMADPickleBot #2874: a transition's gateway carries only what a host still calls): polls
  // (sendPoll), checkWhatsapp, getSettings, getContacts and the two message journals; each answers 501.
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
    owner: toChatId(meta.ownerPn || meta.owner || ''),   // Baileys 7: owner is WhatsApp's own id, ownerPn the phone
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

/**
 * GREEN-API's state words from the socket's connection state. A plain `close` is the step before the gateway's own
 * reconnect, so it is `starting`, which a host debounces; only `loggedOut` (the phone ended the link, a QR or link code
 * is needed again) is `notAuthorized`, which a host treats as an outage at once. SMADPickleBot #2919: WhatsApp's server
 * closed the socket (428) at 12:21:45 PM PT 12/4/26, the gateway was open again 3.8 s later, and `close` read as
 * `notAuthorized` paged the account's owner for a reconnect.
 */
function stateWord(connection) {
  return { open: 'authorized', connecting: 'starting', close: 'starting', loggedOut: 'notAuthorized' }[connection]
    || 'notAuthorized';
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
  return null;   // a poll and anything else GREEN-API reports but no host reads is no webhook (#2874)
}

function quotedFrom(ctx) {
  const q = unwrap(ctx.quotedMessage) || {};
  const text = q.conversation || q.extendedTextMessage?.text || q.imageMessage?.caption || '';
  const typeMessage = q.conversation !== undefined ? 'textMessage'
    : q.extendedTextMessage ? 'extendedTextMessage' : Object.keys(q)[0] || 'textMessage';
  return { stanzaId: ctx.stanzaId, participant: toChatId(ctx.participant || ''), typeMessage, textMessage: text };
}

/** A jid by its phone number when Baileys gives one: version 7 may name a chat or a sender by WhatsApp's own id
 * (`@lid`) with the phone number beside it (`remoteJidAlt`, `participantAlt`), and a caller knows people by phone. */
function phoneFirst(jid, alt) {
  const id = String(jid || '');
  const other = String(alt || '');
  return id.endsWith('@lid') && other.endsWith('@s.whatsapp.net') ? other : id;
}

/** The whole webhook for one Baileys message: incomingMessageReceived, or for this account's own message
 * outgoingMessageReceived (sent from another device, the phone) / outgoingAPIMessageReceived (sent by the gateway).
 * Null for a message GREEN-API would not report. */
function webhookFor(msg, { instance, wid, sentByGateway = false, chatName = '', media = {} } = {}) {
  const data = messageData(msg.message, media);
  if (!data) return null;
  const key = msg.key || {};
  const chat = phoneFirst(key.remoteJid, key.remoteJidAlt);
  const chatId = toChatId(chat);
  const group = chatId.endsWith('@g.us');
  const sender = key.fromMe ? toChatId(wid)
    : toChatId(group ? phoneFirst(key.participant || '', key.participantAlt) : chat);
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
  toJid, toChatId, phoneFirst, METHODS, groupData, stateWord, messageData, webhookFor, stateWebhook,
};
