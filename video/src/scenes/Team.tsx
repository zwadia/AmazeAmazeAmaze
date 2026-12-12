import React from 'react';
import {useCurrentFrame} from 'remotion';
import story from '../data/story.json';
import team from '../data/team.json';
import {Heading, Safe, SceneWrap, initials} from '../components';
import {C, MONO, fadeUp} from '../theme';

type Member = {name: string; role: string; did?: string; background?: string; github?: string};

const clamp2: React.CSSProperties = {
  display: '-webkit-box',
  WebkitLineClamp: 2,
  WebkitBoxOrient: 'vertical',
  overflow: 'hidden',
};

// Long text anywhere on the team switches every card to a smaller type size with more lines,
// so text wraps instead of clipping and the cards stay consistent.
const isLong = (m: Member) => (m.did ?? '').trim().length > 80 || m.role.length > 40;

const Card: React.FC<{m: Member; start: number; long: boolean}> = ({m, start, long}) => {
  const f = useCurrentFrame();
  const did = (m.did ?? '').trim();
  const bg = (m.background ?? '').trim();
  const gh = (m.github ?? '').trim().replace(/^@/, '');
  const sparse = !did && !bg;
  const fs = long ? 28 : 34;
  const lines: React.CSSProperties = long ? {...clamp2, WebkitLineClamp: 5} : clamp2;
  return (
    <div
      style={{
        position: 'relative',
        background: C.panel,
        border: `1px solid ${C.line}`,
        borderRadius: 24,
        padding: '20px 34px',
        display: 'flex',
        alignItems: 'center',
        gap: 34,
        overflow: 'hidden',
        ...fadeUp(f, start, 30, 22),
      }}
    >
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: 0,
          bottom: 0,
          width: 6,
          background: C.accent,
        }}
      />
      <div
        style={{
          width: sparse ? 150 : 128,
          height: sparse ? 150 : 128,
          borderRadius: '50%',
          flexShrink: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: sparse ? 54 : 46,
          fontWeight: 800,
          letterSpacing: '0.02em',
          color: C.accent,
          background: C.accentSoft,
          border: `3px solid ${C.accent}`,
        }}
      >
        {initials(m.name)}
      </div>
      <div style={{flex: 1, minWidth: 0}}>
        <div
          style={{
            fontSize: sparse ? 60 : 48,
            fontWeight: 700,
            letterSpacing: '-0.02em',
            lineHeight: 1.1,
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
          }}
        >
          {m.name}
        </div>
        <div
          style={{
            fontSize: sparse ? 40 : fs,
            fontWeight: 600,
            color: C.accent,
            marginTop: 6,
            lineHeight: 1.25,
          }}
        >
          {m.role}
        </div>
        {did && (
          <div style={{fontSize: fs, color: C.text, lineHeight: 1.18, marginTop: 12, ...lines}}>
            {did}
          </div>
        )}
        {bg && (
          <div style={{fontSize: fs, color: C.muted, lineHeight: 1.18, marginTop: 8, ...clamp2}}>
            {bg}
          </div>
        )}
        {gh && (
          <div style={{fontSize: fs, fontFamily: MONO, fontWeight: 500, color: C.body, marginTop: 8}}>
            github.com/{gh}
          </div>
        )}
      </div>
    </div>
  );
};

export const Team: React.FC<{dur: number}> = ({dur}) => {
  const f = useCurrentFrame();
  const members = team as Member[];
  const cols = members.length <= 4 ? 2 : 3;
  const long = members.some(isLong);
  return (
    <SceneWrap dur={dur}>
      <Safe style={{display: 'flex', flexDirection: 'column'}}>
        <Heading style={{...fadeUp(f, 0), fontSize: 60}}>{story.team.heading}</Heading>
        <div
          style={{
            flex: 1,
            minHeight: 0,
            marginTop: 24,
            display: 'grid',
            gridTemplateColumns: `repeat(${cols}, 1fr)`,
            gridTemplateRows: `repeat(${Math.ceil(members.length / cols)}, minmax(0, 1fr))`,
            gap: 24,
          }}
        >
          {members.map((m, i) => (
            <Card key={i} m={m} start={10 + i * 10} long={long} />
          ))}
        </div>
      </Safe>
    </SceneWrap>
  );
};
