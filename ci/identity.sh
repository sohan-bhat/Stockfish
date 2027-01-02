#!/bin/bash
# The bench with no switch must be the one of the base. Every switch must change it.
names=(BOUND CHECK LOSING EXACT NOTTCAP CHECKLMP PCAP DEEPER2 TTMH QFUT TTLOW RFPQ LDSE NMPCC)
slot=(0 1 2 3 4 5 6 7 8 9 10 11 12 13)
nodes() { printf 'setoption name Mask value %s\nbench %s\nquit\n' "$2" "$3" | "$1" 2>&1 | grep "Nodes searched" | grep -oE "[0-9]+"; }
b=$(nodes ./fast 0 "")
echo "BENCH none 0 $b"
test "$b" = 2828018 || { echo "the base bench differs"; exit 1; }
deep="16 1 18 default depth"
B=$(nodes ./fast 0 "$deep")
echo "DEEP none $B"
for i in "${!names[@]}"; do
    m=$((1 << i))
    a=$(nodes ./fast $m "")
    c=$(nodes ./fast $m "$deep")
    printf 'setoption name Mask value %s\nbench 16 1 16 default depth\nquit\n' "$m" | ./count > count.log 2>&1
    hit=$(grep -E "^Hit #${slot[$i]}:" count.log | tail -1)
    n=$(grep "Nodes searched" count.log | grep -oE "[0-9]+")
    awk -v n="${names[$i]}" -v m=$m -v a="$a" -v c="$c" -v B="$B" -v h="$hit" -v N="$n" 'BEGIN { printf "RESULT %-8s mask %-5d bench %-8s deep %-10s change %+.2f%% | counter run nodes %s | %s\n", n, m, a, c, 100 * (c / B - 1), N, h }'
    test "$a" != "$b" || echo "SAME BENCH for ${names[$i]}"
done
