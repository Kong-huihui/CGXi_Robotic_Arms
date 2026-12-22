#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
folder=.isaacsim-local/pico-c6/listen.uJe1xaNb
out=.isaacsim-local/official/adaptive/$1
mkdir -p "$out"
trial(){
 bash sim_ros2/official/replay/delay.sh adaptive "$folder" "$split" "$@" >"$out/$1.jsonl" 2>"$out/$1.log"
}
split=$1
if [[ ${2:-all} != refine ]]; then
trial base &
trial gain &
trial a 145 10 0 .18 .4 &
trial b 175 10 0 .25 .55 &
trial c 160 6 0 .38 .7 &
trial d 130 8 .22 .28 .6 &
trial e 145 10 .35 .35 .5 &
trial f 180 8 .15 .45 .6 &
trial g 140 5 0 .6 .85 &
trial h 120 10 0 .3 .7 &
trial i 120 8 .1 .1 .5 &
trial j 150 10 0 .65 .1 &
wait
fi
if [[ ${2:-all} != first ]]; then
trial k 160 6 0 .7 .5 &
trial l 170 5 0 .85 .75 &
trial m 155 7 0 .85 .3 &
trial n 150 4 0 .8 .45 &
trial o 145 6 0 .8 .6 &
trial p 185 5 0 .65 .5 &
trial q 155 7 .07 .8 .65 &
trial r 170 4 0 .9 .25 &
trial s 160 4 0 .95 .8 &
trial t 145 8 0 .85 .15 &
fi
wait
