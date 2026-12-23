#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
id=$1; face=$2
mkdir -p video
./draw "$face.bin" | ffmpeg -nostdin -v error -xerror -y -threads 1 -f rawvideo -pix_fmt rgba -s:v 424x480 -framerate 30 -i pipe:0 -filter_complex_threads 1 -filter_complex '[0:v]split[a][b];[a]crop=424:240:0:0,format=yuv420p[beam];[b]crop=424:240:0:240,format=yuv420p[wrist]' \
 -map '[beam]' -c:v libx264 -preset veryfast -crf 16 -threads 2 -g 30 -bf 0 -movflags faststart "video/$id-beam.mp4" -map '[wrist]' -c:v libx264 -preset veryfast -crf 16 -threads 2 -g 30 -bf 0 -movflags faststart "video/$id-wrist.mp4"

