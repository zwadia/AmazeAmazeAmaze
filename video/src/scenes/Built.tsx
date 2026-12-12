import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import story from '../data/story.json';
import {Heading, Safe, SceneWrap} from '../components';
import {C, ease, fadeUp, prog} from '../theme';

const ROW = 100;
const LIST_TOP = 150;

const Check: React.FC<{p: number}> = ({p}) => (
  <svg width={48} height={48} viewBox="0 0 48 48" style={{flexShrink: 0}}>
    <circle cx={24} cy={24} r={22} fill={C.accentSoft} stroke={C.accent} strokeWidth={2.5} />
    <path
      d="M14 25 L21 32 L35 17"
      fill="none"
      stroke={C.accent}
      strokeWidth={4}
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeDasharray={34}
      strokeDashoffset={34 * (1 - p)}
    />
  </svg>
);

export const Built: React.FC<{dur: number}> = ({dur}) => {
  const f = useCurrentFrame();
  const s = story.built;
  const itemStart = (i: number) => 18 + i * 26;
  const stampAt = itemStart(s.stamp.nearItem) + 22;
  const stampP = interpolate(f, [stampAt, stampAt + 12], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: ease,
  });
  const panelStart = 166;
  const panel = s.panel;
  const dots = panel[1].dots ?? 100;
  return (
    <SceneWrap dur={dur}>
      <Safe>
        <Heading style={fadeUp(f, 0)}>{s.heading}</Heading>
        {/* Left column: items */}
        <div style={{position: 'absolute', left: 0, top: LIST_TOP, width: 1180}}>
          {s.items.map((it, i) => (
            <div
              key={i}
              style={{
                height: ROW,
                display: 'flex',
                alignItems: 'center',
                gap: 26,
                fontSize: 38,
                fontWeight: 500,
                color: C.text,
                ...fadeUp(f, itemStart(i), 0, 16),
                transform: `translateX(${(1 - prog(f, itemStart(i), 18)) * -30}px)`,
              }}
            >
              <Check p={prog(f, itemStart(i) + 6, 14)} />
              <div>{it}</div>
            </div>
          ))}
          {/* Stamp near the orbit item */}
          <div
            style={{
              position: 'absolute',
              left: 810,
              top: s.stamp.nearItem * ROW + ROW / 2,
              transform: `translateY(-50%) rotate(-5deg) scale(${1.5 - 0.5 * stampP})`,
              opacity: stampP,
              border: `4px solid ${C.accent}`,
              borderRadius: 14,
              padding: '10px 24px 12px',
              background: 'rgba(5,7,14,0.88)',
              textAlign: 'center',
              boxShadow: `0 0 40px rgba(255,181,71,${0.25 * stampP})`,
            }}
          >
            <div
              style={{
                fontSize: 46,
                fontWeight: 800,
                letterSpacing: '0.14em',
                color: C.accent,
                lineHeight: 1.1,
              }}
            >
              {s.stamp.line1}
            </div>
            <div style={{fontSize: 34, fontWeight: 600, color: C.text, marginTop: 2, whiteSpace: 'nowrap'}}>
              {s.stamp.line2}
            </div>
          </div>
        </div>
        {/* Right panel */}
        <div
          style={{
            position: 'absolute',
            right: 0,
            top: LIST_TOP + 10,
            width: 500,
            background: C.panel,
            border: `1px solid ${C.line}`,
            borderRadius: 22,
            padding: '30px 34px 34px',
            ...fadeUp(f, panelStart, 30, 22),
          }}
        >
          <div style={{fontSize: 88, fontWeight: 800, color: C.accent, lineHeight: 1, letterSpacing: '-0.03em'}}>
            {panel[0].figure}
          </div>
          <div style={{fontSize: 34, color: C.body, lineHeight: 1.3, marginTop: 14}}>
            {panel[0].caption}
          </div>
          <div style={{height: 1, background: C.line, margin: '30px 0'}} />
          <div style={{fontSize: 72, fontWeight: 800, color: C.text, letterSpacing: '-0.02em', lineHeight: 1, whiteSpace: 'nowrap'}}>
            {panel[1].figure}
          </div>
          <div style={{marginTop: 18}}>
            <svg width={420} height={105}>
              {new Array(dots).fill(0).map((_, i) => {
                const col = i % 20;
                const row = Math.floor(i / 20);
                const lit = prog(f, panelStart + 24 + i * 0.45, 8);
                return (
                  <circle
                    key={i}
                    cx={10 + col * 21}
                    cy={10 + row * 21}
                    r={6.5}
                    fill={lit > 0.5 ? C.accent : 'rgba(167,178,198,0.25)'}
                    opacity={0.35 + 0.65 * lit}
                  />
                );
              })}
            </svg>
          </div>
          <div style={{fontSize: 34, color: C.body, lineHeight: 1.3, marginTop: 10}}>
            {panel[1].caption}
          </div>
        </div>
      </Safe>
    </SceneWrap>
  );
};
