// What GREEN-API keeps on its servers and Baileys keeps nowhere: the recent messages (for a reaction, an edit or a
// delete to name its message by id alone, for a resend request, and for the journal and history methods) and the
// contacts. One JSON file, written at most every few seconds; kept KEEP_DAYS days.
'use strict';
const fs = require('fs');
const path = require('path');
const shapes = require('./shapes');

const KEEP_DAYS = 8;          // the journals answer up to a week back
const SAVE_EVERY_MS = 3000;

class Journal {
  constructor(file, { now = () => Date.now(), write = true } = {}) {
    this.file = file;
    this.now = now;
    this.write = write;
    this.messages = new Map();   // id -> {id, key, chatId, outgoing, sentByGateway, timestamp, typeMessage, text, raw}
    this.people = new Map();     // jid -> {id, name, notify}
    this.timer = null;
    if (write && fs.existsSync(file)) {
      try {
        const saved = JSON.parse(fs.readFileSync(file, 'utf8'));
        for (const m of saved.messages || []) this.messages.set(m.id, m);
        for (const c of saved.contacts || []) this.people.set(c.id, c);
      } catch (_) { /* a damaged journal starts empty; the chats themselves are WhatsApp's */ }
    }
  }

  /** One message seen or sent. `ours`: sent through the gateway. */
  add(msg, ours = false) {
    const key = msg.key || {};
    if (!key.id) return;
    const data = shapes.messageData(msg.message) || {};
    const text = data.textMessageData?.textMessage ?? data.extendedTextMessageData?.text
      ?? data.fileMessageData?.caption ?? '';
    this.messages.set(key.id, {
      id: key.id, key: { remoteJid: key.remoteJid, id: key.id, fromMe: Boolean(key.fromMe), participant: key.participant },
      chatId: shapes.toChatId(key.remoteJid), outgoing: Boolean(key.fromMe), sentByGateway: Boolean(ours),
      timestamp: Number(msg.messageTimestamp) || Math.floor(this.now() / 1000),
      typeMessage: data.typeMessage || 'unknown', text, raw: msg.message || null,
      sender: shapes.toChatId(key.fromMe ? '' : (key.participant || key.remoteJid)), senderName: msg.pushName || '',
    });
    this.save();
  }

  /** The Baileys key of message `id`, for a reaction, edit or delete; a message never seen is taken as this account's
   * own in `jid` (what GREEN-API's callers send: its own posts). */
  key(id, jid) {
    const m = this.messages.get(id);
    return m ? m.key : { remoteJid: jid, id, fromMe: true };
  }

  /** The whole stored message, for quoting it in a reply; undefined when never seen. */
  raw(id) {
    const m = this.messages.get(id);
    return m && m.raw ? { key: m.key, message: m.raw } : undefined;
  }

  /** What a resend request asks for: the content of a message this device sent. */
  content(id) {
    const m = this.messages.get(id);
    return m && m.outgoing ? m.raw || undefined : undefined;
  }

  contacts(list) {
    for (const c of list || []) {
      if (!c.id) continue;
      this.people.set(c.id, { ...(this.people.get(c.id) || {}), ...c });
    }
    this.save();
  }

  contact(jid) { return this.people.get(jid); }

  /** GREEN-API's getContacts answer. */
  contactList() {
    return [...this.people.values()].map((c) => ({
      id: shapes.toChatId(c.id), name: c.name || c.notify || '', contactName: c.name || '',
      type: String(c.id).endsWith('@g.us') ? 'group' : 'user',
    }));
  }

  /** GREEN-API's journal answers (lastIncomingMessages / lastOutgoingMessages): the last `minutes`, newest first. */
  recent(direction, minutes) {
    const since = Math.floor(this.now() / 1000) - minutes * 60;
    const out = direction === 'outgoing';
    return [...this.messages.values()]
      .filter((m) => m.outgoing === out && m.timestamp >= since)
      .sort((a, b) => b.timestamp - a.timestamp)
      .map((m) => this.row(m));
  }

  /** GREEN-API's getChatHistory answer: the chat's newest `count`, newest first. */
  history(chatId, count) {
    return [...this.messages.values()].filter((m) => m.chatId === chatId)
      .sort((a, b) => b.timestamp - a.timestamp).slice(0, count).map((m) => this.row(m));
  }

  row(m) {
    return {
      type: m.outgoing ? 'outgoing' : 'incoming', idMessage: m.id, timestamp: m.timestamp, typeMessage: m.typeMessage,
      chatId: m.chatId, textMessage: m.text, senderId: m.sender, senderName: m.senderName,
      sendByApi: m.sentByGateway, statusMessage: m.outgoing ? 'sent' : undefined,
    };
  }

  prune() {
    const cut = Math.floor(this.now() / 1000) - KEEP_DAYS * 86400;
    for (const [id, m] of this.messages) if (m.timestamp < cut) this.messages.delete(id);
  }

  save() {
    if (!this.write || this.timer) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.prune();
      fs.mkdirSync(path.dirname(this.file), { recursive: true });
      const tmp = `${this.file}.tmp`;
      fs.writeFileSync(tmp, JSON.stringify({ messages: [...this.messages.values()], contacts: [...this.people.values()] }));
      fs.renameSync(tmp, this.file);
    }, SAVE_EVERY_MS);
    this.timer.unref?.();
  }
}

module.exports = { Journal, KEEP_DAYS };
