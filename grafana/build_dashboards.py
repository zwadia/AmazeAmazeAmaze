"""Writes grafana/dashboards/*.json. Run from the repository root: python3 grafana/build_dashboards.py

monitor.json    Orbital Services Monitor: an in-world weekly market bulletin, modelled on Genscape's
                Generation Fuel Monitor, drawn from schema `market` (see market/recorder.py).
telemetry.json  Mission Control: our own company, from the telemetry worker's tables.
fleet.json      Our spacecraft as OpenTTD draws vehicles: the vehicle list, then a view and details window for each
                assembly, from the telemetry worker's tables.

These files seed Grafana (infra/deploy-grafana.sh). Grafana then holds the live copy, which may have been edited.
"""
import json
from pathlib import Path

OUT = Path(__file__).parent / 'dashboards'
DS = {'type': 'grafana-postgresql-datasource', 'uid': 'telemetry-pg'}
SCHEMA = 'https://vega.github.io/schema/vega-lite/v5.json'
COMPANY = 'co-36922'

BLUE, INK, GREY, RED, GREEN = '#1f4e9c', '#222222', '#8a8a8a', '#b3362b', '#2e7d4f'
SECTOR_LABEL = ("CASE sector_id WHEN 'beamed_energy' THEN 'Power' WHEN 'orbital_compute' THEN 'Compute' "
                "WHEN 'rare_metals' THEN 'Rare metals' ELSE 'Zero-g' END")
SECTOR_SCALE = {'domain': ['Power', 'Compute', 'Rare metals', 'Zero-g'], 'range': [BLUE, INK, RED, GREEN]}
PAPER = {'background': '#ffffff', 'font': 'Helvetica, Arial, sans-serif',
         'title': {'color': BLUE, 'fontSize': 14, 'anchor': 'start'},
         'axis': {'labelColor': INK, 'titleColor': INK, 'gridColor': '#e3e3e3', 'domainColor': GREY},
         'legend': {'labelColor': INK, 'titleColor': INK, 'orient': 'bottom', 'title': None},
         'view': {'stroke': None}}


def target(sql, ref='A'):
    return {'refId': ref, 'datasource': DS, 'editorMode': 'code', 'format': 'table', 'rawQuery': True, 'rawSql': sql}


def panel(kind, grid, sql=None, **extra):
    w, h = grid
    base = {'type': kind, 'title': '', 'transparent': True, 'datasource': DS, 'gridPos': {'w': w, 'h': h}}
    if sql:
        base['targets'] = [target(sql)]
    return {**base, **extra}


def vega(grid, sql, spec, container=True):
    spec = {'$schema': SCHEMA, 'data': {'name': 'A'}, 'config': PAPER, **spec}
    if container:
        spec = {'width': 'container', 'height': 'container', **spec}
    # The panel reads parsedSpec.text, which is the spec as a JSON string; text is what its editor shows.
    return panel('akdor1154-vega-panel', grid, sql, options={'vegaSpec': {
        'text': json.dumps(spec, indent=1), 'parsedSpec': {'text': json.dumps(spec), 'mode': 'vega-lite'}}})


def table(grid, title, sql, units=None):
    overrides = [{'matcher': {'id': 'byName', 'options': name}, 'properties': [{'id': 'unit', 'value': unit}]}
                 for name, unit in (units or {}).items()]
    return panel('table', grid, sql, title=title, fieldConfig={'defaults': {'decimals': 0}, 'overrides': overrides})


def dashboard(uid, title, panels, refresh):
    x = y = row_height = 0
    for number, item in enumerate(panels, 1):  # flow left to right, wrapping at 24 columns
        grid = item['gridPos']
        if x + grid['w'] > 24:
            x, y, row_height = 0, y + row_height, 0
        grid.update(x=x, y=y)
        x, row_height = x + grid['w'], max(row_height, grid['h'])
        item['id'] = number
    return {'uid': uid, 'title': title, 'tags': ['space-race'], 'timezone': 'utc', 'refresh': refresh,
            'time': {'from': 'now-6h', 'to': 'now'}, 'schemaVersion': 39, 'editable': True, 'panels': panels}


def at(x, y):
    """Position on the masthead's fixed 100 x 10 canvas."""
    return {'x': {'datum': x, 'type': 'quantitative', 'scale': {'domain': [0, 100]}, 'axis': None},
            'y': {'datum': y, 'type': 'quantitative', 'scale': {'domain': [0, 10]}, 'axis': None}}


def label(x, y, text, **mark):
    return {'mark': {'type': 'text', 'color': INK, **mark}, 'encoding': {**at(x, y), 'text': text}}


