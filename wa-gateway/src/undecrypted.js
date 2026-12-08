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
const GIVE_UP_MS = 120000;   // a retry measured on 12/7/26 took 2 s; two minutes with none is a message lost

/** A tracker over the gateway's logger. `see(message, now)` is called for every message Baileys hands over and
 *  answers 'undecrypted' the first time a placeholder is seen (one warn line), 'recovered' when a message whose
 *  placeholder was seen arrives readable (one info line with the seconds it took), '' otherwise. */
function tracker(log, max = MAX_WAITING) {
  const waiting = new Map();   // message id -> { at: when its placeholder was first seen (ms), group, why }
  const lost = new Set();      // ids already said as never decrypted, so a late arrival can be said too
  return {
    waiting,
    lost,
    see(m, now = Date.now()) {
      const id = m && m.key && m.key.id;
      if (!id) return '';
      const group = String(m.key.remoteJid || '').endsWith('@g.us');
      if (!m.message && m.messageStubType === CIPHERTEXT) {
        if (waiting.has(id)) return '';
        const why = String((m.messageStubParameters || [])[0] || '').slice(0, 80);
        waiting.set(id, { at: now, group, why });
        if (waiting.size > max) waiting.delete(waiting.keys().next().value);
        log.warn({ id, group, why }, 'an incoming message could not be decrypted; its sender is asked to send it again');
        return 'undecrypted';
      }
      if (m.message && lost.has(id)) {
        lost.delete(id);
        log.info({ id, group }, 'a message given up on as never decrypted arrived after all');
        return 'recovered';
      }
      if (m.message && waiting.has(id)) {
        const after_s = Math.round((now - waiting.get(id).at) / 1000);
        waiting.delete(id);
        log.info({ id, group, after_s }, 'a message that could not be decrypted arrived on a retry');
        return 'recovered';
      }
      return '';
    },
    /** Says, once each and at error, every placeholder no retry has brought within `giveUp` ms: the real failure,
     *  and the line an alert is for. Answers how many it said. The gateway calls it on a timer. */
    sweep(now = Date.now(), giveUp = GIVE_UP_MS) {
      let said = 0;
      for (const [id, w] of [...waiting]) {
        if (now - w.at < giveUp) continue;
        waiting.delete(id);
        lost.add(id);
        if (lost.size > max) lost.delete(lost.values().next().value);
        log.error({ id, group: w.group, why: w.why, waited_s: Math.round((now - w.at) / 1000) },
          'an incoming message was never decrypted: no retry brought it');
        said += 1;
      }
      return said;
    },
  };
}

module.exports = { tracker, CIPHERTEXT, GIVE_UP_MS };
