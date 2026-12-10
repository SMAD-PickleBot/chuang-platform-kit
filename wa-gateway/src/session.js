// The linked device's keys in one SQLite file, <dir>/session.db (chuang-platform-kit-tickets #206). They were one JSON
// file a key (Baileys' useMultiFileAuthState, 1,453 of them on 12/10/26), which Baileys itself calls a development
// store: a restart between two files of one change leaves them disagreeing, one way a "No session record" comes about.
// Here each change is one transaction.
//
// The store and the copying are Baileys' own (useSqliteAuthState, migrateAuthState). It wants a better-sqlite3 handle, a
// compiled package an install with --ignore-scripts cannot fetch, so `database()` gives it Node's own SQLite with the
// four calls it makes.
//
// The first start with a key folder and no session.db moves the folder in: into session.db.new, every record compared,
// then renamed, so a start killed halfway begins again from the folder. A move that cannot be whole is an error in the
// log and the gateway runs on the folder, as before: WhatsApp is never down for it. The folder is left as it was until WhatsApp
// takes the new store (`settled()`, at the first open link), and is then renamed `session.before-sqlite`: from that
// moment its keys are out of date, and a person deletes it. To link again from nothing: stop the gateway and move
// session.db, session.db-wal and session.db-shm aside.
'use strict';
const fs = require('fs');
const path = require('path');
const { DatabaseSync } = require('node:sqlite');
const { useMultiFileAuthState, useSqliteAuthState, migrateAuthState, BufferJSON } = require('baileys');

const TYPES = ['pre-key', 'session', 'sender-key', 'sender-key-memory', 'app-state-sync-key', 'app-state-sync-version',
  'lid-mapping', 'device-list', 'tctoken', 'identity-key'];   // migrateAuthState's, which it does not export

/** Node's SQLite with better-sqlite3's `pragma`, `exec`, `prepare`, `transaction(fn).immediate` and `close`. */
function database(file) {
  const db = new DatabaseSync(file);
  return {
    pragma: (text) => db.exec(`PRAGMA ${text}`),
    exec: (sql) => db.exec(sql),
    prepare: (sql) => db.prepare(sql),
    transaction: (fn) => ({
      immediate: (...args) => {
        db.exec('BEGIN IMMEDIATE');
        try {
          const out = fn(...args);
          db.exec('COMMIT');
          return out;
        } catch (e) {
          db.exec('ROLLBACK');
          throw e;
        }
      },
    }),
    close: () => db.close(),
  };
}

async function open(file) {
  const db = database(file);
  fs.chmodSync(file, 0o600);   // whoever reads it can read and send as the account
  return useSqliteAuthState({ database: db, dbPath: file }).then((s) => ({ ...s, close: () => db.close() }));
}

/** How many records the two stores hold, and how many of them differ: counts alone, since an id can be a number. */
async function compare(from, to) {
  const text = (v) => JSON.stringify(v, BufferJSON.replacer);
  let records = 1;
  let differ = text(from.creds) === text(to.creds) ? 0 : 1;
  for (const type of TYPES) {
    const there = new Map();
    for await (const [id, value] of to.keys.list(type)) there.set(id, text(value));
    for await (const [id, value] of from.keys.list(type)) {
      records += 1;
      if (there.get(id) !== text(value)) differ += 1;
      there.delete(id);
    }
    differ += there.size;
  }
  return { records, differ };
}

/** The key folder copied into `file`, every record compared; throws, making no `file`, when one differs or a file of the
 *  folder is of no type this knows. */
async function moveIn(folder, file) {
  const part = `${file}.new`;
  for (const tail of ['', '-wal', '-shm']) fs.rmSync(part + tail, { force: true });
  const from = await useMultiFileAuthState(folder);
  const to = await open(part);
  let got;
  try {
    // migrateAuthState copies the account's record over a new device's, whose own fields would stay where the old one
    // has none (the real session's differed by this, 12/10/26): emptied first, so what is kept is what was there.
    for (const field of Object.keys(to.state.creds)) delete to.state.creds[field];
    await migrateAuthState({ from: from.state, to: to.state, verify: false });
    await to.saveCreds();
    const again = await open(part);   // what is on the disk, never this process's own copy of it
    try {
      got = await compare(from.state, again.state);
    } finally { again.close(); }
  } finally { to.close(); }
  const files = fs.readdirSync(folder).filter((f) => f.endsWith('.json')).length;
  if (got.differ || got.records !== files) {
    throw new Error(`the session folder was not moved to SQLite: ${files} files, ${got.records} records, ${got.differ} differ`);
  }
  fs.renameSync(part, file);
  return got.records;
}

/**
 * The gateway's session: {state, saveCreds, settled, close}, as Baileys takes the first two. Opened once a process and
 * kept through every reconnect. `settled()` at the first open link retires a folder that was moved in.
 */
async function session(dir, log) {
  const folder = path.join(dir, 'session');
  const file = path.join(dir, 'session.db');
  if (!fs.existsSync(file) && fs.existsSync(path.join(folder, 'creds.json'))) {
    try {
      const records = await moveIn(folder, file);
      log.info({ records }, 'the session folder is moved into session.db, every record compared');
    } catch (e) {
      log.error({ err: e.message }, 'the session folder could not be moved into session.db: running on the folder');
      return { ...(await useMultiFileAuthState(folder)), settled() {}, close() {} };
    }
  }
  const store = await open(file);
  return {
    ...store,
    settled() {
      if (!fs.existsSync(folder)) return;
      const aside = path.join(dir, 'session.before-sqlite');
      fs.rmSync(aside, { recursive: true, force: true });
      fs.renameSync(folder, aside);
      log.info('the link is open on session.db: the old key folder is session.before-sqlite, out of date, to delete');
    },
  };
}

module.exports = { session, moveIn, compare, database, TYPES };
