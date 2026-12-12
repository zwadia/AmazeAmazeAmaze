import asyncio
import logging
import os
import signal

from yarl import URL

from .worker import run


def settings():
    names = ('SPACERACE_API_URL', 'SPACERACE_API_TOKEN', 'DATABASE_URL')
    values = tuple(os.environ.get(name) for name in names)
    if not all(values):
        raise SystemExit('Set SPACERACE_API_URL, SPACERACE_API_TOKEN, and DATABASE_URL')
    try:
        base = URL(values[0])
        valid = (base.scheme in ('http', 'https') and base.host and not base.user
                 and not base.password and not base.query_string and not base.fragment
                 and base.path == '/')
    except ValueError:
        valid = False
    if not valid:
        raise SystemExit('SPACERACE_API_URL must be an HTTP(S) origin without credentials')
    return base, values[1], values[2]


async def main(config):
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(run(*config))
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        logging.info('Telemetry worker stopped')
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(sig)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    config = settings()
    try:
        asyncio.run(main(config))
    except Exception as error:
        logging.error('Telemetry worker exited: %s', type(error).__name__)
        raise SystemExit(1) from None
