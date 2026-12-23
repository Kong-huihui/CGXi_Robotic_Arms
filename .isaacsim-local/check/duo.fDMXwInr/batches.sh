set -eu
D=/home/kong/Desktop/CGxi/.isaacsim-local/check/duo.fDMXwInr
bash "$D/parallel.sh" g0 "2 6 10 12 18 20 24 33 39 40 47 50 54 56 61 63 68 70 76 84 85 89 91 97 100" "$PWD/sim_ros2/preview/pick_100" g1 "3 5 9 11 19 21 27 29 32 35 41 42 45 53 62 64 67 75 77 83 86 92 93 94 95" "$PWD/sim_ros2/preview/pick_100" g2 "1 7 13 15 17 23 25 36 37 38 43 49 51 52 57 65 69 71 73 79 81 82 90 96 98" "$PWD/sim_ros2/preview/pick_100"
bash "$D/parallel.sh" g3 "4 8 14 16 22 26 28 30 31 34 44 46 48 55 58 59 60 66 72 74 78 80 87 88 99" "$PWD/sim_ros2/preview/pick_100" g4 "16 26 4 8 22 28 34 46 48 59 60 74" "$PWD/sim_ros2/preview/pick_100" g5 "13 43 51 79 90 98 1 15 23 49" "$PWD/sim_ros2/preview/pick_100"
bash "$D/parallel.sh" g6 "10 12 33 40 61 84" "$PWD/sim_ros2/preview/pick_100" g7 "43 51 13 79 16" "$PWD/sim_ros2/preview/pick_100" g8 "16 26 48 74" "$PWD/sim_ros2/preview/pick_100"
bash "$D/parallel.sh" g9 "43 13 79" "$PWD/sim_ros2/preview/pick_100" g10 "16 48" "$PWD/sim_ros2/preview/pick_100" g11 "43" "$PWD/sim_ros2/preview/pick_100"
