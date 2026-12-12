"""Records the public Space Race market feeds into PostgreSQL (schema `market`).

Reads only unauthenticated endpoints, so it holds no team token and cannot incur match fees. The server has
few connection slots, so each write opens a connection and closes it again.

Calendar used by the views: one tick is 8.64 simulated hours, so day = floor(tick * 0.36), a week is 7 days
and a year is 52 weeks.
"""
import json
import logging
import os
import time
from urllib.request import Request, urlopen

import psycopg
from psycopg.types.json import Jsonb

API = os.environ['SPACERACE_API_URL'].rstrip('/')
DSN = os.environ['DATABASE_URL']
POLL_SECONDS = 1.5
STANDINGS_EVERY_TICKS = 3

SCHEMA = '''
CREATE TABLE IF NOT EXISTS market.sector_ticks (
    tick int NOT NULL,
    sector_id text NOT NULL,
    unit_label text NOT NULL,
    clearing_price_usd float8 NOT NULL,
    base_price_usd float8 NOT NULL,
    demand_capacity float8 NOT NULL,
    world_supply float8 NOT NULL,
    saturation_ratio float8 NOT NULL,
    PRIMARY KEY (tick, sector_id)
);
CREATE TABLE IF NOT EXISTS market.standings (
    tick int NOT NULL,
    company_id text NOT NULL,
    name text NOT NULL,
    rank int NOT NULL,
    net_economic_value float8 NOT NULL,
    off_earth_assets_value float8 NOT NULL,
    contracts_completed int NOT NULL,
    rfp_wins int NOT NULL,
    rud_count int NOT NULL,
    PRIMARY KEY (tick, company_id)
);
CREATE TABLE IF NOT EXISTS market.open_orders (
    id text PRIMARY KEY,
    tick int NOT NULL,
    company_id text NOT NULL,
    node_id text NOT NULL,
    commodity text NOT NULL,
    side text NOT NULL,
    limit_price float8 NOT NULL,
    remaining_qty float8 NOT NULL,
    expires_tick int
);
CREATE TABLE IF NOT EXISTS market.trades (
    id text PRIMARY KEY,
    tick int NOT NULL,
    trade jsonb NOT NULL
);
CREATE OR REPLACE VIEW market.now AS
SELECT max(tick) AS tick, floor(max(tick) * 0.36)::int AS day, floor(max(tick) * 0.36 / 7)::int AS week
  FROM market.sector_ticks;
CREATE OR REPLACE VIEW market.sector_daily AS
SELECT floor(tick * 0.36)::int AS day, sector_id, min(unit_label) AS unit_label,
       avg(world_supply) AS supply, avg(saturation_ratio) * 100 AS served_pct,
       avg(clearing_price_usd) AS price, avg(clearing_price_usd / base_price_usd) * 100 AS parity_pct,
       avg(world_supply * clearing_price_usd) AS value
  FROM market.sector_ticks GROUP BY 1, sector_id;
CREATE OR REPLACE VIEW market.sector_weekly AS
SELECT week, week / 52 + 1 AS year, week % 52 + 1 AS week_of_year, sector_id, min(unit_label) AS unit_label,
       avg(world_supply) AS supply, avg(saturation_ratio) * 100 AS served_pct,
       avg(clearing_price_usd) AS price, avg(world_supply * clearing_price_usd) AS value
  FROM (SELECT *, floor(tick * 0.36 / 7)::int AS week FROM market.sector_ticks) t GROUP BY week, sector_id;
'''


def get(path):
    request = Request(API + path, headers={'User-Agent': 'sol-aaa-market-recorder'})
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def record(tick, macro):
    sectors = [(tick, s['sector_id'], s['unit_label'], s['clearing_price_usd'], s['base_price_usd'],
                s['demand_capacity'], s['tick_world_supply'], s['saturation_ratio'])
               for s in macro['sectors'].values()]
    standings = book = None
    if tick % STANDINGS_EVERY_TICKS == 0:
        board = get('/v1/leaderboard')
        standings = [(board['tick'], s['company_id'], s['name'], row['rank'], s['net_economic_value'],
                      s['physical_off_earth_assets_value'], s['contracts_completed'], s['rfp_wins'], s['rud_count'])
                     for row in board['leaderboard'] for s in [row['score']]]
    elif tick % STANDINGS_EVERY_TICKS == 1:
        book = get('/v1/market/orderbook')
    with psycopg.connect(DSN) as db, db.cursor() as cur:
        cur.executemany('INSERT INTO market.sector_ticks VALUES (%s, %s, %s, %s, %s, %s, %s, %s) '
                        'ON CONFLICT DO NOTHING', sectors)
        if standings:
            cur.executemany('INSERT INTO market.standings VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) '
                            'ON CONFLICT DO NOTHING', standings)
        if book:
            cur.execute('DELETE FROM market.open_orders')
            cur.executemany('INSERT INTO market.open_orders VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)',
                            [(o['id'], book['tick'], o['company_id'], o['node_id'], o['commodity'], o['side'],
                              o['limit_price'], o['remaining_qty'], o.get('expires_tick')) for o in book['orders']])
            cur.executemany('INSERT INTO market.trades VALUES (%s, %s, %s) ON CONFLICT DO NOTHING',
                            [(t['id'], t['tick'], Jsonb(t)) for t in book['recent_trades']])


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    with psycopg.connect(DSN) as db:
        db.execute(SCHEMA)
    logging.info('Market recorder started')
    last = -1
    while True:
        try:
            macro = get('/v1/market/macro')
            if macro['tick'] != last:
                record(macro['tick'], macro)
                last = macro['tick']
                if last % 100 == 0:
                    logging.info('Recorded tick %s', last)
        except Exception as error:  # keep recording through API and database blips
            logging.warning('Tick not recorded: %s: %s', type(error).__name__, str(error)[:200])
        time.sleep(POLL_SECONDS)


if __name__ == '__main__':
    main()
