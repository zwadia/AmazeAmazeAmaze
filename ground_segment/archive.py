from dataclasses import dataclass
import logging

from psycopg.types.json import Jsonb

LOG = logging.getLogger(__name__)
LOCK_KEY = 0x5350414345524143


@dataclass(frozen=True)
class Cursor:
    generation: int
    epoch: int
    seq: int


class Archive:
    """One simulator company per database; writes use the lock-owning session."""

    def __init__(self, db):
        self.db = db
        self.cursor = None

    async def acquire(self):
        result = await self.db.execute('SELECT pg_try_advisory_lock(%s)', (LOCK_KEY,))
        if not (await result.fetchone())[0]:
            return False
        async with self.db.transaction():
            await self.db.execute('''
                CREATE TABLE IF NOT EXISTS ground_stream_cursor (
                    singleton boolean PRIMARY KEY CHECK (singleton),
                    generation bigint NOT NULL,
                    stream_epoch bigint NOT NULL,
                    last_seq bigint NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ground_stream_epochs (
                    generation bigint PRIMARY KEY,
                    stream_epoch bigint NOT NULL,
                    started_at timestamptz NOT NULL DEFAULT now()
                );
                CREATE TABLE IF NOT EXISTS ground_stream_packets (
                    generation bigint NOT NULL REFERENCES ground_stream_epochs,
                    seq bigint NOT NULL,
                    packet jsonb NOT NULL,
                    PRIMARY KEY (generation, seq)
                );
                CREATE TABLE IF NOT EXISTS ground_stream_gaps (
                    generation bigint NOT NULL REFERENCES ground_stream_epochs,
                    first_seq bigint NOT NULL,
                    last_seq bigint NOT NULL,
                    detected_at timestamptz NOT NULL DEFAULT now(),
                    PRIMARY KEY (generation, first_seq)
                );
            ''')
            result = await self.db.execute(
                'SELECT generation, stream_epoch, last_seq FROM ground_stream_cursor'
            )
            row = await result.fetchone()
        if row is not None:
            self.cursor = Cursor(*row)
        return True

    @property
    def last_seq(self):
        return self.cursor.seq if self.cursor else 0

    async def observe(self, epoch, latest, minimum):
        """Apply stream bounds and report whether a non-initial reset occurred."""
        previous = self.cursor
        reset = previous is not None and (epoch != previous.epoch or latest < previous.seq)
        new_generation = previous is None or reset
        generation = (previous.generation + 1 if previous else 1) if new_generation else previous.generation
        start = 0 if new_generation else previous.seq
        end = max(start, minimum - 1)
        if not new_generation and end == start:
            return False
        async with self.db.transaction():
            if new_generation:
                await self.db.execute(
                    'INSERT INTO ground_stream_epochs (generation, stream_epoch) VALUES (%s, %s)',
                    (generation, epoch),
                )
            if end > start:
                await self.db.execute('''
                    INSERT INTO ground_stream_gaps (generation, first_seq, last_seq)
                    VALUES (%s, %s, %s)
                ''', (generation, start + 1, end))
            await self.db.execute('''
                INSERT INTO ground_stream_cursor (singleton, generation, stream_epoch, last_seq)
                VALUES (true, %s, %s, %s)
                ON CONFLICT (singleton) DO UPDATE SET
                    generation = EXCLUDED.generation,
                    stream_epoch = EXCLUDED.stream_epoch,
                    last_seq = EXCLUDED.last_seq
            ''', (generation, epoch, end))
        self.cursor = Cursor(generation, epoch, end)
        if reset:
            LOG.warning('Stream reset: generation %d -> %d, epoch %d -> %d',
                        previous.generation, generation, previous.epoch, epoch)
        if end > start:
            LOG.warning('Stream eviction: generation %d, missing seq %d–%d',
                        generation, start + 1, end)
        return reset

    async def save(self, packets):
        cursor = self.cursor
        rows = []
        seq = cursor.seq
        for packet in packets:
            if packet['seq'] > seq:
                seq = packet['seq']
                rows.append((cursor.generation, seq, Jsonb(packet)))
        if not rows:
            return
        async with self.db.transaction():
            async with self.db.cursor() as sql:
                await sql.executemany('''
                    INSERT INTO ground_stream_packets (generation, seq, packet)
                    VALUES (%s, %s, %s)
                ''', rows)
            await self.db.execute('UPDATE ground_stream_cursor SET last_seq = %s', (seq,))
        self.cursor = Cursor(cursor.generation, cursor.epoch, seq)
