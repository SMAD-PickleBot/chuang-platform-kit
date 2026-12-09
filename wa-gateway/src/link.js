'use strict';
// Whether the gateway's link to WhatsApp is down long enough, or drops often enough, to be an alarm
// (SMADPickleBot #3068). WhatsApp closes a linked device's stream now and then (a 503, "service unavailable"), and the
// gateway reconnects 3 s later: one such drop is a warning, never an alarm. What is an alarm is a link that stays down
// (no `open` within DOWN_ALARM_MS of a close) or that keeps dropping (FLAP_COUNT closes within FLAP_WINDOW_MS): one
// ERROR line and one Sentry report each: the down alarm once an outage, the flapping alarm once a run of drops (told
// again only after a window with fewer than FLAP_COUNT closes).
//
// Baileys logs a closed stream as an error itself (`stream errored out`); ship-logs.js sends that line at WARNING,
// since only the gateway knows whether its reconnect worked: a library never sets the level for its caller.

const DOWN_ALARM_MS = 60 * 1000;
const FLAP_COUNT = 5;
const FLAP_WINDOW_MS = 10 * 60 * 1000;

class LinkWatch {
  /**
   * `log` (warn, error), `report(name, extra)` (Sentry's capture), `now()` in ms and `later(fn, ms)` (setTimeout):
   * each passed in, so a suite runs the clock.
   */
  constructor({ log, report = () => {}, now = () => Date.now(), later = (fn, ms) => setTimeout(fn, ms) }) {
    this.log = log;
    this.report = report;
    this.now = now;
    this.later = later;
    this.closes = [];         // the times of the recent closes, newest last
    this.downSince = null;    // when the link closed, null while it is open
    this.toldDown = false;    // the down alarm said for this outage
    this.toldFlap = false;    // the flapping alarm said since the link last held
  }

  /** The link closed (`code`, WhatsApp's status): a warning; an alarm when it is the FLAP_COUNT-th in the window. */
  closed(code) {
    const at = this.now();
    if (this.downSince === null) {
      this.downSince = at;
      this.toldDown = false;
      this.later(() => this.check(), DOWN_ALARM_MS);
    }
    this.closes = this.closes.filter((t) => at - t < FLAP_WINDOW_MS).concat([at]);
    if (this.closes.length < FLAP_COUNT) this.toldFlap = false;   // the window went quiet: a new run of drops is told
    else if (!this.toldFlap) {
      this.toldFlap = true;
      const minutes = Math.round(FLAP_WINDOW_MS / 60000);
      this.log.error({ code, closes: this.closes.length, minutes }, 'the WhatsApp link keeps dropping');
      this.report('the WhatsApp link keeps dropping', { level: 'error', tags: { code: String(code ?? '') } });
    }
  }

  /** The link is open again: the outage is over, and a later one is told afresh. */
  opened() {
    const was = this.downSince;
    this.downSince = null;
    if (this.toldDown && was !== null) {
      this.log.warn({ down_s: Math.round((this.now() - was) / 1000) }, 'the WhatsApp link is open again');
    }
    this.toldDown = false;
  }

  /** DOWN_ALARM_MS after a close: still down is the alarm, said once for the outage. */
  check() {
    if (this.downSince === null || this.toldDown) return;
    const down = this.now() - this.downSince;
    if (down < DOWN_ALARM_MS) return;
    this.toldDown = true;
    this.log.error({ down_s: Math.round(down / 1000) }, 'the WhatsApp link has been down a minute');
    this.report('the WhatsApp link has been down a minute', { level: 'error' });
  }
}

module.exports = { LinkWatch, DOWN_ALARM_MS, FLAP_COUNT, FLAP_WINDOW_MS };
