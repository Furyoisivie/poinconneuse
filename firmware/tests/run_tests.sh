#!/usr/bin/env bash
# Compile et lance les tests du firmware sur PC (g++), pour les deux couches :
# pilotage reel (UNO + CNC Shield V3) et simulation (LOLIN).
set -euo pipefail
cd "$(dirname "$0")"
SKETCH=../lolin_slave/Programme_slave
SRC="$SKETCH/machine.cpp $SKETCH/protocol.cpp $SKETCH/motion_stepper.cpp \
     $SKETCH/io_cncshield.cpp $SKETCH/motion_sim.cpp $SKETCH/io_sim.cpp"
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
FLAGS="-std=gnu++17 -Wall -Wextra -Werror -I. -I$SKETCH"

echo "=== Pilotage reel (UNO + CNC Shield V3)"
g++ $FLAGS -DARDUINO_ARCH_AVR -DSLAVE_SIMULATION=0 -o "$OUT/real" test_machine.cpp $SRC
"$OUT/real"
echo "=== Simulation (LOLIN)"
g++ $FLAGS -DSLAVE_SIMULATION=1 -o "$OUT/sim" test_machine.cpp $SRC
"$OUT/sim"
