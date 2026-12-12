import {loadFont as loadInter} from '@remotion/google-fonts/Inter';
import {loadFont as loadMono} from '@remotion/google-fonts/JetBrainsMono';
import {Easing, interpolate} from 'remotion';

const inter = loadInter('normal', {
  weights: ['400', '500', '600', '700', '800'],
  subsets: ['latin', 'latin-ext'],
});
const mono = loadMono('normal', {weights: ['500', '700'], subsets: ['latin']});

const systemSans =
  '-apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif';

export const FONT = `${inter.fontFamily}, ${systemSans}`;
export const MONO = `${mono.fontFamily}, ui-monospace, Menlo, monospace`;

export const C = {
  bg: '#05070E',
  bg2: '#0A1022',
  text: '#F4F6FA',
  body: '#D6DDEA',
  muted: '#A7B2C6',
  faint: 'rgba(167,178,198,0.28)',
  line: 'rgba(214,221,234,0.16)',
  panel: 'rgba(16,24,44,0.72)',
  accent: '#FFB547',
  accentSoft: 'rgba(255,181,71,0.16)',
  earthA: '#3A7BD5',
  earthB: '#0B2347',
  atmo: '#7FB8FF',
};

export const FPS = 30;
export const W = 1920;
export const H = 1080;
export const SAFE = 96;

export const ease = Easing.bezier(0.22, 1, 0.36, 1);

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

export const prog = (frame: number, start: number, dur = 18) =>
  interpolate(frame, [start, start + dur], [0, 1], {...clamp, easing: ease});

export const fadeUp = (frame: number, start: number, dist = 26, dur = 20) => {
  const p = prog(frame, start, dur);
  return {opacity: p, transform: `translateY(${(1 - p) * dist}px)`};
};

export const fadeIn = (frame: number, start: number, dur = 20) => ({
  opacity: prog(frame, start, dur),
});
