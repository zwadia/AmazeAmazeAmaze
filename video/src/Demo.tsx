import React from 'react';
import {AbsoluteFill, Sequence} from 'remotion';
import story from './data/story.json';
import {Starfield} from './components';
import {FPS} from './theme';
import {Title} from './scenes/Title';
import {Arena} from './scenes/Arena';
import {Built} from './scenes/Built';
import {Roadmap} from './scenes/Roadmap';
import {Team} from './scenes/Team';
import {Close} from './scenes/Close';

const scenes = [
  {key: 'title', C: Title, sec: story.title.durationSec},
  {key: 'arena', C: Arena, sec: story.arena.durationSec},
  {key: 'built', C: Built, sec: story.built.durationSec},
  {key: 'roadmap', C: Roadmap, sec: story.roadmap.durationSec},
  {key: 'team', C: Team, sec: story.team.durationSec},
  {key: 'close', C: Close, sec: story.close.durationSec},
].map((s) => ({...s, dur: Math.round(s.sec * FPS)}));

export const totalFrames = scenes.reduce((a, s) => a + s.dur, 0);

export const Demo: React.FC = () => {
  let from = 0;
  return (
    <AbsoluteFill style={{backgroundColor: '#05070E'}}>
      <Starfield />
      {scenes.map((s) => {
        const el = (
          <Sequence key={s.key} from={from} durationInFrames={s.dur} name={s.key}>
            <s.C dur={s.dur} />
          </Sequence>
        );
        from += s.dur;
        return el;
      })}
    </AbsoluteFill>
  );
};
