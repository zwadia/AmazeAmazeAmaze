"""SQLite storage (WAL) shared by the recorder, world reader, sender and strategist."""
import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS packets (
    epoch TEXT, seq INTEGER, tick INTEGER, kind TEXT, data TEXT,
    PRIMARY KEY (epoch, seq));
CREATE INDEX IF NOT EXISTS packets_kind_tick ON packets (kind, tick);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tick INTEGER, kind TEXT, data TEXT, created_at REAL);
CREATE INDEX IF NOT EXISTS snapshots_kind ON snapshots (kind, id);
CREATE TABLE IF NOT EXISTS wakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tick INTEGER, reason TEXT, started_at REAL, ended_at REAL,
    rounds INTEGER, stop_reason TEXT, input_tokens INTEGER, cache_write_tokens INTEGER,
    cache_read_tokens INTEGER, output_tokens INTEGER, cost_usd REAL, error TEXT);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, wake_id INTEGER, tick INTEGER, what TEXT, why TEXT,
    expected TEXT, auto INTEGER DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT, wake_id INTEGER, tick INTEGER, idempotency_key TEXT,
    mode TEXT, status TEXT, reason TEXT, refusals TEXT, actions TEXT, response TEXT,
    earth_launches INTEGER DEFAULT 0, p2p_payment REAL DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS stand_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, wake_id INTEGER, tick INTEGER, mode TEXT, status TEXT,
    request TEXT, response TEXT, created_at REAL);
"""


class Store:
    """Thread-safe wrapper: one connection, one lock. Good enough for a few writers."""

    def __init__(self, path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def execute(self, sql, params=()):
        with self.lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def query(self, sql, params=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def scalar(self, sql, params=(), default=None):
        rows = self.query(sql, params)
        if not rows:
            return default
        value = next(iter(rows[0].values()))
        return default if value is None else value

    # --- key/value state ------------------------------------------------
    def set_kv(self, key, value):
        self.execute("INSERT INTO kv (key, value, updated_at) VALUES (?,?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                     (key, json.dumps(value, sort_keys=True), time.time()))

    def get_kv(self, key, default=None):
        rows = self.query("SELECT value FROM kv WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    # --- packets ----------------------------------------------------------
    def save_packet(self, epoch, packet):
        cur = self.execute("INSERT OR IGNORE INTO packets VALUES (?,?,?,?,?)",
                           (str(epoch), packet["seq"], packet.get("tick"), packet.get("kind"),
                            json.dumps(packet.get("data"), sort_keys=True)))
        return cur.rowcount == 1

    def last_seq(self, epoch):
        return self.scalar("SELECT MAX(seq) FROM packets WHERE epoch=?", (str(epoch),), default=0)

    def add_snapshot(self, tick, kind, data):
        self.execute("INSERT INTO snapshots (tick, kind, data, created_at) VALUES (?,?,?,?)",
                     (tick, kind, json.dumps(data, sort_keys=True), time.time()))

    def latest_snapshot(self, kind, offset=0):
        rows = self.query("SELECT tick, data, created_at FROM snapshots WHERE kind=? ORDER BY id DESC LIMIT 1 OFFSET ?",
                          (kind, offset))
        if not rows:
            return None
        return {"tick": rows[0]["tick"], "data": json.loads(rows[0]["data"]), "created_at": rows[0]["created_at"]}


def read_only_query(path, sql, max_rows=50):
    """Run one SELECT against the database opened read-only."""
    text = sql.strip().rstrip(";")
    head = text.lower().lstrip("(")
    if not (head.startswith("select") or head.startswith("with")) or ";" in text:
        raise ValueError("only a single SELECT (or WITH ... SELECT) statement is allowed")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(text).fetchmany(max_rows)
        return [dict(r) for r in rows]
    finally:
        conn.close()
