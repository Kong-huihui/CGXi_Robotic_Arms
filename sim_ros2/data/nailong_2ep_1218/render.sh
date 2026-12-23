#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 TMPDIR="$PWD" XDG_CACHE_HOME="$PWD/cache"
py=/home/kong/miniconda3/envs/myenv/bin/python
step=${1:?specify new checkpoint}
shift
for group in "$@"; do
    (
        cd "$group"
        folders=("m${step}_42" "m${step}_99")
        if [[ $group == fresh ]]; then folders+=(m16077_42 m16077_99); fi
        "$py" -B render_cases.py "${folders[@]}"
        "$py" -B panels.py "$step" 16077
        mv match.mp4 "match_${step}.mp4"
        ffprobe -v error -show_entries stream=codec_name,width,height,duration,nb_frames -of csv "match_${step}.mp4"
        ffmpeg -v error -xerror -threads 4 -i "match_${step}.mp4" -f null -
    )
done
"$py" -B report.py