def monitor():
    two = "sector_id IN ('beamed_energy', 'orbital_compute')"
    masthead = vega((24, 4), '''
        SELECT 'MET day ' || to_char(day, 'FM99,999') || '  ·  tick ' || to_char(tick, 'FM99,999') AS dateline,
               'Vol. ' || (week / 52 + 1) || ', Issue ' || (week % 52 + 1) AS issue FROM market.now''', {
        'layer': [
            {'data': {'values': [{}]}, 'mark': {'type': 'rect', 'color': BLUE},
             'encoding': {**at(0, 0), 'x2': {'datum': 13}, 'y2': {'datum': 10}}},
            {'data': {'values': [{}]}, **label(6.5, 5, {'value': 'WEEKLY'}, color='#ffffff', fontSize=20, fontWeight='bold')},
            {'data': {'values': [{}]}, **label(56, 6.6, {'value': 'ORBITAL SERVICES MONITOR'}, color=BLUE, fontSize=30,
                                             fontWeight='bold')},
            label(56, 2.6, {'field': 'dateline'}, fontSize=14),
            label(99, 2.6, {'field': 'issue'}, fontSize=14, align='right'),
            {'data': {'values': [{}]}, **label(99, 6.6, {'value': f'Spaceport Cornwall ground segment · {COMPANY}'},
                                             fontSize=11, align='right', color=GREY)},
        ]})

    supply = vega((14, 10), f'''
        SELECT s.week_of_year AS week,
               CASE WHEN s.week / 52 = n.week / 52 THEN 'TY ' ELSE 'LY ' END || {SECTOR_LABEL} AS series, s.served_pct
          FROM market.sector_weekly s, market.now n
         WHERE {two} AND s.week / 52 >= n.week / 52 - 1 ORDER BY 1''', {
        'title': 'Power v. Compute - World Supply (% of world demand served)',
        'mark': {'type': 'line', 'point': True, 'tooltip': True},
        'encoding': {
            'x': {'field': 'week', 'type': 'quantitative', 'title': 'Week', 'scale': {'domain': [1, 52]},
                  'axis': {'values': [1, 8, 15, 22, 29, 36, 43, 50]}},
            'y': {'field': 'served_pct', 'type': 'quantitative', 'title': '% of demand'},
            'color': {'field': 'series', 'type': 'nominal', 'scale': {
                'domain': ['LY Power', 'LY Compute', 'TY Power', 'TY Compute'],
                'range': ['#9db8e0', '#b5b5b5', BLUE, INK]}},
            'strokeDash': {'field': 'series', 'type': 'nominal', 'legend': None, 'scale': {
                'domain': ['LY Power', 'LY Compute', 'TY Power', 'TY Compute'], 'range': [[4, 3], [4, 3], [1, 0], [1, 0]]}}}})

    average = vega((10, 10), f'''
        WITH w AS (SELECT s.*, n.week AS this_week, {SECTOR_LABEL} AS sector FROM market.sector_weekly s, market.now n WHERE {two})
        SELECT 1 AS ord, sector, sector || ' TW' AS bar, served_pct FROM w WHERE week = this_week
        UNION ALL SELECT 2, sector, sector || ' LW', served_pct FROM w WHERE week = this_week - 1
        UNION ALL SELECT 3, sector, sector || ' YTD (Avg.)', avg(served_pct) FROM w WHERE week / 52 = this_week / 52 GROUP BY sector
        UNION ALL SELECT 4, sector, sector || ' LY (Same Week)', served_pct FROM w WHERE week = this_week - 52
        ORDER BY 1, 2 DESC''', {
        'title': 'Avg. Tick Supply (% of world demand served)',
        'encoding': {'x': {'field': 'bar', 'type': 'nominal', 'sort': None, 'title': None, 'axis': {'labelAngle': -30}},
                     'y': {'field': 'served_pct', 'type': 'quantitative', 'title': '% of demand'}},
        'layer': [
            {'mark': {'type': 'bar', 'tooltip': True},
             'encoding': {'color': {'field': 'sector', 'type': 'nominal', 'scale': SECTOR_SCALE, 'legend': None}}},
            {'mark': {'type': 'text', 'dy': -7, 'color': INK},
             'encoding': {'text': {'field': 'served_pct', 'type': 'quantitative', 'format': ',.0f'}}}]})

    change = ("CASE WHEN lw IS NULL THEN 'opened coverage at ' WHEN tw >= lw THEN 'rose ' || round((tw / nullif(lw, 0) - 1) * 100) "
              "|| '% week-over-week to ' ELSE 'fell ' || round((1 - tw / nullif(lw, 0)) * 100) || '% week-over-week to ' END")
    commentary = vega((24, 4), f'''
        WITH n AS (SELECT * FROM market.now),
        s AS (SELECT w.sector_id, max(w.served_pct) FILTER (WHERE w.week = n.week) AS tw,
                     max(w.served_pct) FILTER (WHERE w.week = n.week - 1) AS lw,
                     max(w.price) FILTER (WHERE w.week = n.week) AS price
                FROM market.sector_weekly w, n GROUP BY w.sector_id),
        t AS (SELECT max(tick) AS tick FROM market.standings),
        us AS (SELECT rank, net_economic_value, (SELECT count(*) FROM market.standings, t WHERE standings.tick = t.tick) AS field,
                      (SELECT rank FROM market.standings b, t WHERE b.company_id = a.company_id AND b.tick <= t.tick - 19
                        ORDER BY b.tick DESC LIMIT 1) AS rank_lw
                 FROM market.standings a, t WHERE a.tick = t.tick AND a.company_id = '{COMPANY}')
        SELECT 1 AS n, '•  Beamed power supply ' || {change} || round(tw) || '% of world demand; clearing price $'
               || round(price) || '/MWh.' AS line FROM s WHERE sector_id = 'beamed_energy'
        UNION ALL SELECT 2, '•  Orbital compute supply ' || {change} || round(tw) || '% of world demand; clearing price $'
               || round(price) || '/PFLOP-tick.' FROM s WHERE sector_id = 'orbital_compute'
        UNION ALL SELECT 3, '•  Landed markets: zero-g manufacturing ' || round(max(tw) FILTER (WHERE sector_id = 'zero_g_manufacturing'))
               || '% served at $' || to_char(max(price) FILTER (WHERE sector_id = 'zero_g_manufacturing'), 'FM999,999,999')
               || '/t; rare metals ' || round(max(tw) FILTER (WHERE sector_id = 'rare_metals')) || '% served at $'
               || to_char(max(price) FILTER (WHERE sector_id = 'rare_metals'), 'FM999,999,999') || '/t.' FROM s
        UNION ALL SELECT 4, '•  AmazeAmazeAmaze ranks ' || rank || ' of ' || field || ' monitored operators at $'
               || to_char(net_economic_value / 1e6, 'FM999,990.00') || 'M net economic value'
               || CASE WHEN rank_lw IS NULL THEN '.' WHEN rank_lw > rank THEN ', up ' || (rank_lw - rank) || ' on the week.'
                       WHEN rank_lw < rank THEN ', down ' || (rank - rank_lw) || ' on the week.' ELSE ', unchanged on the week.' END
          FROM us
        ORDER BY 1''', {
        'mark': {'type': 'text', 'align': 'left', 'fontSize': 14, 'color': INK},
        'encoding': {'x': {'datum': 0, 'type': 'quantitative', 'scale': {'domain': [0, 100]}, 'axis': None},
                     'y': {'field': 'n', 'type': 'ordinal', 'axis': None}, 'text': {'field': 'line'}}})

    # GEO power desk: our beamed-power satellites, from the company stream.
    receipts = '''r AS (SELECT (packet->>'tick')::int AS tick, packet->'data'->>'summary' AS s FROM ground_stream_packets
                      WHERE packet->>'kind' = 'action_receipt' AND (packet->'data'->>'ok')::boolean)'''
    pulses = '''p AS (SELECT (packet->>'tick')::int AS tick, (packet->'data'->>'beamed_power_revenue_usd')::float8 AS revenue,
                           packet->'data'->'assemblies' AS assemblies
                      FROM ground_stream_packets WHERE packet->>'kind' = 'telemetry_pulse')'''
    usd = "(regexp_match(s, ' for \\$([0-9]+)'))[1]::numeric"
    deployments = f'''{receipts},
        launch AS (SELECT tick, lag(tick, 1, 0) OVER (ORDER BY tick) AS previous FROM r WHERE s LIKE 'ORBIT ACHIEVED%'),
        sat AS (SELECT tick AS deployed, m[1] AS kit, m[2] AS label, m[3] AS asm
                  FROM (SELECT tick, regexp_match(s, 'deployed kit (kit-[0-9]+) as ''(geosat[^'']*)'' \\((asm-[0-9]+)\\)') AS m FROM r) d
                 WHERE m IS NOT NULL),
        fleet AS (SELECT a->>'assembly_id' AS asm, a->>'node_id' AS node, (a->>'health')::float8 AS health
                    FROM (SELECT packet FROM ground_stream_packets WHERE packet->>'kind' = 'telemetry_pulse'
                           ORDER BY generation DESC, seq DESC LIMIT 1) latest,
                         jsonb_array_elements(latest.packet->'data'->'assemblies') a),
        cost AS (SELECT sat.*, l.tick AS launched,
                        (SELECT min(tick) FROM r WHERE s LIKE 'Lambert departure ' || sat.asm || ':%geo_ring%') AS departed,
                        (SELECT {usd} FROM r WHERE s LIKE 'packed payload kit%' AND s LIKE '%(' || sat.kit || ',%' LIMIT 1) AS kit_usd,
                        (SELECT {usd} FROM r b WHERE b.s LIKE 'built %' AND b.s LIKE '%(' || (
                            SELECT (regexp_match(t.s, 'from ([a-z_0-9-]+) ->'))[1] FROM r t
                             WHERE t.s LIKE 'transferred %' AND t.s LIKE '%/' || sat.asm || ' at %' ORDER BY t.tick LIMIT 1) || ')%'
                          LIMIT 1) AS lifter_usd,
                        (SELECT sum({usd}) FROM r WHERE s ~ '^bought .* (lox|lch4|lh2) ' AND tick > l.previous AND tick <= l.tick) AS propellant_usd
                   FROM sat JOIN LATERAL (SELECT * FROM launch WHERE launch.tick < sat.deployed ORDER BY tick DESC LIMIT 1) l ON true)'''
    geo_cost = table((24, 7), 'GEO Power Desk - all-in cost per deployment (propellant = pad purchases since the previous launch)', f'''
        WITH {deployments}
        SELECT c.label AS "Satellite", c.launched AS "Launch tick", c.departed AS "Left LEO",
               coalesce(c.lifter_usd, 0) AS "Lifter", c.kit_usd AS "Kit", c.propellant_usd AS "Propellant",
               coalesce(c.lifter_usd, 0) + c.kit_usd + c.propellant_usd AS "All-in",
               CASE WHEN f.node = 'geo_ring' AND f.health > 0 THEN 'On station'
                    WHEN f.asm IS NULL THEN CASE WHEN c.departed IS NULL THEN 'Lost before GEO' ELSE 'Gone' END
                    WHEN f.health <= 0 THEN 'Lost at ' || f.node ELSE 'At ' || f.node END AS "Status",
               round((f.health * 100)::numeric) AS "Health %"
          FROM cost c LEFT JOIN fleet f USING (asm) ORDER BY c.launched''',
                     {'Lifter': 'currencyUSD', 'Kit': 'currencyUSD', 'Propellant': 'currencyUSD', 'All-in': 'currencyUSD'})

    geo_returns = table((24, 4), 'GEO Power Desk - marginal satellite economics at the current rate (match ends at tick 10,080)', f'''
        WITH {pulses}, {deployments},
        now AS (SELECT max(tick) AS tick FROM p),
        rate AS (SELECT (max(p.revenue) FILTER (WHERE p.tick = now.tick) - max(p.revenue) FILTER (WHERE p.tick = now.tick - 50)) / 50 AS per_tick,
                        max(p.revenue) FILTER (WHERE p.tick = now.tick) AS cumulative FROM p, now),
        station AS (SELECT count(*) AS sats FROM fleet WHERE node = 'geo_ring' AND health > 0),
        spend AS (SELECT avg(coalesce(lifter_usd, 0) + kit_usd + propellant_usd) FILTER (WHERE departed IS NOT NULL AND lifter_usd IS NOT NULL) AS new_lifter,
                         sum(coalesce(lifter_usd, 0) + kit_usd + propellant_usd) AS programme FROM cost),
        power AS (SELECT clearing_price_usd AS price, saturation_ratio * 100 AS served FROM market.sector_ticks
                   WHERE sector_id = 'beamed_energy' ORDER BY tick DESC LIMIT 1)
        SELECT station.sats AS "Sats on station", round(power.price::numeric, 2) AS "Power price $/MWh",
               round(power.served::numeric) AS "World demand served %", rate.per_tick AS "Revenue per tick",
               rate.per_tick / nullif(station.sats, 0) AS "Per sat per tick", rate.cumulative AS "Power revenue to date",
               spend.programme AS "Programme spend", spend.new_lifter AS "All-in, new lifter",
               round((spend.new_lifter / nullif(rate.per_tick / nullif(station.sats, 0), 0))::numeric) AS "Payback ticks",
               10080 - now.tick AS "Ticks left",
               (10080 - now.tick) * rate.per_tick / nullif(station.sats, 0) AS "Revenue left per sat"
          FROM now, rate, station, spend, power''',
                        {name: 'currencyUSD' for name in ('Revenue per tick', 'Per sat per tick', 'Power revenue to date',
                                                          'Programme spend', 'All-in, new lifter', 'Revenue left per sat')})

    geo_health = table((10, 8), 'GEO Power Desk - health-adjusted outlook (wear over the last 300 ticks, projected linearly)', f'''
        WITH {pulses},
        h AS (SELECT p.tick, a->>'label' AS label, (a->>'health')::float8 AS health FROM p, jsonb_array_elements(p.assemblies) a
               WHERE a->>'node_id' = 'geo_ring' AND p.tick > (SELECT max(tick) FROM p) - 300),
        w AS (SELECT label, (array_agg(health ORDER BY tick DESC))[1] AS health, max(tick) AS tick,
                     -regr_slope(health, tick) AS wear FROM h GROUP BY label)
        SELECT label AS "Satellite", round((health * 100)::numeric, 1) AS "Health %",
               round((wear * 100000)::numeric, 1) AS "Wear % per 1,000 ticks",
               CASE WHEN wear > 0 THEN round((tick + (health - 0.4) / wear)::numeric) END AS "Tick at 40% health",
               round((greatest(health - wear * (10080 - tick), 0) * 100)::numeric) AS "Health % at match end"
          FROM w ORDER BY 1''')

    geo_market = vega((14, 8), '''
        SELECT tick, clearing_price_usd AS price, saturation_ratio * 100 AS served_pct FROM market.sector_ticks
         WHERE sector_id = 'beamed_energy' AND tick > (SELECT max(tick) FROM market.sector_ticks) - 600 ORDER BY tick''', {
        'title': 'Beamed Power - clearing price (blue, $/MWh) v. world demand served (black, %)',
        'encoding': {'x': {'field': 'tick', 'type': 'quantitative', 'scale': {'zero': False}}},
        'resolve': {'scale': {'y': 'independent'}},
        'layer': [
            {'mark': {'type': 'line', 'color': BLUE, 'tooltip': True},
             'encoding': {'y': {'field': 'price', 'type': 'quantitative', 'title': '$/MWh', 'axis': {'titleColor': BLUE}}}},
            {'mark': {'type': 'line', 'color': INK, 'tooltip': True},
             'encoding': {'y': {'field': 'served_pct', 'type': 'quantitative', 'title': '% of demand served'}}}]})

    parity = vega((24, 10), f'''
        SELECT d.day, {SECTOR_LABEL} AS sector, d.parity_pct FROM market.sector_daily d, market.now n
         WHERE d.day > n.day - 364 ORDER BY 1''', {
        'title': 'Parity Price Chart (clearing price as % of base price)',
        'layer': [
            {'mark': {'type': 'line', 'tooltip': True},
             'encoding': {'x': {'field': 'day', 'type': 'quantitative', 'title': 'MET day', 'scale': {'zero': False}},
                          'y': {'field': 'parity_pct', 'type': 'quantitative', 'title': '% of base price'},
                          'color': {'field': 'sector', 'type': 'nominal', 'scale': SECTOR_SCALE}}},
            {'data': {'values': [{}]}, 'mark': {'type': 'rule', 'color': GREY, 'strokeDash': [6, 4]},
             'encoding': {'y': {'datum': 100}}}]})

    days = ', '.join(f"round(max(d.served_pct) FILTER (WHERE d.day = n.day - {6 - i})) AS \"{'Today' if i == 6 else f'D-{6 - i}'}\""
                     for i in range(7))
    week = table((24, 6), 'World supply (% of world demand served) - week ending today', f'''
        SELECT {SECTOR_LABEL} AS "Sector", min(d.unit_label) AS "Unit", {days},
               round(avg(d.served_pct) FILTER (WHERE d.day > n.day - 7)) AS "TW avg",
               round(avg(d.served_pct) FILTER (WHERE d.day <= n.day - 7)) AS "LW avg",
               round((avg(d.served_pct) FILTER (WHERE d.day > n.day - 7)
                      / nullif(avg(d.served_pct) FILTER (WHERE d.day <= n.day - 7), 0) - 1) * 100) AS "% Change"
          FROM market.sector_daily d, market.now n WHERE d.day > n.day - 14 GROUP BY sector_id ORDER BY 1''',
                 {'% Change': 'percent'})

    share = vega((12, 9), f'''
        WITH w AS (SELECT s.*, n.week AS this_week, {SECTOR_LABEL} AS sector FROM market.sector_weekly s, market.now n)
        SELECT 1 AS ord, 'This Week' AS period, sector, value FROM w WHERE week = this_week
        UNION ALL SELECT 2, 'Last Week', sector, value FROM w WHERE week = this_week - 1
        UNION ALL SELECT 3, 'YTD', sector, avg(value) FROM w WHERE week / 52 = this_week / 52 GROUP BY sector
        ORDER BY 1''', {
        'title': 'World Clearing Value - share by sector',
        'facet': {'column': {'field': 'period', 'type': 'nominal', 'sort': ['This Week', 'Last Week', 'YTD'], 'title': None}},
        'spec': {'width': 150, 'height': 150, 'mark': {'type': 'arc', 'tooltip': True},
                 'encoding': {'theta': {'field': 'value', 'type': 'quantitative', 'stack': 'normalize'},
                              'color': {'field': 'sector', 'type': 'nominal', 'scale': SECTOR_SCALE}}}}, container=False)

    rolling = vega((12, 9), f'''
        SELECT d.day, {SECTOR_LABEL} AS sector, d.value FROM market.sector_daily d, market.now n
         WHERE d.day > n.day - 364 ORDER BY 1''', {
        'title': 'Rolling 364-Day Clearing Value (USD per tick)',
        'mark': {'type': 'area', 'tooltip': True},
        'encoding': {'x': {'field': 'day', 'type': 'quantitative', 'title': 'MET day', 'scale': {'zero': False}},
                     'y': {'field': 'value', 'type': 'quantitative', 'stack': 'zero', 'title': 'USD per tick',
                           'axis': {'format': '$~s'}},
                     'color': {'field': 'sector', 'type': 'nominal', 'scale': SECTOR_SCALE}}})

    money = {'field': 'tick', 'type': 'quantitative', 'title': 'tick', 'scale': {'zero': False}}
    field = vega((24, 10), f'''
        SELECT tick, percentile_cont(0.10) WITHIN GROUP (ORDER BY net_economic_value) AS p10,
               percentile_cont(0.25) WITHIN GROUP (ORDER BY net_economic_value) AS p25,
               percentile_cont(0.50) WITHIN GROUP (ORDER BY net_economic_value) AS median,
               percentile_cont(0.75) WITHIN GROUP (ORDER BY net_economic_value) AS p75,
               percentile_cont(0.90) WITHIN GROUP (ORDER BY net_economic_value) AS p90,
               max(net_economic_value) FILTER (WHERE company_id = '{COMPANY}') AS us
          FROM market.standings WHERE tick > (SELECT max(tick) FROM market.standings) - 2000 GROUP BY tick ORDER BY tick''', {
        'title': 'Field Ranges - Net Economic Value (band: 10th-90th and 25th-75th percentile; black: median; red: AmazeAmazeAmaze)',
        'encoding': {'x': money},
        'layer': [
            {'mark': {'type': 'area', 'color': BLUE, 'opacity': 0.15},
             'encoding': {'y': {'field': 'p10', 'type': 'quantitative', 'title': 'USD', 'axis': {'format': '$~s'}},
                          'y2': {'field': 'p90'}}},
            {'mark': {'type': 'area', 'color': BLUE, 'opacity': 0.3}, 'encoding': {'y': {'field': 'p25', 'type': 'quantitative'},
                                                                                   'y2': {'field': 'p75'}}},
            {'mark': {'type': 'line', 'color': INK}, 'encoding': {'y': {'field': 'median', 'type': 'quantitative'}}},
            {'mark': {'type': 'line', 'color': RED, 'strokeWidth': 2.5, 'tooltip': True},
             'encoding': {'y': {'field': 'us', 'type': 'quantitative'}}}]})

    movers = table((14, 10), 'Monitored Operators - Net Economic Value, largest weekly moves', '''
        WITH t AS (SELECT max(tick) AS tick FROM market.standings),
             tw AS (SELECT s.* FROM market.standings s, t WHERE s.tick = t.tick),
             lw AS (SELECT s.* FROM market.standings s
                     WHERE s.tick = (SELECT max(b.tick) FROM market.standings b, t WHERE b.tick <= t.tick - 19))
        SELECT tw.name AS "Operator", tw.rank AS "Rank", tw.net_economic_value AS "This Week",
               lw.net_economic_value AS "Last Week", tw.net_economic_value - lw.net_economic_value AS "Change",
               round(((tw.net_economic_value / nullif(lw.net_economic_value, 0) - 1) * 100)::numeric, 1) AS "% Change"
          FROM tw JOIN lw USING (company_id)
         ORDER BY abs(tw.net_economic_value - lw.net_economic_value) DESC LIMIT 10''',
                   {'This Week': 'currencyUSD', 'Last Week': 'currencyUSD', 'Change': 'currencyUSD', '% Change': 'percent'})

    orders = table((10, 10), 'Open Orders - peer-to-peer book', '''
        SELECT commodity AS "Commodity", node_id AS "Node", side AS "Side", limit_price AS "Limit",
               remaining_qty AS "Qty", expires_tick AS "Expires" FROM market.open_orders ORDER BY 1, 4''',
                   {'Limit': 'currencyUSD'})

    disclaimer = panel('text', (24, 5), options={'mode': 'markdown', 'content': (
        'Disclaimer: AmazeAmazeAmaze, its crews and its autonomous agents shall not be liable for any damages, incidental, '
        'consequential or orbital, resulting from the use or content of this publication.\n\n'
        'Supply, demand and clearing prices are read from the public market feed every tick; operator standings every third '
        'tick. One tick is 8.64 hours of mission time, so a day is about 2.8 ticks, a week is 7 days and a year is 52 weeks. '
        'TW is this week, LW last week, TY this year, LY last year. Parity is the sector base price: $480/MWh beamed power, '
        '$620/PFLOP-tick orbital compute, $105,000/t rare metals, $175,000/t zero-g manufacturing. Coverage begins at the '
        'first recorded tick; earlier weeks are blank.')})

    return dashboard('sol-monitor', 'Orbital Services Monitor', [
        masthead, supply, average, commentary, geo_returns, geo_cost, geo_health, geo_market,
        parity, week, share, rolling, field, movers, orders, disclaimer], '10s')


