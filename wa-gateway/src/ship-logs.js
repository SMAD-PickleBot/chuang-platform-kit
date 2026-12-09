'use strict';
// The gateway's log, off the box (SMADPickleBot #3013): reads the gateway's lines on stdin (the host pipes its journal
// in: `journalctl -u wa-gateway -f -n 0 -o cat | node ship-logs.js`) and writes them to Google Cloud Logging.
//
// Until this, the gateway's log stayed in the VM's journal. On 12/7/26 37 refused sends could be read only over SSH,
// and an error of the gateway's reached the host's alerts second hand, through whoever called it.
//
// What leaves the box, and what never does:
//   - only a line that is one JSON object with a pino `level`: the gateway's own and Baileys' structured lines.
//     Anything else is dropped unread, which is what keeps libsignal's session dumps (key material, printed as plain
//     multi-line text) on the box;
//   - in every text of a kept line, each run of six or more digits is cut (`<n>`): a chat id, a phone number, a
//     message's stamp. A line is cut to MAX_CHARS.
//
// Environment (the host's unit sets them):
//   WA_LOG_PROJECT   the Google Cloud project; unset, nothing is sent and the program says so once and reads on
//   WA_LOG_NAME      the log's short name (default wa-gateway)
//   WA_LOG_SERVICE   the service name the entries carry (default wa-gateway)
//   WA_LOG_REGION    the region label (default us-west1)
//
// The token is the VM's own, from the metadata server. A write Google refuses is said on stderr (the journal) and
// the batch is dropped: a log shipper that queues without bound is the next outage.

const SEVERITY = { 10: 'DEBUG', 20: 'DEBUG', 30: 'INFO', 40: 'WARNING', 50: 'ERROR', 60: 'CRITICAL' };
const DROP = new Set(['pid', 'hostname', 'time', 'level']);
// Lines Baileys writes at warn on every healthy connect or lookup. Shipped at INFO: a WARNING that fires on every
// start teaches its reader to ignore warnings. Each with why it is routine.
const ROUTINE = [
  // The gateway asks for no history, so Baileys 7's initial sync always times out and it goes online: expected.
  /^Timeout in AwaitingInitialSync/,
  // A lookup for a number that has no WhatsApp devices to report: an answer, not a failure.
  /^USync fetch yielded no results/,
];
// Lines Baileys writes at error for one try at decrypting an incoming message, before it asks the sender to send it
// again (up to five times). On 12/7/26 a message that arrived on its retry two seconds later had already raised six
// of these and an alert (SMADPickleBot #3040). Shipped at WARNING when the cause is one a retry can cure; the alarm
// is undecrypted.js's own line for a message no retry brought.
const RETRIED = [/^failed to decrypt message$/, /^transactWith failed, rolling back$/];
const CURABLE = /SessionNotFound|No session|NO_SESSION|Bad MAC|BAD_MAC|PreKey|No matching sessions|Invalid PreKey/i;
// The line Baileys writes at error when WhatsApp closes the stream (a 503, "service unavailable"). The gateway
// reconnects 3 s later, so one is a WARNING; the alarm is link.js's own line, for a link down a minute or dropping
// again and again (SMADPickleBot #3068: 12/8/26 2:58 PM PT's 503 paged Gene for a link down 5 seconds). The same
// for a keep-alive ping that failed: Baileys closes the link (428) and the gateway reconnects (SMADPickleBot #3088:
// 12/9/26 2:02 AM PT, open again 5 seconds later).
const RECONNECTED = /^(stream errored out|error in sending keep alive)$/;
const MAX_CHARS = 4000;
const BATCH_MS = 5000;
const MAX_BATCH = 200;
const TOKEN_URL = 'http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token';
const WRITE_URL = 'https://logging.googleapis.com/v2/entries:write';

