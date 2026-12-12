import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import story from '../data/story.json';
import {EarthSvg, Heading, Safe, SceneWrap} from '../components';
import {C, FONT, SAFE, fadeUp, prog} from '../theme';

const PHASE0 = 40;
// Phases share the scene evenly; the last one keeps a little extra hold time.
let PHASE_LEN = 145;
const setPhaseLen = (dur: number) => {
  PHASE_LEN = Math.round((dur - PHASE0 - 10) / 4);
};
export const phaseStart = (i: number) => PHASE0 + i * PHASE_LEN;

// Diagram geometry (absolute frame coordinates)
const CX = 440;
const CY = 610;
const R_EARTH = 88;
const R_LEO = 166;
const R_MOON_ORBIT = 338;
const MOON_ANG = (-38 * Math.PI) / 180;
const MOON_X = CX + R_MOON_ORBIT * Math.cos(MOON_ANG);
const MOON_Y = CY + R_MOON_ORBIT * Math.sin(MOON_ANG);
const R_MOON = 30;
const deg = (d: number) => (d * Math.PI) / 180;

const pt = (r: number, a: number) => [CX + r * Math.cos(a), CY + r * Math.sin(a)] as const;
const quad = (t: number, a: readonly number[], c: readonly number[], b: readonly number[]) =>
  [0, 1].map((k) => (1 - t) ** 2 * a[k] + 2 * (1 - t) * t * c[k] + t ** 2 * b[k]);