def stat(grid, title, sql, units=None):
    overrides = [{'matcher': {'id': 'byName', 'options': name},
                  'properties': [{'id': 'unit', 'value': unit}, {'id': 'decimals', 'value': 0}]}
                 for name, unit in (units or {}).items()]
    return panel('stat', grid, sql, title=title, transparent=False, fieldConfig={'defaults': {}, 'overrides': overrides},
                 options={'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '/.*/', 'values': False},
                          'textMode': 'value_and_name', 'colorMode': 'none', 'graphMode': 'none', 'justifyMode': 'center'})


def mission_control():
    """Our own company: the metrics of the local mission-control page, from the telemetry worker's tables."""
    def pulse(count):
        return f"""pulse AS (SELECT (packet->>'tick')::int AS tick, packet->'data' AS d FROM ground_stream_packets
                    WHERE packet->>'kind' = 'telemetry_pulse' ORDER BY generation DESC, seq DESC LIMIT {count})"""

    def ago(field, ticks):
        return f"(SELECT (d->>'{field}')::float8 FROM pulse WHERE tick <= latest.tick - {ticks} ORDER BY tick DESC LIMIT 1)"

    latest = 'latest AS (SELECT * FROM pulse ORDER BY tick DESC LIMIT 1)'
    income = f"((latest.d->>'beamed_power_revenue_usd')::float8 - {ago('beamed_power_revenue_usd', 20)}) / 20"
    per_sat = (f"{income} / nullif((SELECT count(*) FROM jsonb_array_elements(latest.d->'assemblies') a "
               "WHERE a->>'node_id' = 'geo_ring' AND (a->>'health')::float8 > 0), 0)")
    receipts = """r AS (SELECT (packet->>'tick')::int AS tick, packet->'data'->>'summary' AS s FROM ground_stream_packets
                    WHERE packet->>'kind' = 'action_receipt' AND (packet->'data'->>'ok')::boolean)"""
    money = 'currencyUSD'

    def chart(title, sql, unit):
        return vega((8, 9), sql, {
            'title': title, 'mark': {'type': 'line', 'tooltip': True},
            'encoding': {'x': {'field': 'tick', 'type': 'quantitative', 'scale': {'zero': False}},
                         'y': {'field': 'value', 'type': 'quantitative', 'title': unit, 'axis': {'format': '$~s'},
                               'scale': {'zero': False}},
                         'color': {'field': 'series', 'type': 'nominal', 'scale': {'range': [BLUE, INK]}}}})

    return dashboard('sol-telemetry', 'Mission Control', [
        stat((8, 4), 'Match', f"""WITH {pulse(1)}, {latest}
            SELECT tick AS "Tick", 10080 - tick AS "Ticks left", round((10080 - tick) * 2.5 / 60) AS "Minutes left",
                   d->'home_weather'->>'clearance' AS "Cornwall weather",
                   round((d->'home_weather'->>'wind_shear_ms')::numeric, 1) AS "Wind shear m/s" FROM latest"""),
        stat((8, 4), 'Net value and rank', f"""
            WITH t AS (SELECT max(tick) AS tick FROM market.standings),
                 us AS (SELECT s.* FROM market.standings s WHERE s.company_id = '{COMPANY}')
            SELECT now.net_economic_value AS "Net value", now.rank AS "Rank",
                   now.net_economic_value - past.net_economic_value AS "Change, 100 ticks", past.rank - now.rank AS "Places gained"
              FROM t, LATERAL (SELECT * FROM us WHERE us.tick = t.tick) now,
                   LATERAL (SELECT * FROM us WHERE us.tick <= t.tick - 100 ORDER BY us.tick DESC LIMIT 1) past""",
             {'Net value': money, 'Change, 100 ticks': money}),
        stat((8, 4), 'Cash', f"""WITH {pulse(60)}, {latest}
            SELECT (latest.d->>'cash')::float8 AS "Cash", (latest.d->>'cash')::float8 - {ago('cash', 20)} AS "Change, 20 ticks",
                   (latest.d->>'credit_debt')::float8 AS "Credit debt" FROM latest""",
             {'Cash': money, 'Change, 20 ticks': money, 'Credit debt': money}),
        stat((8, 4), 'Income', f"""WITH {pulse(60)}, {latest}
            SELECT {income} AS "Per tick", {income} * 1440 AS "Per hour",
                   (latest.d->>'beamed_power_revenue_usd')::float8 AS "Power revenue to date" FROM latest""",
             {'Per tick': money, 'Per hour': money, 'Power revenue to date': money}),
        stat((8, 4), 'Satellites', f"""WITH {pulse(1)}, {latest}
            SELECT count(*) FILTER (WHERE a->>'node_id' = 'geo_ring' AND (a->>'health')::float8 > 0) AS "Earning at GEO",
                   count(*) FILTER (WHERE a->>'node_id' = 'leo_return') AS "At LEO",
                   count(*) FILTER (WHERE (a->>'in_transit')::boolean) AS "In transit",
                   count(*) FILTER (WHERE (a->>'has_fault')::boolean) AS "With a fault"
              FROM latest, jsonb_array_elements(latest.d->'assemblies') a"""),
        stat((8, 4), "Next flight: go or hold (one satellite's income x ticks left / 3, against a $290,000 flight)",
             f"""WITH {pulse(60)}, {latest}
            SELECT CASE WHEN {per_sat} * (10080 - latest.tick) / 3 > 290000 THEN 'GO' ELSE 'HOLD' END AS "Call",
                   {per_sat} * (10080 - latest.tick) / 3 AS "Expected return", {per_sat} AS "Per satellite per tick" FROM latest""",
             {'Expected return': money, 'Per satellite per tick': money}),
        chart('Cash and net value', f"""WITH {pulse(3000)}
            SELECT tick, 'Cash' AS series, (d->>'cash')::float8 AS value FROM pulse
            UNION ALL SELECT tick, 'Net value', net_economic_value FROM market.standings WHERE company_id = '{COMPANY}'
            ORDER BY tick""", 'USD'),
        chart('Income per tick (20-tick average)', f"""WITH {pulse(3000)}
            SELECT tick, 'Beamed power' AS series, ((d->>'beamed_power_revenue_usd')::float8
                   - lag((d->>'beamed_power_revenue_usd')::float8, 20) OVER (ORDER BY tick)) / 20 AS value
              FROM pulse ORDER BY tick""", 'USD per tick'),
        chart('Power price', """SELECT tick, 'Clearing price' AS series, clearing_price_usd AS value
              FROM market.sector_ticks WHERE sector_id = 'beamed_energy' ORDER BY tick""", '$/MWh'),
        table((12, 10), 'Fleet', f"""WITH {pulse(1)}, {latest}
            SELECT a->>'label' AS "Label", a->>'node_id' AS "Orbit", round(((a->>'health')::float8 * 100)::numeric) AS "Health %",
                   round((a->>'fuel_t')::numeric, 1) AS "Fuel t", (a->>'has_fault')::boolean AS "Fault",
                   (a->>'in_transit')::boolean AS "In transit"
              FROM latest, jsonb_array_elements(latest.d->'assemblies') a ORDER BY a->>'label' !~ 'sat', a->>'label'"""),
        table((12, 10), 'Flight log', f"""WITH {receipts},
            launch AS (SELECT tick, (regexp_match(s, ': ([0-9.]+ x [0-9.]+ km)'))[1] AS orbit,
                              (regexp_match(s, 'fuel rem ([0-9.]+)t'))[1] AS left_t,
                              (SELECT regexp_match(d.s, 'as ''([^'']+)'' \\((asm-[0-9]+)\\)') FROM r d
                                WHERE d.tick > r.tick AND d.s LIKE 'deployed kit%' ORDER BY d.tick LIMIT 1) AS payload
                         FROM r WHERE s LIKE 'ORBIT ACHIEVED%')
            SELECT l.tick AS "Tick", l.payload[1] AS "Payload", l.orbit AS "Orbit", l.left_t AS "Prop left t",
                   (SELECT (regexp_match(t.s, '-> ([a-z_]+) '))[1] || ', ' || (regexp_match(t.s, 'cruise prop ([0-9.]+)t'))[1]
                           || ' t, ETA ' || (regexp_match(t.s, 'ETA (T[0-9]+)'))[1]
                      FROM r t WHERE t.s LIKE 'Lambert departure ' || l.payload[2] || ':%' ORDER BY t.tick DESC LIMIT 1) AS "Transfer"
              FROM launch l ORDER BY l.tick DESC"""),
        table((16, 11), 'Event feed (repeats of one message collapse into a count)', """
            WITH e AS (SELECT (packet->>'tick')::int AS tick,
                              CASE packet->>'kind' WHEN 'action_receipt'
                                   THEN CASE WHEN (packet->'data'->>'ok')::boolean THEN 'OK' ELSE 'FAIL' END
                                   WHEN 'dm_received' THEN 'message' ELSE coalesce(packet->'data'->>'category', 'event') END AS kind,
                              coalesce(packet->'data'->>'summary', packet->'data'->>'message', packet->'data'->>'body') AS text
                         FROM ground_stream_packets WHERE packet->>'kind' IN ('action_receipt', 'event', 'dm_received')
                        ORDER BY generation DESC, seq DESC LIMIT 400)
            SELECT max(tick) AS "Tick", kind AS "Kind", count(*) AS "Count", left((array_agg(text ORDER BY tick DESC))[1], 220) AS "Latest"
              FROM e GROUP BY kind, regexp_replace(text, '[0-9.]+', '#', 'g') ORDER BY 1 DESC LIMIT 60"""),
        table((8, 11), 'Leaderboard: top 8 and us', f"""
            SELECT rank AS "Rank", name AS "Operator", net_economic_value AS "Net value" FROM market.standings
             WHERE tick = (SELECT max(tick) FROM market.standings) AND (rank <= 8 OR company_id = '{COMPANY}') ORDER BY rank""",
              {'Net value': money}),
    ], '10s')


