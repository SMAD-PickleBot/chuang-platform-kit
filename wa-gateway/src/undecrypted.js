'use strict';
// Which incoming messages this device could not decrypt, and which of them arrived later.
//
// Baileys logs a decrypt failure at error and asks WhatsApp to have the sender send the message again, up to five
// times. Whether a retry then worked was written nowhere: three "failed to decrypt message" lines followed by
// silence read the same for a message that arrived on its fourth try and one that never did. This says which.
//
// Never a chat id, a number or a word of the message: the message id, whether it was a group's, and seconds.

const CIPHERTEXT = 2;        // proto.WebMessageInfo.StubType.CIPHERTEXT: Baileys' placeholder for what it could not read
const MAX_WAITING = 500;     // ids remembered; the oldest is forgotten first

/** A tracker over the gateway's logger. `see(message, now)` is called for every message Baileys hands over and
 *  answers 'undecrypted' the first time a placeholder is seen (one warn line), 'recovered' when a message whose
 *  placeholder was seen arrives readable (one info line with the seconds it took), '' otherwise. */
function tracker(log, max = MAX_WAITING) {
  const waiting = new Map();   // message id -> when its placeholder was first seen, ms
  return {
    waiting,
    see(m, now = Date.now()) {
      const id = m && m.key && m.key.id;
      if (!id) return '';
      const group = String(m.key.remoteJid || '').endsWith('@g.us');
      if (!m.message && m.messageStubType === CIPHERTEXT) {
        if (waiting.has(id)) return '';
        waiting.set(id, now);
        if (waiting.size > max) waiting.delete(waiting.keys().next().value);
        const why = String((m.messageStubParameters || [])[0] || '').slice(0, 80);
        log.warn({ id, group, why }, 'an incoming message could not be decrypted; its sender is asked to send it again');
        return 'undecrypted';
      }
      if (m.message && waiting.has(id)) {
        const after_s = Math.round((now - waiting.get(id)) / 1000);
        waiting.delete(id);
        log.info({ id, group, after_s }, 'a message that could not be decrypted arrived on a retry');
        return 'recovered';
      }
      return '';
    },
  };
}

module.exports = { tracker, CIPHERTEXT };
