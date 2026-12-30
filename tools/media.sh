#!/bin/sh
# The recorded clips (tools/media.mjs) as the files the front page uses:
# an MP4 to watch and a small GIF that plays by itself on GitHub.
#   sh tools/media.sh <dir with the .webm clips> media
set -e
IN=$1; OUT=${2:-media}
mkdir -p "$OUT"
for f in "$IN"/*.webm; do
  n=$(basename "$f" .webm)
  ffmpeg -loglevel error -y -i "$f" -vf "scale=trunc(iw/2)*2:-2" -c:v libx264 -crf 26 -preset slow -pix_fmt yuv420p -movflags +faststart -an "$OUT/$n.mp4"
  ffmpeg -loglevel error -y -i "$f" -vf "fps=10,scale=800:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" "$OUT/$n.gif"
done
for f in "$IN"/*.png; do cp "$f" "$OUT/"; done
ls -la "$OUT"
