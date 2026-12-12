"""Read-only adapter for the team Space Race recorder.

Consumes recorded packets without making simulator API calls.
"""
import sqlite3
import json
from pathlib import Path


class StateReader:
    def __init__(self, path="spacerace.db"):
        self.path = Path(path).resolve()

    def connect(self):
        return sqlite3.connect(
            self.path.as_uri() + "?mode=ro",
            uri=True,
            timeout=5
        )

    def latest_epoch(self, db):
        row = db.execute(
            "SELECT epoch FROM packets "
            "ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None

    def inventory(self):
        with self.connect() as db:
            epoch = self.latest_epoch(db)
            rows = db.execute(
                "SELECT kind, COUNT(*), MAX(tick) "
                "FROM packets WHERE epoch=? "
                "GROUP BY kind",
                (epoch,)
            ).fetchall()
            return [
                {"kind": k, "count": n, "latest_tick": t}
                for k, n, t in rows
            ]

    def latest(self, kind):
        with self.connect() as db:
            epoch = self.latest_epoch(db)
            row = db.execute(
                "SELECT seq,tick,data FROM packets "
                "WHERE epoch=? AND kind=? "
                "ORDER BY seq DESC LIMIT 1",
                (epoch, kind)
            ).fetchone()
            if row is None:
                return None
            return {
                "seq": row[0],
                "tick": row[1],
                "data": json.loads(row[2])
            }

    def recent(self, after_seq=0, limit=1000):
        with self.connect() as db:
            epoch = self.latest_epoch(db)
            rows = db.execute(
                "SELECT seq,tick,kind,data FROM packets "
                "WHERE epoch=? AND seq>? "
                "ORDER BY seq LIMIT ?",
                (epoch, after_seq, limit)
            ).fetchall()
            return [
                {
                    "epoch": epoch,
                    "seq": s,
                    "tick": t,
                    "kind": k,
                    "data": json.loads(d)
                }
                for s, t, k, d in rows
            ]


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "spacerace.db"
    reader = StateReader(path)
    print(json.dumps(reader.inventory(), indent=2))