const Diagram: React.FC = () => {
  const f = useCurrentFrame();
  const L = story.roadmap.diagramLabels;
  const base = prog(f, 4, 30);
  const p = [0, 1, 2, 3].map((i) => prog(f, phaseStart(i), 40));
  const active = Math.max(0, Math.min(3, Math.floor((f - PHASE0) / PHASE_LEN)));
  const dimIf = (i: number) => (f >= phaseStart(i) && active !== i ? 0.6 : 1);
  const draw = (i: number, delay: number, dur: number) => 1 - prog(f, phaseStart(i) + delay, dur);

  // Spaceport (Cornwall) marker: launch and landing site
  const pad = pt(R_EARTH, deg(-120));

  // Phase 1: ascent arc from the spaceport into low orbit (gravity-turn shape)
  const insA = deg(-80);
  const ins = pt(R_LEO, insA);
  const c1 = [ins[0] - 80 * -Math.sin(insA), ins[1] - 80 * Math.cos(insA)];
  const leoDotA = insA + Math.max(0, f - phaseStart(0) - 30) / 60;
  const [leoX, leoY] = pt(R_LEO, leoDotA);

  // Phase 2: reentry arc from the low-orbit ring down to the spaceport
  const reS = pt(R_LEO, deg(160));
  const reC = pt(R_LEO * 0.92, deg(205));
  const capT = Math.max(0, ((f - phaseStart(1) - 36) % 80) / 80);
  const [capX, capY] = quad(capT, reS, reC, pad);
  const capOn = f > phaseStart(1) + 36;
  const landPulse = capOn ? Math.max(0, 1 - Math.abs(capT - 0.98) * 6) : 0;

  // Phase 3: factory marker riding the low-orbit ring
  const facA = deg(10) + Math.max(0, f - phaseStart(2)) / 600;
  const [facX, facY] = pt(R_LEO, facA);

  // Phase 4: transfer from low orbit to the Moon
  const tS = pt(R_LEO, deg(-15));
  const tC = [CX + 268, CY - 70];
  const tE = [MOON_X - R_MOON * 0.72, MOON_Y + R_MOON * 0.72];

  const label = (txt: string, x: number, y: number, color: string) => (
    <text x={x} y={y} fill={color} opacity={0.92} fontFamily={FONT} fontSize={34} fontWeight={600} textAnchor="middle">
      {txt}
    </text>
  );

  return (
    <svg width={1920} height={1080} style={{position: 'absolute', left: 0, top: 0}}>
      <g opacity={base}>
        {/* Moon orbit */}
        <circle cx={CX} cy={CY} r={R_MOON_ORBIT} fill="none" stroke={C.faint} strokeWidth={1.5} strokeDasharray="3 9" />
        {/* Low-orbit ring */}
        <circle
          cx={CX}
          cy={CY}
          r={R_LEO}
          fill="none"
          stroke={p[0] > 0 ? C.accent : C.faint}
          strokeOpacity={p[0] > 0 ? 0.3 + 0.7 * p[0] * Math.max(dimIf(0), p[2] * dimIf(2)) : 1}
          strokeWidth={p[0] > 0 ? 3.5 : 1.5}
        />
        <EarthSvg cx={CX} cy={CY} r={R_EARTH} id="dia" />
        {/* Moon */}
        <circle cx={MOON_X} cy={MOON_Y} r={R_MOON} fill="#9AA3B2" />
        <circle cx={MOON_X - 9} cy={MOON_Y - 6} r={6} fill="#7D8696" />
        <circle cx={MOON_X + 10} cy={MOON_Y + 9} r={4.5} fill="#7D8696" />
        <circle cx={MOON_X + 6} cy={MOON_Y - 13} r={3} fill="#7D8696" />
        <circle
          cx={MOON_X}
          cy={MOON_Y}
          r={R_MOON + 10}
          fill="none"
          stroke={C.accent}
          strokeWidth={3}
          strokeDasharray="8 6"
          opacity={p[3] * dimIf(3)}
        />
        {label(L.moon, MOON_X, MOON_Y - R_MOON - 24, p[3] > 0 ? C.accent : C.muted)}
        {label(L.low, CX, CY + R_LEO + 46, p[0] > 0 ? C.accent : C.muted)}
      </g>

      {/* Phase 1: ascent */}
      <g opacity={p[0] > 0 ? dimIf(0) : 0}>
        <path
          d={`M ${pad[0]} ${pad[1]} Q ${c1[0]} ${c1[1]} ${ins[0]} ${ins[1]}`}
          pathLength={1}
          fill="none"
          stroke={C.accent}
          strokeWidth={3.5}
          strokeLinecap="round"
          strokeDasharray="1 1"
          strokeDashoffset={draw(0, 4, 30)}
        />
        <circle cx={leoX} cy={leoY} r={14} fill={C.accent} opacity={0.2 * prog(f, phaseStart(0) + 30, 10)} />
        <circle cx={leoX} cy={leoY} r={7} fill={C.accent} opacity={prog(f, phaseStart(0) + 30, 10)} />
      </g>
      <circle cx={pad[0]} cy={pad[1]} r={7} fill={C.accent} opacity={p[0]} />

      {/* Phase 2: reentry and landing at the spaceport */}
      <g opacity={p[1] * dimIf(1)}>
        <path
          d={`M ${reS[0]} ${reS[1]} Q ${reC[0]} ${reC[1]} ${pad[0]} ${pad[1]}`}
          pathLength={1}
          fill="none"
          stroke={C.accent}
          strokeWidth={3.5}
          strokeLinecap="round"
          strokeDasharray="1 1"
          strokeDashoffset={draw(1, 4, 32)}
        />
        <circle cx={pad[0]} cy={pad[1]} r={12 + 14 * landPulse} fill="none" stroke={C.accent} strokeWidth={2.5} opacity={0.35 + 0.5 * landPulse} />
        {capOn && (
          <>
            <circle cx={capX} cy={capY} r={11} fill={C.accent} opacity={0.25} />
            <circle cx={capX} cy={capY} r={6} fill={C.text} />
          </>
        )}
      </g>

      {/* Phase 3: factory on the low-orbit ring */}
      <g opacity={p[2] * dimIf(2)}>
        <circle cx={facX} cy={facY} r={30} fill={C.accent} opacity={0.14} />
        <g transform={`translate(${facX} ${facY}) rotate(${(facA * 180) / Math.PI + 90})`}>
          <rect x={-32} y={-5} width={64} height={10} rx={2} fill={C.accent} opacity={0.9} />
          <rect x={-12} y={-12} width={24} height={24} rx={4} fill={C.text} />
        </g>
      </g>

      {/* Phase 4: transfer to the Moon */}
      <g opacity={p[3] * dimIf(3)}>
        <path
          d={`M ${tS[0]} ${tS[1]} Q ${tC[0]} ${tC[1]} ${tE[0]} ${tE[1]}`}
          pathLength={1}
          fill="none"
          stroke={C.accent}
          strokeWidth={3}
          strokeLinecap="round"
          strokeDasharray="1 1"
          strokeDashoffset={draw(3, 4, 40)}
        />
        <rect x={tE[0] - 7} y={tE[1] - 7} width={14} height={14} rx={2} fill={C.accent} opacity={prog(f, phaseStart(3) + 40, 12)} />
      </g>
    </svg>
  );
};

