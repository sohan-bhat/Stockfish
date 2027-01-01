#!/usr/bin/env bash
# Profile one build with perf and callgrind and save everything in an output folder.
set -uo pipefail
comp=$1
arch=$2
out=$3
mkdir -p "$out"
here=$(cd "$(dirname "$0")" && pwd)

lscpu | tee "$out/lscpu.txt"
echo "RESULT cpu $(lscpu | sed -n 's/^Model name: *//p')"
uname -a | tee "$out/uname.txt"
g++ --version | head -1
clang++ --version | head -1
cat /sys/kernel/mm/transparent_hugepage/enabled
free -m | head -2

sudo apt-get update -q > /dev/null
sudo apt-get install -y -q "linux-tools-$(uname -r)" linux-tools-azure valgrind > "$out/apt.log" 2>&1 || tail -5 "$out/apt.log"
perf --version
valgrind --version
sudo sysctl -q kernel.perf_event_paranoid=-1 kernel.kptr_restrict=0 kernel.perf_event_max_sample_rate=50000
echo "--- perf stat on true"
perf stat -e cycles,instructions,branches,branch-misses,L1-dcache-load-misses,dTLB-load-misses true 2>&1 | tee "$out/perfstat_true.txt"
if perf stat -x, -e instructions:u true 2>&1 | grep -q 'not supported\|not counted'; then hw=no; else hw=yes; fi
echo "RESULT hardware counters $hw"

if [ "$arch" = x86-64-avx512icl ] && ! grep -q avx512_vbmi2 /proc/cpuinfo; then
  echo "RESULT this cpu has no avx512icl, use avx2 instead"
  arch=x86-64-avx2
fi
echo "RESULT build $comp $arch"

cd src || exit 1
make -j4 profile-build ARCH="$arch" COMP="$comp" EXTRACXXFLAGS=-g > "$out/build.log" 2>&1 || { tail -50 "$out/build.log"; exit 1; }
cp stockfish "$out/"
size -A stockfish > "$out/size.txt"
for i in 1 2 3 4 5 6; do
  ./stockfish bench 2>&1 | awk -v i=$i '/Total time|Nodes searched|Nodes\/second/ {printf "%s ", $NF} END {print ""}' | sed "s/^/RESULT bench $i: /"
done

if [ $hw = yes ]; then
  perf stat -e cycles:u,instructions:u,branches:u,branch-misses:u,L1-dcache-loads:u,L1-dcache-load-misses:u ./stockfish bench 2>&1 | tail -25 | tee "$out/perfstat_bench.txt"
  event=cycles:u
else
  event=cpu-clock:u
fi

for name in bench long; do
  if [ $name = bench ]; then args="bench"; else args="bench 64 1 17"; fi
  echo "--- perf record $name ($event)"
  perf record -q -F 9999 -e $event -o "$out/perf_$name.data" ./stockfish $args > /dev/null 2> "$out/perf_$name.log"
  grep -E "Nodes/second|Nodes searched" "$out/perf_$name.log"
  perf report --stdio -i "$out/perf_$name.data" --sort symbol 2> /dev/null | grep -v '^$' | head -70 | tee "$out/report_$name.txt"
  perf script -i "$out/perf_$name.data" -F ip 2> /dev/null | awk '{c[$1]++} END {for (a in c) print a, c[a]}' > "$out/ips_$name.txt"
  python3 "$here/inline_report.py" stockfish "$out/ips_$name.txt" > "$out/inline_$name.txt" 2>&1
  head -90 "$out/inline_$name.txt"
done

objdump -d --no-show-raw-insn -C stockfish > "$out/stockfish.s"
gzip -f "$out/stockfish.s"
perf annotate --stdio -i "$out/perf_long.data" 2> /dev/null | gzip > "$out/annotate_long.txt.gz"

if [ "$arch" = x86-64-avx2 ]; then
  echo "--- callgrind"
  /usr/bin/time -v valgrind --tool=callgrind --dump-instr=yes --cache-sim=yes --branch-sim=yes \
    --I1=32768,8,64 --D1=32768,8,64 --LL=33554432,16,64 --callgrind-out-file="$out/callgrind.out" \
    ./stockfish bench > /dev/null 2> "$out/callgrind.log"
  tail -45 "$out/callgrind.log"
  callgrind_annotate --threshold=99.5 "$out/callgrind.out" > "$out/callgrind_functions.txt" 2>&1
  head -90 "$out/callgrind_functions.txt"
  callgrind_annotate --auto=yes --threshold=99 "$out/callgrind.out" 2> /dev/null | gzip > "$out/callgrind_lines.txt.gz"
  gzip -f "$out/callgrind.out"
fi
rm -f "$out"/perf_*.data
ls -la "$out"
