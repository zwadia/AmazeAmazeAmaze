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
const R_EARTH = 64;
const R_LEO = 118;
const R_GEO = 232;
const R_MOON_ORBIT = 338;
const MOON_ANG = (-38 * Math.PI) / 180;
const MOON_X = CX + R_MOON_ORBIT * Math.cos(MOON_ANG);
const MOON_Y = CY + R_MOON_ORBIT * Math.sin(MOON_ANG);
const R_MOON = 30;

const pt = (r: number, a: number) => [CX + r * Math.cos(a), CY + r * Math.sin(a)] as const;

const Diagram: React.FC = () => {
  const f = useCurrentFrame();
  const L = story.roadmap.diagramLabels;
  const base = prog(f, 4, 30);
  const p = [0, 1, 2, 3].map((i) => prog(f, phaseStart(i), 40));
  const active = Math.max(0, Math.min(3, Math.floor((f - PHASE0) / PHASE_LEN)));
  const dimIf = (i: number) => (f >= phaseStart(i) && active !== i ? 0.6 : 1);

  // Phase 1: ascent arc from the spaceport to low orbit
  const padA = (-120 * Math.PI) / 180;
  const insA = (-80 * Math.PI) / 180;
  const [padX, padY] = pt(R_EARTH, padA);
  const [insX, insY] = pt(R_LEO, insA);
  // Control point behind the insertion point along the orbit tangent: a gravity-turn shape.
  const c1x = insX - 70 * -Math.sin(insA);
  const c1y = insY - 70 * Math.cos(insA);
  const ascentLen = 170;
  const leoDotA = insA + Math.max(0, f - phaseStart(0) - 30) / 55;
  const [leoX, leoY] = pt(R_LEO, leoDotA);

  // Phase 2: four power satellites in GEO beaming to Earth
  const geoRot = (f - phaseStart(1)) / 400;
  const geoSats = [0, 1, 2, 3].map((k) => pt(R_GEO, geoRot + (k * Math.PI) / 2 + 0.6));
  const pulse = 0.55 + 0.45 * Math.sin(f / 7);

  // Phase 3: factory on low orbit with a return arc to Earth
  const facA = (2 * Math.PI) / 180 + (f - phaseStart(2)) / 600;
  const [facX, facY] = pt(R_LEO, facA);
  const [retX, retY] = pt(R_EARTH, facA + 0.55);
  const [rcx, rcy] = pt(R_LEO * 0.95, facA + 0.45);
  const capT = ((f - phaseStart(2) - 30) % 70) / 70;
  const capX = (1 - capT) ** 2 * facX + 2 * (1 - capT) * capT * rcx + capT ** 2 * retX;
  const capY = (1 - capT) ** 2 * facY + 2 * (1 - capT) * capT * rcy + capT ** 2 * retY;

  // Phase 4: transfer to the Moon
  const [tStartX, tStartY] = pt(R_LEO, (150 * Math.PI) / 180);
  const tcx = CX - 120;
  const tcy = CY - 420;
  const transferLen = 640;

  const ringLabel = (txt: string, x: number, y: number, op: number, color: string) => (
    <text
      x={x}
      y={y}
      fill={color}
      opacity={op}
      fontFamily={FONT}
      fontSize={34}
      fontWeight={600}
      textAnchor="middle"
    >
      {txt}
    </text>
  );

  return (
    <svg width={1920} height={1080} style={{position: 'absolute', left: 0, top: 0}}>
      <g opacity={base}>
        {/* Moon orbit */}
        <circle cx={CX} cy={CY} r={R_MOON_ORBIT} fill="none" stroke={C.faint} strokeWidth={1.5} strokeDasharray="3 9" />
        {/* GEO ring */}
        <circle
          cx={CX}
          cy={CY}
          r={R_GEO}
          fill="none"
          stroke={p[1] > 0 ? C.accent : C.faint}
          strokeOpacity={p[1] > 0 ? 0.3 + 0.6 * p[1] * dimIf(1) : 1}
          strokeWidth={p[1] > 0 ? 3 : 1.5}
          strokeDasharray="10 8"
        />
        {/* LEO ring */}
        <circle
          cx={CX}
          cy={CY}
          r={R_LEO}
          fill="none"
          stroke={p[0] > 0 ? C.accent : C.faint}
          strokeOpacity={p[0] > 0 ? 0.3 + 0.7 * p[0] * dimIf(0) : 1}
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
        {ringLabel(L.moon, MOON_X, MOON_Y + R_MOON + 50, 0.9, p[3] > 0 ? C.accent : C.muted)}
        {ringLabel(L.geo, CX, CY + R_GEO + 46, 0.9, p[1] > 0 ? C.accent : C.muted)}
        {ringLabel(L.low, CX, CY + R_LEO + 44, 0.9, p[0] > 0 ? C.accent : C.muted)}
      </g>

      {/* Phase 1 */}
      <g opacity={p[0] > 0 ? dimIf(0) : 0}>
        <path
          d={`M ${padX} ${padY} Q ${c1x} ${c1y} ${insX} ${insY}`}
          fill="none"
          stroke={C.accent}
          strokeWidth={3.5}
          strokeLinecap="round"
          strokeDasharray={ascentLen}
          strokeDashoffset={ascentLen * (1 - prog(f, phaseStart(0) + 4, 30))}
        />
        <circle cx={padX} cy={padY} r={7} fill={C.accent} opacity={p[0]} />
        <circle cx={leoX} cy={leoY} r={14} fill={C.accent} opacity={0.2 * prog(f, phaseStart(0) + 30, 10)} />
        <circle cx={leoX} cy={leoY} r={7} fill={C.accent} opacity={prog(f, phaseStart(0) + 30, 10)} />
      </g>

      {/* Phase 2 */}
      <g opacity={p[1] * dimIf(1)}>
        {geoSats.map(([sx, sy], k) => {
          const ex = CX + (sx - CX) * (R_EARTH / R_GEO) * 1.05;
          const ey = CY + (sy - CY) * (R_EARTH / R_GEO) * 1.05;
          return (
            <g key={k}>
              <line x1={sx} y1={sy} x2={ex} y2={ey} stroke={C.accent} strokeWidth={6} strokeOpacity={0.12 + 0.18 * pulse} strokeLinecap="round" />
              <line x1={sx} y1={sy} x2={ex} y2={ey} stroke={C.accent} strokeWidth={1.5} strokeOpacity={0.5 + 0.4 * pulse} strokeDasharray="4 6" />
              <rect x={sx - 14} y={sy - 4} width={28} height={8} rx={2} fill={C.accent} />
              <rect x={sx - 5} y={sy - 7} width={10} height={14} rx={2} fill={C.text} />
            </g>
          );
        })}
      </g>

      {/* Phase 3 */}
      <g opacity={p[2] * dimIf(2)}>
        <path
          d={`M ${facX} ${facY} Q ${rcx} ${rcy} ${retX} ${retY}`}
          fill="none"
          stroke={C.accent}
          strokeWidth={2}
          strokeDasharray="4 6"
          strokeOpacity={0.8}
        />
        <circle cx={capX} cy={capY} r={5} fill={C.text} opacity={f > phaseStart(2) + 30 ? 1 : 0} />
        <g transform={`translate(${facX} ${facY}) rotate(${(facA * 180) / Math.PI + 90})`}>
          <rect x={-30} y={-5} width={60} height={10} rx={2} fill={C.accent} opacity={0.85} />
          <rect x={-11} y={-11} width={22} height={22} rx={4} fill={C.text} />
        </g>
      </g>

      {/* Phase 4 */}
      <g opacity={p[3] * dimIf(3)}>
        <path
          d={`M ${tStartX} ${tStartY} Q ${tcx} ${tcy} ${MOON_X - R_MOON - 4} ${MOON_Y}`}
          fill="none"
          stroke={C.accent}
          strokeWidth={3}
          strokeLinecap="round"
          strokeDasharray={transferLen}
          strokeDashoffset={transferLen * (1 - prog(f, phaseStart(3) + 4, 50))}
        />
        <rect x={MOON_X - 6} y={MOON_Y - R_MOON - 14} width={12} height={12} rx={2} fill={C.accent} opacity={prog(f, phaseStart(3) + 50, 12)} />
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
          left: 790,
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
                gap: 22,
                padding: '14px 20px 16px 18px',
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
