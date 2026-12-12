import React from 'react';
import {useCurrentFrame} from 'remotion';
import story from '../data/story.json';
import {Heading, Safe, SceneWrap} from '../components';
import {C, fadeIn, fadeUp, prog} from '../theme';

const fmt = (n: number) => Math.round(n).toLocaleString('en-US');

const Spark: React.FC<{from: number; to: number; start: number}> = ({from, to, start}) => {
  const f = useCurrentFrame();
  const w = 300;
  const h = 110;
  const lo = 100;
  const hi = 500;
  const y = (v: number) => 10 + (1 - (v - lo) / (hi - lo)) * (h - 20);
  const p = prog(f, start, 40);
  const x1 = 10;
  const x2 = w - 10;
  const len = Math.hypot(x2 - x1, y(to) - y(from));
  return (
    <svg width={w} height={h}>
      <line x1={x1} y1={h - 4} x2={x2} y2={h - 4} stroke={C.line} strokeWidth={2} />
      <line
        x1={x1}
        y1={y(from)}
        x2={x2}
        y2={y(to)}
        stroke={C.accent}
        strokeWidth={4}
        strokeLinecap="round"
        strokeDasharray={len}
        strokeDashoffset={len * (1 - p)}
      />
      <circle cx={x1} cy={y(from)} r={7} fill={C.accent} />
      <circle cx={x2} cy={y(to)} r={7} fill={C.accent} opacity={p > 0.98 ? 1 : 0} />
    </svg>
  );
};

export const Arena: React.FC<{dur: number}> = ({dur}) => {
  const f = useCurrentFrame();
  const s = story.arena;
  const statStart = 14;
  const marketStart = 64;
  const debrisStart = 104;
  return (
    <SceneWrap dur={dur}>
      <Safe>
        <Heading style={fadeUp(f, 0)}>{s.heading}</Heading>
        <div style={{display: 'flex', gap: 56, marginTop: 60}}>
          {s.stats.map((st, i) => {
            const st0 = statStart + i * 10;
            const p = prog(f, st0, 50);
            return (
              <div
                key={i}
                style={{
                  flex: [0.62, 1.05, 1.1][i] ?? 1,
                  borderTop: `3px solid ${C.accent}`,
                  paddingTop: 24,
                  ...fadeUp(f, st0, 20),
                }}
              >
                <div
                  style={{
                    fontSize: 96,
                    fontWeight: 800,
                    letterSpacing: '-0.03em',
                    lineHeight: 1,
                    color: C.accent,
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  {st.prefix}
                  {fmt(st.value * p)}
                </div>
                <div style={{fontSize: 38, fontWeight: 500, color: C.body, marginTop: 14}}>
                  {st.label}
                </div>
              </div>
            );
          })}
        </div>
        <div style={{marginTop: 80, ...fadeUp(f, marketStart)}}>
          <div style={{fontSize: 46, fontWeight: 700}}>{s.marketsHeading}</div>
          <div style={{display: 'flex', gap: 40, marginTop: 24}}>
            {s.markets.map((m, i) => (
              <div
                key={i}
                style={{
                  flex: 1,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  background: C.panel,
                  border: `1px solid ${C.line}`,
                  borderRadius: 18,
                  padding: '22px 30px',
                  ...fadeUp(f, marketStart + 8 + i * 12, 18),
                }}
              >
                <div>
                  <div style={{fontSize: 38, fontWeight: 700}}>{m.name}</div>
                  <div style={{fontSize: 36, fontWeight: 500, color: C.body, marginTop: 8}}>
                    {m.text}
                  </div>
                </div>
                <Spark from={m.from} to={m.to} start={marketStart + 16 + i * 12} />
              </div>
            ))}
          </div>
        </div>
        <div
          style={{
            marginTop: 70,
            display: 'flex',
            alignItems: 'center',
            gap: 22,
            fontSize: 34,
            fontWeight: 500,
            color: C.body,
            ...fadeIn(f, debrisStart),
          }}
        >
          <div
            style={{
              width: 14,
              height: 14,
              borderRadius: 7,
              background: C.accent,
              flexShrink: 0,
            }}
          />
          <div>{s.debris}</div>
        </div>
      </Safe>
    </SceneWrap>
  );
};
