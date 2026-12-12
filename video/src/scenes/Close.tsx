import React from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import story from '../data/story.json';
import {SceneWrap} from '../components';
import {C, MONO, fadeIn, fadeUp, prog} from '../theme';
import {EarthLimb} from './Title';

export const Close: React.FC<{dur: number}> = ({dur}) => {
  const f = useCurrentFrame();
  const s = story.close;
  return (
    <SceneWrap dur={dur} fadeOutFrames={18}>
      <EarthLimb />
      <AbsoluteFill
        style={{
          alignItems: 'center',
          justifyContent: 'center',
          textAlign: 'center',
          paddingBottom: 220,
          paddingLeft: 140,
          paddingRight: 140,
        }}
      >
        <div
          style={{
            fontSize: 62,
            fontWeight: 600,
            lineHeight: 1.2,
            letterSpacing: '-0.015em',
            maxWidth: 1400,
            ...fadeUp(f, 4, 24, 24),
          }}
        >
          {s.line}
        </div>
        <div
          style={{
            width: 120,
            height: 5,
            borderRadius: 3,
            background: C.accent,
            margin: '44px 0 40px',
            transform: `scaleX(${prog(f, 12, 22)})`,
          }}
        />
        <div style={{fontSize: 42, fontFamily: MONO, fontWeight: 500, color: C.accent, ...fadeIn(f, 14)}}>
          {s.url}
        </div>
        <div
          style={{
            fontSize: 54,
            fontWeight: 800,
            letterSpacing: '-0.03em',
            marginTop: 30,
            ...fadeIn(f, 22),
          }}
        >
          {s.name}
        </div>
      </AbsoluteFill>
    </SceneWrap>
  );
};
