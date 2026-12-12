import React from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import story from '../data/story.json';
import {EarthSvg, SceneWrap} from '../components';
import {C, H, W, fadeIn, fadeUp, prog} from '../theme';

// Earth limb along the bottom with an orbit and a payload dot. Shared by title and close.
export const EarthLimb: React.FC<{start?: number}> = ({start = 0}) => {
  const f = useCurrentFrame();
  const cx = W / 2;
  const r = 1500;
  const cy = H + r - 230;
  const rise = prog(f, start, 40);
  const orx = 1250;
  const ory = 210;
  const ocy = H - 150;
  const t = (f - start) / 210;
  const ang = Math.PI * 1.05 + t * Math.PI * 2;
  const px = cx + orx * Math.cos(ang);
  const py = ocy + ory * Math.sin(ang);
  const front = Math.sin(ang) > 0;
  return (
    <AbsoluteFill style={{transform: `translateY(${(1 - rise) * 60}px)`, opacity: rise}}>
      <svg width={W} height={H}>
        <ellipse
          cx={cx}
          cy={ocy}
          rx={orx}
          ry={ory}
          fill="none"
          stroke={C.accent}
          strokeOpacity={0.35}
          strokeWidth={2}
          strokeDasharray="2 10"
          strokeLinecap="round"
        />
        {!front && <circle cx={px} cy={py} r={6} fill={C.accent} opacity={0.6} />}
        <EarthSvg cx={cx} cy={cy} r={r} id="limb" atmo={1.07} gridOpacity={0.14} />
        {front && (
          <>
            <circle cx={px} cy={py} r={16} fill={C.accent} opacity={0.18} />
            <circle cx={px} cy={py} r={7} fill={C.accent} />
          </>
        )}
      </svg>
    </AbsoluteFill>
  );
};

export const Title: React.FC<{dur: number}> = ({dur}) => {
  const f = useCurrentFrame();
  const s = story.title;
  return (
    <SceneWrap dur={dur} fadeInFrames={8}>
      <EarthLimb />
      <AbsoluteFill
        style={{
          alignItems: 'center',
          justifyContent: 'center',
          textAlign: 'center',
          paddingBottom: 220,
        }}
      >
        <div
          style={{
            fontSize: 132,
            fontWeight: 800,
            letterSpacing: '-0.035em',
            lineHeight: 1,
            ...fadeUp(f, 4, 30, 24),
          }}
        >
          {s.name}
        </div>
        <div
          style={{
            width: 120,
            height: 5,
            borderRadius: 3,
            background: C.accent,
            margin: '40px 0 36px',
            transform: `scaleX(${prog(f, 14, 24)})`,
          }}
        />
        <div style={{fontSize: 52, fontWeight: 500, color: C.body, ...fadeUp(f, 16, 20)}}>
          {s.tagline}
        </div>
        <div
          style={{
            fontSize: 34,
            fontWeight: 500,
            color: C.muted,
            marginTop: 44,
            ...fadeIn(f, 24),
          }}
        >
          {s.small}
        </div>
      </AbsoluteFill>
    </SceneWrap>
  );
};
