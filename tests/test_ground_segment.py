import asyncio
import os
import sys
import unittest
import uuid
from collections import deque

import aiohttp
from aiohttp import web
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from yarl import URL

from ground_segment.archive import Archive, Cursor
from ground_segment.worker import Stream

DSN = os.environ.get('TEST_DATABASE_URL')


def packet(seq):
    return {'seq': seq, 'tick': seq // 2, 'kind': 'telemetry_pulse',
            'data': {'assemblies': [{'health': 0.9}]}}


def bounds(epoch, latest, minimum=1):
    return {'stream_epoch': epoch, 'latest_seq': latest, 'min_available_seq': minimum,
            'buffer_evicted_before_seq': minimum if minimum > 1 else None,
            'retention_window_ticks': 16}


@unittest.skipUnless(DSN, 'set TEST_DATABASE_URL for PostgreSQL integration tests')
class GroundSegmentTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = sql.Identifier(f'test_ground_{uuid.uuid4().hex}')
        self.admin = await psycopg.AsyncConnection.connect(DSN, autocommit=True)
        self.addAsyncCleanup(self.admin.close)
        await self.admin.execute(sql.SQL('CREATE SCHEMA {}').format(self.schema))
        self.addAsyncCleanup(self.drop_schema)
        self.archive = await self.open_archive()
        self.frames = deque()
        self.pages = deque()
        self.ws_requests = []
        self.connected_twice = asyncio.Event()
        self.http_requests = []
        self.tickets = set()
        self.ticket_count = 0
        self.unexpected = []
        app = web.Application()
        app.router.add_post('/v1/company/ws-ticket', self.ticket)
        app.router.add_get('/ws/company/stream', self.websocket)
        app.router.add_get('/v1/company/stream', self.page)
        app.router.add_route('*', '/{path:.*}', self.other)
        server = web.AppRunner(app)
        await server.setup()
        self.addAsyncCleanup(server.cleanup)
        await web.TCPSite(server, '127.0.0.1', 0).start()
        _, port = server.addresses[0]
        self.client = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2))
        self.addAsyncCleanup(self.client.close)
        self.base = URL(f'http://127.0.0.1:{port}')

    async def asyncTearDown(self):
        self.assertEqual(self.unexpected, [])

    async def drop_schema(self):
        await self.admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(self.schema))

    async def open_archive(self):
        db = await psycopg.AsyncConnection.connect(DSN, autocommit=True)
        self.addAsyncCleanup(db.close)
        await db.execute(sql.SQL('SET search_path TO {}').format(self.schema))
        archive = Archive(db)
        self.assertTrue(await archive.acquire())
        return archive

    async def rows(self, table, columns, order):
        await self.admin.execute(sql.SQL('SET search_path TO {}').format(self.schema))
        result = await self.admin.execute(f'SELECT {columns} FROM {table} ORDER BY {order}')
        return await result.fetchall()

    async def ticket(self, request):
        if request.headers.get('Authorization') != 'Bearer test-token':
            raise web.HTTPUnauthorized()
        self.ticket_count += 1
        ticket = f'wst-local-{self.ticket_count}'
        self.tickets.add(ticket)
        return web.json_response({'ticket': ticket})

    async def websocket(self, request):
        ticket = request.query.get('ticket')
        if ticket not in self.tickets or 'Authorization' in request.headers:
            raise web.HTTPUnauthorized()
        self.tickets.remove(ticket)
        self.ws_requests.append(int(request.query['after_seq']))
        if len(self.ws_requests) == 2:
            self.connected_twice.set()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        for frame in self.frames.popleft():
            await ws.send_json(frame)
        await ws.close()
        return ws

    async def page(self, request):
        if request.headers.get('Authorization') != 'Bearer test-token':
            raise web.HTTPUnauthorized()
        self.http_requests.append((int(request.query['after_seq']), int(request.query['limit'])))
        return web.json_response(self.pages.popleft())

    async def other(self, request):
        self.unexpected.append((request.method, request.path))
        raise web.HTTPNotFound()

    def connection(self, epoch, latest, *frames, minimum=1):
        self.frames.append([{'kind': 'hello', **bounds(epoch, latest, minimum)}, *frames])

    async def connect(self):
        await Stream(self.client, self.base, 'test-token', self.archive).connect_once()

    async def test_replay_resumes_after_restart_and_pages_lag(self):
        self.connection(8, 2, packet(1), packet(2))
        await self.connect()
        await self.archive.db.close()
        self.archive = await self.open_archive()
        self.connection(8, 5, packet(2), packet(3), {'kind': 'stream_lagged'})
        self.pages.extend([
            {**bounds(8, 6), 'packets': [packet(4), packet(5)], 'has_more': True},
            {**bounds(8, 6), 'packets': [packet(6)], 'has_more': False},
        ])
        await self.connect()
        self.connection(8, 7, packet(7))
        await self.connect()
        self.assertEqual(self.ws_requests, [0, 2, 6])
        self.assertEqual(self.http_requests, [(3, 1000), (5, 1000)])
        self.assertEqual(self.ticket_count, 3)
        self.assertEqual(await self.rows('ground_stream_packets', 'seq, packet', 'seq'),
                         [(seq, packet(seq)) for seq in range(1, 8)])
        self.assertEqual(self.archive.cursor, Cursor(1, 8, 7))

    async def test_eviction_during_lag_and_reused_epoch_on_reset(self):
        self.connection(8, 2, packet(2), minimum=2)
        await self.connect()
        self.connection(8, 2, {'kind': 'stream_lagged'})
        self.pages.append({**bounds(8, 5, minimum=5), 'packets': [packet(5)], 'has_more': False})
        await self.connect()
        self.connection(8, 1)
        await self.connect()
        self.connection(8, 1, packet(1))
        await self.connect()
        self.connection(9, 1)
        await self.connect()
        self.connection(9, 1, packet(1))
        await self.connect()
        self.assertEqual(self.ws_requests, [0, 2, 5, 0, 1, 0])
        self.assertEqual(await self.rows('ground_stream_gaps', 'generation, first_seq, last_seq',
                                         'generation, first_seq'), [(1, 1, 1), (1, 3, 4)])
        self.assertEqual(await self.rows('ground_stream_epochs', 'generation, stream_epoch', 'generation'),
                         [(1, 8), (2, 8), (3, 9)])
        self.assertEqual(await self.rows('ground_stream_packets', 'generation, seq', 'generation, seq'),
                         [(1, 2), (1, 5), (2, 1), (3, 1)])

    async def test_entrypoint_reconnects_and_releases_writer_lock_on_sigterm(self):
        await self.archive.db.close()
        self.connection(8, 1, packet(1))
        self.connection(8, 1)
        dsn = make_conninfo(DSN, options=f'-c search_path={self.schema.as_string()}')
        process = await asyncio.create_subprocess_exec(
            sys.executable, '-m', 'ground_segment', stderr=asyncio.subprocess.PIPE,
            env={**os.environ, 'SPACERACE_API_URL': str(self.base),
                 'SPACERACE_API_TOKEN': 'test-token', 'DATABASE_URL': dsn},
        )
        try:
            await asyncio.wait_for(self.connected_twice.wait(), 5)
            process.terminate()
            _, stderr = await asyncio.wait_for(process.communicate(), 3)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        self.assertEqual(process.returncode, 0, stderr.decode())
        self.assertNotIn(b'test-token', stderr)
        self.assertNotIn(b'wst-local-', stderr)
        self.assertEqual(self.ws_requests, [0, 1])
        replacement = await self.open_archive()
        self.assertEqual(replacement.cursor, Cursor(1, 8, 1))

    async def test_cursor_write_failure_rolls_back_packet_and_lock_excludes_other_sessions(self):
        await self.archive.observe(8, 0, 1)
        await self.archive.db.execute(
            'ALTER TABLE ground_stream_cursor ADD CONSTRAINT force_cursor_failure CHECK (last_seq < 1)'
        )
        with self.assertRaises(psycopg.errors.CheckViolation):
            await self.archive.save([packet(1)])
        self.assertEqual(await self.rows('ground_stream_packets', 'seq', 'seq'), [])
        self.assertEqual(await self.rows('ground_stream_cursor', 'stream_epoch, last_seq', 'last_seq'), [(8, 0)])
        second = Archive(self.admin)
        self.assertFalse(await second.acquire())
        await self.archive.db.close()
        self.assertTrue(await second.acquire())
        await self.admin.execute('ALTER TABLE ground_stream_cursor DROP CONSTRAINT force_cursor_failure')
        await second.save([packet(1)])
        self.assertEqual(await self.rows('ground_stream_packets', 'seq, packet', 'seq'), [(1, packet(1))])
        self.assertEqual(await self.rows('ground_stream_cursor', 'stream_epoch, last_seq', 'last_seq'), [(8, 1)])
