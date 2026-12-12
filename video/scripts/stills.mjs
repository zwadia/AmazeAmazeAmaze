// Extracts review stills from the rendered MP4 into ../demo/stills.
// Times are in seconds and follow the scene durations in src/data/story.json.
import {execFileSync} from 'node:child_process';
import {mkdirSync, readFileSync} from 'node:fs';

const story = JSON.parse(readFileSync(new URL('../src/data/story.json', import.meta.url)));
const order = ['title', 'arena', 'built', 'roadmap', 'team', 'close'];
const starts = {};
let t = 0;
for (const k of order) {
  starts[k] = t;
  t += story[k].durationSec;
}
const d = (k) => story[k].durationSec;
const shots = [
  ['01-title', starts.title + d('title') * 0.75],
  ['02-arena', starts.arena + d('arena') - 0.8],
  ['03-built-items', starts.built + 4.0],
  ['04-built-panel', starts.built + d('built') - 0.8],
  ['05-roadmap-reentry', starts.roadmap + 8.5],
  ['06-roadmap-scale', starts.roadmap + d('roadmap') - 1.0],
  ['07-team', starts.team + d('team') - 2.0],
  ['08-close', starts.close + d('close') * 0.62],
];
const out = new URL('../../demo/stills/', import.meta.url).pathname;
const mp4 = new URL('../../demo/amazeamazeamaze-demo.mp4', import.meta.url).pathname;
mkdirSync(out, {recursive: true});
for (const [name, sec] of shots) {
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-ss', sec.toFixed(3), '-i', mp4, '-frames:v', '1', `${out}${name}.png`]);
  console.log(`${name}.png  @ ${sec.toFixed(2)} s`);
}