const Tag: React.FC<{done: boolean; text: string}> = ({done, text}) => (
  <div
    style={{
      fontSize: 28,
      fontWeight: 800,
      letterSpacing: '0.12em',
      padding: '5px 14px 4px',
      borderRadius: 8,
      color: done ? '#1A1206' : C.accent,
      background: done ? C.accent : 'transparent',
      border: `2.5px ${done ? 'solid' : 'dashed'} ${C.accent}`,
      lineHeight: 1.1,
    }}
  >
    {text}
  </div>
);

export const Roadmap: React.FC<{dur: number}> = ({dur}) => {
  const f = useCurrentFrame();
  const s = story.roadmap;
  setPhaseLen(dur);
  const active = Math.max(0, Math.min(3, Math.floor((f - PHASE0) / PHASE_LEN)));
  return (
    <SceneWrap dur={dur}>
      <Diagram />
      <Safe>
        <Heading style={fadeUp(f, 0)}>{s.heading}</Heading>
      </Safe>
      <div
        style={{
          position: 'absolute',
          left: 772,
          right: SAFE,
          top: SAFE + 104,
          bottom: SAFE,
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'center',
          gap: 16,
        }}
      >
        {s.phases.map((ph, i) => {
          const st = phaseStart(i);
          const isActive = active === i && f >= st;
          const hl = interpolate(f, [st, st + 15, st + PHASE_LEN, st + PHASE_LEN + 15], [0, 1, 1, i === 3 ? 1 : 0], {
            extrapolateLeft: 'clamp',
            extrapolateRight: 'clamp',
          });
          return (
            <div
              key={i}
              style={{
                display: 'flex',
                gap: 20,
                padding: '14px 18px 16px 16px',
                borderRadius: 18,
                background: `rgba(255,181,71,${0.07 * hl})`,
                borderLeft: `5px solid rgba(255,181,71,${0.25 + 0.75 * hl})`,
                ...fadeUp(f, st, 24, 20),
              }}
            >
              <div
                style={{
                  width: 54,
                  height: 54,
                  borderRadius: 27,
                  flexShrink: 0,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  fontSize: 30,
                  fontWeight: 800,
                  color: ph.done ? '#1A1206' : C.accent,
                  background: ph.done ? C.accent : 'transparent',
                  border: `2.5px solid ${C.accent}`,
                  marginTop: 2,
                }}
              >
                {i + 1}
              </div>
              <div style={{flex: 1}}>
                <div style={{display: 'flex', alignItems: 'center', gap: 20}}>
                  <div style={{fontSize: 44, fontWeight: 700, lineHeight: 1.15}}>{ph.title}</div>
                  <Tag done={ph.done} text={ph.done ? s.doneTag : s.plannedTag} />
                </div>
                <div
                  style={{
                    fontSize: 34,
                    lineHeight: 1.28,
                    color: isActive ? C.text : C.body,
                    opacity: isActive ? 1 : 0.82,
                    marginTop: 6,
                  }}
                >
                  {ph.text}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </SceneWrap>
  );
};
