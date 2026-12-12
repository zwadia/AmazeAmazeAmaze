import asyncio
import logging
import time

import aiohttp
import psycopg

from .archive import Archive

LOG = logging.getLogger(__name__)
BACKOFF = (0.5, 1, 2, 5)
PAGE_SIZE = 1000


class ProtocolError(Exception):
    pass


class HttpStatus(Exception):
    def __init__(self, status):
        self.status = status


def integer(frame, field, minimum=0):
    value = frame.get(field)
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise ProtocolError
    return value


def object_frame(value):
    if not isinstance(value, dict):
        raise ProtocolError
    return value


def packet_seq(packet):
    object_frame(packet)
    integer(packet, 'tick')
    if not isinstance(packet.get('kind'), str) or not isinstance(packet.get('data'), dict):
        raise ProtocolError
    return integer(packet, 'seq', 1)


class Stream:
    def __init__(self, client, base, token, archive):
        self.client = client
        self.base = base
        self.auth = {'Authorization': f'Bearer {token}', 'X-Spacerace-Source': 'custom'}
        self.archive = archive

    async def request(self, method, path, **kwargs):
        async with self.client.request(method, self.base.with_path(path), headers=self.auth,
                                       allow_redirects=False, **kwargs) as response:
            if response.status != 200:
                raise HttpStatus(response.status)
            return object_frame(await response.json())

    async def observe(self, frame):
        epoch = integer(frame, 'stream_epoch')
        latest = integer(frame, 'latest_seq')
        minimum = integer(frame, 'min_available_seq')
        if frame.get('buffer_evicted_before_seq') is not None:
            minimum = max(minimum, integer(frame, 'buffer_evicted_before_seq'))
        if minimum > latest + 1:
            raise ProtocolError
        return await self.archive.observe(epoch, latest, minimum)

    async def backfill(self):
        while True:
            before = self.archive.last_seq
            page = await self.request('GET', '/v1/company/stream',
                                      params={'after_seq': before, 'limit': PAGE_SIZE})
            if await self.observe(page):
                # This page was requested with another generation's cursor.
                return
            packets = page.get('packets')
            more = page.get('has_more')
            if not isinstance(packets, list) or type(more) is not bool:
                raise ProtocolError
            last = before
            for packet in packets:
                seq = packet_seq(packet)
                if seq <= last or seq > page['latest_seq']:
                    raise ProtocolError
                last = seq
            await self.archive.save(packets)
            if not more:
                return
            if self.archive.last_seq == before:
                raise ProtocolError

    async def connect_once(self):
        after = self.archive.last_seq
        ticket = (await self.request('POST', '/v1/company/ws-ticket')).get('ticket')
        if not isinstance(ticket, str) or not ticket:
            raise ProtocolError
        url = self.base.with_path('/ws/company/stream').with_query(ticket=ticket, after_seq=after)
        needs_backfill = False
        async with self.client.ws_connect(url, heartbeat=15, timeout=aiohttp.ClientWSTimeout(
                ws_receive=45, ws_close=2)) as ws:
            first = await ws.receive()
            if first.type != aiohttp.WSMsgType.TEXT:
                raise ProtocolError
            hello = object_frame(first.json())
            if hello.get('kind') != 'hello':
                raise ProtocolError
            if await self.observe(hello):
                return
            async for message in ws:
                if message.type != aiohttp.WSMsgType.TEXT:
                    raise ProtocolError
                frame = object_frame(message.json())
                if frame.get('kind') == 'stream_lagged':
                    needs_backfill = True
                    break
                seq = packet_seq(frame)
                if seq <= self.archive.last_seq:
                    continue
                if seq > self.archive.last_seq + 1:
                    needs_backfill = True
                    break
                await self.archive.save((frame,))
        if needs_backfill:
            LOG.warning('WebSocket fell behind; requesting retained stream pages')
            await self.backfill()


def failure_label(error):
    # Never log an exception message, request URL, response body, DSN, or headers.
    if isinstance(error, HttpStatus):
        return f'HTTP {error.status}'
    if isinstance(error, aiohttp.WSServerHandshakeError):
        return f'WebSocket HTTP {error.status}'
    return type(error).__name__


async def run(base, token, dsn):
    stream_failures = db_failures = 0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    dsn, autocommit=True, connect_timeout=5
                ) as db:
                    await db.execute('SET statement_timeout = 5000')
                    archive = Archive(db)
                    if await archive.acquire():
                        db_failures = 0
                        LOG.info('Telemetry writer active')
                        stream = Stream(client, base, token, archive)
                        while True:
                            started = time.monotonic()
                            retry_after = 0
                            try:
                                await stream.connect_once()
                            except (aiohttp.ClientError, TimeoutError, ProtocolError,
                                    HttpStatus, ValueError) as error:
                                LOG.warning('Stream reconnect: %s', failure_label(error))
                                if isinstance(error, (HttpStatus, aiohttp.WSServerHandshakeError)) and error.status == 429:
                                    retry_after = 1
                            if time.monotonic() - started >= 15:
                                stream_failures = 0
                            delay = BACKOFF[stream_failures]
                            stream_failures = min(stream_failures + 1, len(BACKOFF) - 1)
                            await asyncio.sleep(max(delay, retry_after))
                    else:
                        if db_failures == 0:
                            LOG.info('Waiting for the existing telemetry writer')
            except (psycopg.Error, OSError) as error:
                LOG.warning('Database retry: %s', failure_label(error))
            await asyncio.sleep(BACKOFF[db_failures])
            db_failures = min(db_failures + 1, len(BACKOFF) - 1)
