#!/usr/bin/env bash
# Makes three clips at different tempos, mixes them, checks A/V lengths.
set -e
cd "$(dirname "$0")"; PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
d=$(mktemp -d); mkdir "$d/in"
for b in 120 124 128; do
  ffmpeg -v error -f lavfi -i testsrc2=s=640x360:r=25:d=50 -f lavfi \
   -i "aevalsrc='sin(2*PI*80*t)*exp(-30*mod(t,60/$b))':d=50" -shortest -pix_fmt yuv420p "$d/in/clip$b.mp4"
done
$PY engine.py "$d/in" -o "$d/mix.mp4" --height 480 --dj "Test DJ"
ffprobe -v error -show_entries stream=codec_name,duration -of csv=p=0 "$d/mix.mp4"
ffmpeg -v error -i "$d/mix.mp4" -f null - && echo "DECODE OK: $d/mix.mp4"
