import React from 'react';
import {Composition} from 'remotion';
import {Demo, totalFrames} from './Demo';
import {FPS, H, W} from './theme';

export const Root: React.FC = () => (
  <Composition
    id="Demo"
    component={Demo}
    durationInFrames={totalFrames}
    fps={FPS}
    width={W}
    height={H}
  />
);
