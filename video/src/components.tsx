import React, {useMemo} from 'react';
import {AbsoluteFill, interpolate, random, useCurrentFrame} from 'remotion';
import {C, FONT, H, SAFE, W} from './theme';

export const SceneWrap: React.FC<{
  dur: number;
  fadeInFrames?: number;
  fadeOutFrames?: number;
  children: React.ReactNode;
}> = ({dur, fadeInFrames = 12, fadeOutFrames = 12, children}) => {
  const f = useCurrentFrame();
  const o = interpolate(
    f,
    [0, fadeInFrames, dur - fadeOutFrames, dur],
    [0, 1, 1, 0],
    {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'},
  );
  return (
    <AbsoluteFill style={{opacity: o, fontFamily: FONT, color: C.text}}>
      {children}
    </AbsoluteFill>
  );
};

// Content box inside the 96 px safe margins.
export const Safe: React.FC<{children: React.ReactNode; style?: React.CSSProperties}> = ({
  children,
  style,
}) => (
  <div
    style={{
      position: 'absolute',
      left: SAFE,
      top: SAFE,
      width: W - SAFE * 2,
      height: H - SAFE * 2,
      ...style,
    }}
  >
    {children}
  </div>
);

export const Starfield: React.FC = () => {
  const f = useCurrentFrame();
  const stars = useMemo(
    () =>
      new Array(320).fill(0).map((_, i) => ({
        x: random(`x${i}`) * W,
        y: random(`y${i}`) * H,
        r: 0.5 + Math.pow(random(`r${i}`), 3) * 1.9,
        o: 0.25 + random(`o${i}`) * 0.6,
        depth: 0.2 + random(`d${i}`) * 0.8,
        tw: random(`t${i}`) * Math.PI * 2,
      })),
    [],
  );
  return (
    <AbsoluteFill>
      <AbsoluteFill
        style={{
          background: `radial-gradient(ellipse at 30% 20%, ${C.bg2} 0%, ${C.bg} 70%)`,
        }}
      />
      <svg width={W} height={H} style={{position: 'absolute'}}>
        {stars.map((s, i) => {
          const x = (((s.x - f * 0.12 * s.depth) % W) + W) % W;
          const o = s.o * (0.8 + 0.2 * Math.sin(f / 22 + s.tw));
          return <circle key={i} cx={x} cy={s.y} r={s.r} fill="#FFFFFF" opacity={o} />;
        })}
      </svg>
      <AbsoluteFill
        style={{
          background:
            'radial-gradient(ellipse at center, rgba(0,0,0,0) 55%, rgba(0,0,0,0.55) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

// SVG Earth drawn at (cx, cy) with radius r. Put inside an <svg>.
export const EarthSvg: React.FC<{
  cx: number;
  cy: number;
  r: number;
  id: string;
  atmo?: number;
  gridOpacity?: number;
}> = ({cx, cy, r, id, atmo = 1.22, gridOpacity = 0.22}) => {
  const sw = Math.min(2.5, Math.max(1, r / 90));
  const a0 = (1 / atmo) * 100;
  const lats = [-60, -30, 0, 30, 60];
  return (
    <g>
      <defs>
        <radialGradient id={`${id}-fill`} cx="35%" cy="30%" r="75%">
          <stop offset="0%" stopColor="#5C9BEA" />
          <stop offset="45%" stopColor={C.earthA} />
          <stop offset="100%" stopColor={C.earthB} />
        </radialGradient>
        <radialGradient id={`${id}-atmo`} cx="50%" cy="50%" r="50%">
          <stop offset={`${a0 - 2}%`} stopColor={C.atmo} stopOpacity={0.0} />
          <stop offset={`${a0 + (100 - a0) * 0.35}%`} stopColor={C.atmo} stopOpacity={0.35} />
          <stop offset="100%" stopColor={C.atmo} stopOpacity={0} />
        </radialGradient>
        <linearGradient id={`${id}-night`} x1="0" y1="0" x2="1" y2="0.35">
          <stop offset="45%" stopColor="#000" stopOpacity={0} />
          <stop offset="100%" stopColor="#000" stopOpacity={0.6} />
        </linearGradient>
        <clipPath id={`${id}-clip`}>
          <circle cx={cx} cy={cy} r={r} />
        </clipPath>
      </defs>
      <circle cx={cx} cy={cy} r={r * atmo} fill={`url(#${id}-atmo)`} />
      <circle cx={cx} cy={cy} r={r} fill={`url(#${id}-fill)`} />
      <g clipPath={`url(#${id}-clip)`} opacity={gridOpacity}>
        {lats.map((lat) => {
          const y = cy + r * Math.sin((lat * Math.PI) / 180);
          const rx = r * Math.cos((lat * Math.PI) / 180);
          return (
            <ellipse
              key={lat}
              cx={cx}
              cy={y}
              rx={rx}
              ry={rx * 0.12}
              fill="none"
              stroke="#CFE3FF"
              strokeWidth={sw}
            />
          );
        })}
        {[0.35, 0.7].map((k) => (
          <ellipse
            key={k}
            cx={cx}
            cy={cy}
            rx={r * k}
            ry={r}
            fill="none"
            stroke="#CFE3FF"
            strokeWidth={sw}
          />
        ))}
      </g>
      <circle cx={cx} cy={cy} r={r} fill={`url(#${id}-night)`} />
    </g>
  );
};

export const Heading: React.FC<{children: React.ReactNode; style?: React.CSSProperties}> = ({
  children,
  style,
}) => (
  <div
    style={{
      fontSize: 66,
      fontWeight: 700,
      letterSpacing: '-0.02em',
      lineHeight: 1.1,
      color: C.text,
      ...style,
    }}
  >
    {children}
  </div>
);

export const initials = (name: string) => {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
};