def fleet():
    # The calendar of market/recorder.py: day = floor(tick * 0.36) and a year is 364 days, about 1011 ticks.
    # 2600 pulses reach back past the start of last year, even where the stream replayed some ticks.
    pulses = '''
        WITH p AS (SELECT DISTINCT ON (tick) tick, d, floor(tick * 0.36)::int / 364 AS yr,
                          (d->>'beamed_power_revenue_usd')::float8 + (d->>'orbital_compute_revenue_usd')::float8 AS revenue
                     FROM (SELECT (packet->>'tick')::int AS tick, packet->'data' AS d, generation, seq
                             FROM ground_stream_packets WHERE packet->>'kind' = 'telemetry_pulse'
                            ORDER BY generation DESC, seq DESC LIMIT 2600) recent
                    ORDER BY tick DESC, generation DESC, seq DESC),
             cur AS (SELECT * FROM p ORDER BY tick DESC LIMIT 1),
             h AS (SELECT p.tick, p.yr, x->>'assembly_id' AS id, (x->>'health')::float8 AS health,
                          (x->>'has_fault')::boolean AS fault
                     FROM p, jsonb_array_elements(p.d->'assemblies') x)'''
    # One row per assembly in the latest pulse. Revenue is cumulative, so a year's revenue is a difference.
    summary = pulses + ''',
             s AS (SELECT o.id, max(o.health) AS max_health,
                          (array_agg(o.health ORDER BY o.tick) FILTER (WHERE o.yr = cur.yr))[1] AS ty_open,
                          (array_agg(o.health ORDER BY o.tick) FILTER (WHERE o.yr = cur.yr - 1))[1] AS ly_open,
                          (array_agg(o.health ORDER BY o.tick DESC) FILTER (WHERE o.yr = cur.yr - 1))[1] AS ly_close,
                          count(*) FILTER (WHERE o.onset AND o.yr = cur.yr) AS faults_ty
                     FROM (SELECT *, fault AND NOT coalesce(lag(fault) OVER (PARTITION BY id ORDER BY tick), false) AS onset
                             FROM h) o, cur GROUP BY o.id),
             c AS (SELECT max(p.revenue) - coalesce(max(p.revenue) FILTER (WHERE p.yr < cur.yr), min(p.revenue)) AS revenue_ty,
                          max(p.revenue) FILTER (WHERE p.yr = cur.yr - 1)
                          - coalesce(max(p.revenue) FILTER (WHERE p.yr < cur.yr - 1),
                                     min(p.revenue) FILTER (WHERE p.yr = cur.yr - 1)) AS revenue_ly
                     FROM p, cur)
        SELECT a.unit, x->>'label' AS label, s.id, x->>'node_id' AS node, x->>'link_tier' AS link,
               (x->>'health')::float8 AS health, s.max_health, (x->>'health')::float8 - s.ty_open AS ty_change,
               s.ly_close - s.ly_open AS ly_change, s.faults_ty, (x->>'has_fault')::boolean::int AS fault,
               (x->>'in_transit')::boolean::int AS transit, (x->>'node_id' = cur.d->>'home_spaceport_id')::int AS home,
               (x->>'power_ratio')::float8 AS power, (x->>'battery_kwh')::float8 AS battery_kwh,
               (x->>'bus_temp_k')::float8 AS bus_temp_k, (x->>'fuel_t')::float8 AS fuel_t, cur.tick,
               (SELECT tick FROM market.now) AS market_tick, count(*) OVER () AS fleet,
               sum((x->>'has_fault')::boolean::int) OVER () AS faulted, (cur.d->>'cash')::float8 AS cash,
               c.revenue_ty, c.revenue_ly
          FROM cur CROSS JOIN c CROSS JOIN LATERAL jsonb_array_elements(cur.d->'assemblies') WITH ORDINALITY a(x, unit)
          JOIN s ON s.id = a.x->>'assembly_id'
         ORDER BY a.unit'''
    # Daily health of the same assemblies, on a two-year frame: day 0 opens last year, day 364 this year.
    history = pulses + '''
        SELECT h.id, floor(h.tick * 0.36)::int - 364 * (cur.yr - 1) AS day, min(h.health) AS day_health,
               bool_or(h.fault)::int AS day_fault
          FROM h, cur
         WHERE h.yr >= cur.yr - 1
           AND h.id IN (SELECT x->>'assembly_id' FROM jsonb_array_elements(cur.d->'assemblies') x)
         GROUP BY 1, 2 ORDER BY 1, 2'''

    amber, face, white = '#c98a0c', '#e9ecf1', '#ffffff'
    # OpenTTD's conventions: the lot is green, yellow or red by performance; a unit number is blue in the depot
    # and red when worn out; the status line is red when the vehicle cannot run.
    percent = "format(datum.{}, '+.0%')"
    last_year = f"(isValid(datum.ly_change) ? {percent.format('ly_change')} : 'none')"
    vehicle = [{'calculate': expression, 'as': name} for name, expression in {
        'number': "format(datum.unit, 'd')",
        'number_colour': f"datum.home ? '{BLUE}' : datum.health < 0.5 ? '{RED}' : '{INK}'",
        'lot': f"datum.health < 0.5 ? '{RED}' : datum.health < 0.75 ? '{amber}' : '{GREEN}'",
        'status': "datum.fault ? 'Fault - at ' + datum.node : datum.transit ? 'In transit - ' + datum.node "
                  ": format(datum.power, '.0%') + ' power - at ' + datum.node",
        'status_colour': f"datum.fault ? '{RED}' : '{BLUE}'",
        'flag': f"datum.fault ? '{RED}' : '{GREEN}'",
        'health_now': "format(datum.health, '.0%')",
        'reliability': "format(datum.health, '.0%') + ' (max: ' + format(datum.max_health, '.0%') + ')'",
        'faults': "format(datum.faults_ty, 'd')",
        'trend': f"{percent.format('ty_change')} + ' this year (last year: ' + {last_year} + ')'",
        'power_now': "format(datum.power, '.0%')",
        'battery': "format(datum.battery_kwh, ',.0f') + ' kWh'",
        'bus': "format(datum.bus_temp_k, '.0f') + ' K'",
        'fuel': "format(datum.fuel_t, ',.1f') + ' t'",
        'registry': "'Unit ' + datum.unit + ' - ' + datum.id",
        'clock': "'tick ' + format(datum.tick, ',')",
    }.items()]

    def field(name, colour=None):
        encoding = {'text': {'field': name, 'type': 'nominal'}}
        if colour:
            encoding['color'] = {'field': colour, 'type': 'nominal', 'scale': None}
        return encoding

    # The vehicle list: a caption, one row per assembly and, as in the group window, the fleet's totals.
    across = {'type': 'quantitative', 'scale': {'domain': [0, 100]}, 'axis': None}
    caption = [{'filter': 'datum.unit == 1'}, {'calculate': '0', 'as': 'row'}]
    totals = [{'filter': 'datum.unit == 1'}, {'calculate': 'datum.fleet + 1', 'as': 'row'}]
    behind = 'datum.market_tick - datum.tick'

    def band(colour, only=()):
        return {'transform': list(only), 'mark': {'type': 'rect', 'color': colour},
                'encoding': {'x': {'datum': 0, **across}, 'x2': {'datum': 100}}}

    def cell(x, encoding, only=(), **mark):
        return {'transform': list(only), 'mark': {'type': 'text', 'color': INK, 'align': 'left', 'fontSize': 11, **mark},
                'encoding': {'x': {'datum': x, **across}, **encoding}}

    def spot(x, encoding, only=(), **mark):
        return {'transform': list(only), 'mark': {'type': 'point', 'filled': True, 'opacity': 1, **mark},
                'encoding': {'x': {'datum': x, **across}, **encoding}}

    def total(x, name, value):
        return [cell(x, {'text': {'value': name}}, totals, align='right'), cell(x + 0.4, field(value), totals, color=BLUE)]

    spacecraft = ('M-0.3,-0.4h0.6v0.8h-0.6z M-1,-0.25h0.6v0.5h-0.6z M0.4,-0.25h0.6v0.5h-0.6z '
                  'M-0.4,-0.05h0.1v0.1h-0.1z M0.3,-0.05h0.1v0.1h-0.1z')
    roster = vega((24, 12), summary, {
        'height': {'step': 46},
        'transform': vehicle + [{'calculate': expression, 'as': name} for name, expression in {
            'row': 'datum.unit',
            'title': "'AmazeAmazeAmaze - ' + datum.fleet + ' Spacecraft'",
            'feed': f"datum.clock + ({behind} > 3 ? ' - telemetry is ' + ({behind}) + ' ticks behind the market feed' : '')",
            'feed_colour': f"{behind} > 3 ? '#ffd27a' : '{white}'",
            'year_line': "'Health change: ' + datum.trend",
            'systems': "'Link ' + datum.link + ' - battery ' + datum.battery + ' - fuel ' + datum.fuel",
            'revenue': "format(datum.revenue_ty, '$,.0f') + ' (last year: ' "
                       "+ (isValid(datum.revenue_ly) ? format(datum.revenue_ly, '$,.0f') : 'none') + ')'",
            'cash_now': "format(datum.cash, '$,.0f')",
            'faulted_now': "datum.faulted + ' of ' + datum.fleet",
        }.items()],
        'encoding': {'y': {'field': 'row', 'type': 'ordinal', 'axis': None, 'scale': {'paddingInner': 0.06}}},
        'layer': [
            band(BLUE, caption),
            cell(50, field('title'), caption, align='center', color=white, fontSize=13, fontWeight='bold'),
            cell(99.2, field('feed', 'feed_colour'), caption, align='right'),
            band(face),
            cell(0.6, field('number', 'number_colour'), fontSize=13, fontWeight='bold', dy=-9),
            spot(0.6, {'color': {'field': 'lot', 'type': 'nominal', 'scale': None}}, size=90, xOffset=6, yOffset=10),
            spot(0.6, {}, [{'filter': 'datum.fault == 1'}], shape='triangle-up', color=RED, size=70, xOffset=22, yOffset=10),
            cell(4, field('label'), fontWeight='bold', dy=-14),
            spot(4, {}, shape=spacecraft, color=BLUE, size=480, xOffset=11, yOffset=1),
            cell(4, field('year_line'), fontSize=10, dy=15),
            cell(46, field('status', 'status_colour'), fontSize=12, dy=-7),
            cell(46, field('systems'), color=GREY, fontSize=10, dy=9),
            cell(99.2, field('health_now'), align='right', fontSize=15, fontWeight='bold', dy=-5),
            cell(99.2, {'text': {'value': 'reliability'}}, align='right', color=GREY, fontSize=9, dy=11),
            band('#d9dee7', totals),
            *total(11, 'Revenue this year:', 'revenue'), *total(50, 'Cash:', 'cash_now'),
            *total(76, 'In fault:', 'faulted_now')]})

    # One window per assembly: caption, a viewport on two years of health, the status bar, then the details.
    wide, tall = 390, 254
    right = {'type': 'quantitative', 'scale': {'domain': [0, wide], 'nice': False}, 'axis': None}
    down = {'type': 'quantitative', 'scale': {'domain': [tall, 0], 'nice': False}, 'axis': None}
    once = [{'filter': 'datum.day == datum.last_day'}]  # history has a row per day; draw the window's furniture once
    trace = [{'calculate': f'8 + {wide - 16} * (datum.day + 0.5) / 728', 'as': 'px'},
             {'calculate': '108 - 64 * datum.day_health', 'as': 'py'}]

    def place(x, y):
        return {'x': {'datum': x, **right}, 'y': {'datum': y, **down}}

    def box(x, y, x2, y2, **mark):
        return {'transform': once, 'mark': {'type': 'rect', **mark},
                'encoding': {**place(x, y), 'x2': {'datum': x2}, 'y2': {'datum': y2}}}

    def text(x, y, encoding, **mark):
        return {'transform': once, 'mark': {'type': 'text', 'color': INK, 'fontSize': 11, **mark},
                'encoding': {**place(x, y), **encoding}}

    def detail(x, y, name, value):
        return [text(x, y, {'text': {'value': name}}, align='right'), text(x + 4, y, field(value), align='left', color=BLUE)]

    windows = vega((24, 22), summary, {
        'data': {'name': 'B'},
        'transform': [
            {'lookup': 'id', 'from': {'data': {'name': 'A'}, 'key': 'id', 'fields': [
                'unit', 'label', 'node', 'link', 'health', 'max_health', 'ty_change', 'ly_change', 'faults_ty', 'fault',
                'transit', 'home', 'power', 'battery_kwh', 'bus_temp_k', 'fuel_t', 'tick']}},
            {'joinaggregate': [{'op': 'max', 'field': 'day', 'as': 'last_day'}], 'groupby': ['id']}, *vehicle],
        # A wrapped facet titles each cell; the window draws its own caption, so blank the title and its space.
        'facet': {'field': 'unit', 'type': 'ordinal',
                  'header': {'title': None, 'labelExpr': "''", 'labelFontSize': 0, 'labelPadding': 0}},
        'columns': 3, 'spacing': 10,
        'spec': {'width': wide, 'height': tall, 'layer': [
            box(0, 0, wide, tall, color=face, stroke=GREY),
            box(0, 0, wide, 22, color=BLUE),
            text(wide / 2, 11, field('label'), color=white, fontSize=12, fontWeight='bold'),
            box(6, 28, wide - 6, 118, color=white, stroke=GREY),
            {'transform': once, 'mark': {'type': 'rule', 'color': GREY, 'strokeDash': [3, 3]},
             'encoding': {**place(wide / 2, 28), 'y2': {'datum': 118}}},
            text(10, 36, {'text': {'value': 'health, last year'}}, align='left', color=GREY, fontSize=9),
            text(wide / 2 + 4, 36, {'text': {'value': 'this year'}}, align='left', color=GREY, fontSize=9),
            {'transform': trace + [{'filter': 'datum.day_fault == 1'}], 'mark': {'type': 'rule', 'color': RED},
             'encoding': {'x': {'field': 'px', **right}, 'y': {'datum': 111, **down}, 'y2': {'datum': 118}}},
            {'transform': trace, 'mark': {'type': 'line', 'color': BLUE, 'strokeWidth': 1.5},
             'encoding': {'x': {'field': 'px', **right}, 'y': {'field': 'py', **down}}},
            box(6, 122, wide - 6, 144, color=white, stroke=GREY),
            {'transform': once, 'mark': {'type': 'point', 'filled': True, 'opacity': 1, 'size': 80},
             'encoding': {**place(18, 133), 'color': {'field': 'flag', 'type': 'nominal', 'scale': None}}},
            text(wide / 2, 133, field('status', 'status_colour'), fontSize=12),
            *detail(96, 160, 'Node:', 'node'), *detail(284, 160, 'Link:', 'link'),
            *detail(96, 177, 'Power:', 'power_now'), *detail(284, 177, 'Battery:', 'battery'),
            *detail(96, 194, 'Bus temperature:', 'bus'), *detail(284, 194, 'Fuel:', 'fuel'),
            *detail(96, 211, 'Reliability:', 'reliability'), *detail(284, 211, 'Faults this year:', 'faults'),
            *detail(96, 228, 'Health change:', 'trend'),
            text(8, 245, field('registry'), align='left', color=GREY, fontSize=9),
            text(wide - 8, 245, field('clock'), align='right', color=GREY, fontSize=9)]}}, container=False)
    windows['targets'].append(target(history, 'B'))

    return dashboard('sol-fleet', 'SOL fleet', [roster, windows], '10s')


if __name__ == '__main__':
    OUT.mkdir(exist_ok=True)
    for name, build in (('monitor', monitor), ('telemetry', mission_control), ('fleet', fleet)):
        (OUT / f'{name}.json').write_text(json.dumps(build(), indent=1) + '\n')