/** `value` with every run of six or more digits cut, through strings, arrays and objects. */
function scrub(value) {
  if (typeof value === 'string') return value.replace(/\d{6,}/g, '<n>');
  if (Array.isArray(value)) return value.map(scrub);
  if (value && typeof value === 'object') {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = scrub(v);
    return out;
  }
  return value;
}

/** One line of the journal as a Cloud Logging entry's parts, `{severity, payload}`, or null for a line that is not
 *  the gateway's structured log (not JSON, not an object, no pino level): that line is never sent. */
function entry(line) {
  const text = String(line || '').trim();
  if (!text.startsWith('{')) return null;
  let rec;
  try { rec = JSON.parse(text); } catch (_) { return null; }
  if (!rec || typeof rec !== 'object' || Array.isArray(rec) || !(rec.level in SEVERITY)) return null;
  const payload = {};
  for (const [k, v] of Object.entries(rec)) if (!DROP.has(k)) payload[k] = scrub(v);
  payload.message = String(payload.msg == null ? '' : payload.msg);
  delete payload.msg;
  let body = JSON.stringify(payload);
  if (body.length > MAX_CHARS) body = JSON.stringify({ message: payload.message, cut: body.slice(0, MAX_CHARS) });
  const routine = rec.level === 40 && ROUTINE.some((rx) => rx.test(payload.message));
  const retried = rec.level === 50 && ((RETRIED.some((rx) => rx.test(payload.message))
    && CURABLE.test(JSON.stringify(rec.err == null ? '' : rec.err))) || RECONNECTED.test(payload.message));
  return { severity: routine ? 'INFO' : retried ? 'WARNING' : SEVERITY[rec.level], payload: JSON.parse(body) };
}

/** The entries:write body for a batch of `entry()` results. */
function body(batch, conf) {
  return {
    logName: `projects/${conf.project}/logs/${conf.name}`,
    resource: { type: 'cloud_run_revision',
                labels: { project_id: conf.project, service_name: conf.service, location: conf.region,
                          revision_name: conf.service, configuration_name: conf.service } },
    entries: batch.map((e) => ({ severity: e.severity, jsonPayload: e.payload })),
  };
}

async function send(batch, conf, fetcher = fetch) {
  const tok = await fetcher(TOKEN_URL, { headers: { 'Metadata-Flavor': 'Google' }, signal: AbortSignal.timeout(5000) });
  if (!tok.ok) throw new Error(`no token (${tok.status})`);
  const { access_token: token } = await tok.json();
  const r = await fetcher(WRITE_URL, {
    method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    body: JSON.stringify(body(batch, conf)), signal: AbortSignal.timeout(10000),
  });
  if (!r.ok) throw new Error(`entries:write answered ${r.status}`);
}

function main() {
  const conf = { project: process.env.WA_LOG_PROJECT || '', name: process.env.WA_LOG_NAME || 'wa-gateway',
                 service: process.env.WA_LOG_SERVICE || 'wa-gateway', region: process.env.WA_LOG_REGION || 'us-west1' };
  if (!conf.project) console.error('ship-logs: WA_LOG_PROJECT is not set; reading on, sending nothing');
  let pending = [];
  let dropped = 0;
  const flush = async () => {
    if (!pending.length || !conf.project) { pending = []; return; }
    const batch = pending;
    pending = [];
    try { await send(batch, conf); } catch (e) { console.error(`ship-logs: ${batch.length} line(s) not sent: ${e.message}`); }
    if (dropped) { console.error(`ship-logs: ${dropped} line(s) dropped, the batch was full`); dropped = 0; }
  };
  const timer = setInterval(flush, BATCH_MS);
  require('readline').createInterface({ input: process.stdin }).on('line', (line) => {
    const e = entry(line);
    if (!e) return;
    if (pending.length >= MAX_BATCH) { dropped += 1; return; }
    pending.push(e);
  }).on('close', async () => { clearInterval(timer); await flush(); });
}

if (require.main === module) main();

module.exports = { entry, scrub, body, send, SEVERITY, MAX_CHARS };
