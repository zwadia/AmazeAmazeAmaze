#!/bin/sh
# Synthesizes the quiet ambient pad used under the demo (no samples, no music).
# A-major-ish drone: four slow-breathing sines per channel, right channel detuned
# slightly for width, low-passed and given a short echo tail. Output: public/pad.m4a
set -e
cd "$(dirname "$0")/.."
L='0.09*sin(2*PI*110*t)*(0.6+0.4*sin(2*PI*0.07*t))+0.06*sin(2*PI*164.81*t)*(0.55+0.45*sin(2*PI*0.05*t+1))+0.05*sin(2*PI*220*t)*(0.5+0.5*sin(2*PI*0.09*t+2))+0.03*sin(2*PI*277.18*t)*(0.5+0.5*sin(2*PI*0.06*t+3))'
R='0.09*sin(2*PI*110.3*t)*(0.6+0.4*sin(2*PI*0.06*t+0.5))+0.06*sin(2*PI*165.1*t)*(0.55+0.45*sin(2*PI*0.045*t+2))+0.05*sin(2*PI*220.4*t)*(0.5+0.5*sin(2*PI*0.08*t+1))+0.03*sin(2*PI*277.6*t)*(0.5+0.5*sin(2*PI*0.055*t+4))'
ffmpeg -v error -y -f lavfi -i "aevalsrc=${L}|${R}:s=48000:d=90" \
  -af "lowpass=f=1200,aecho=0.8:0.6:180|360:0.25|0.15" \
  -c:a aac -b:a 96k public/pad.m4a
