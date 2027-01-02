#!/bin/bash
# The bench with no switch must be the one of the base, and every switch must change it.
names=(DECAY TTC FRESH QTM REP CAPL KP QSM PCB EVD CM QCK CPX)
nodes() { printf 'setoption name Mask value %s\nbench\nquit\n' "$2" | "$1" 2>&1 | grep "Nodes searched" | grep -oE "[0-9]+"; }
b=$(nodes ./fast 0)
echo "no switch $b"
[ "$b" = "2828018" ] || exit 1
for i in "${!names[@]}"; do
    m=$((1 << i))
    a=$(nodes ./fast $m); c=$(nodes ./fast $m)
    [ "$a" = "$c" ] || { echo "not the same twice"; exit 1; }
    echo "${names[$i]} mask $m bench $a"
done
# A longer search of many positions, for the node count and the counters
for m in 0 1 2 4 8 16 32 64 128 256 512 1024 2048 4096; do
    echo "== counters, mask $m"
    printf 'setoption name Mask value %s\nbench 64 1 16 default depth\nquit\n' "$m" | ./count 2>&1 | grep -E "Nodes searched|^Hit"
done
