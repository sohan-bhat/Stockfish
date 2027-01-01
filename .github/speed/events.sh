#!/usr/bin/env bash
# Where do the branch misses, cache misses and cycles of a build fall? Needs hardware counters.
set -uo pipefail
comp=$1
out=$2
mkdir -p "$out"
echo "RESULT cpu $(lscpu | sed -n 's/^Model name: *//p')"
if ! grep -q "GenuineIntel" /proc/cpuinfo; then echo "RESULT no hardware counters here"; exit 0; fi
sudo apt-get update -q > /dev/null
sudo apt-get install -y -q "linux-tools-$(uname -r)" linux-tools-azure > "$out/apt.log" 2>&1 || tail -5 "$out/apt.log"
sudo sysctl -q kernel.perf_event_paranoid=-1 kernel.kptr_restrict=0 kernel.perf_event_max_sample_rate=50000
if perf stat -x, -e instructions:u true 2>&1 | grep -q 'not supported\|not counted'; then echo "RESULT no hardware counters here"; exit 0; fi
cd src || exit 1
make -j4 profile-build ARCH=x86-64-avx2 COMP="$comp" > "$out/build.log" 2>&1 || { tail -50 "$out/build.log"; exit 1; }
perf list 2> /dev/null | grep -iE "frontend|topdown|cycle_activity|exe_activity|mem_load_retired|br_misp|resource_stalls|dtlb|l2_rqsts|offcore" | head -150 > "$out/events.txt"
perf stat --topdown --td-level 2 ./stockfish bench 2>&1 | tail -30 | tee "$out/topdown.txt"
for e in cycles:u,instructions:u,branches:u,branch-misses:u \
         mem_load_retired.l1_miss:u,mem_load_retired.l2_miss:u,mem_load_retired.l3_miss:u,mem_load_retired.fb_hit:u \
         dTLB-load-misses:u,dTLB-loads:u,dtlb_load_misses.walk_active:u,dtlb_load_misses.stlb_hit:u \
         L1-icache-load-misses:u,frontend_retired.latency_ge_16:u,topdown.slots:u,topdown.be_bound_slots:u; do
  perf stat -e $e ./stockfish bench 2>&1 | grep -E "[0-9] +[a-zA-Z_]" | tee -a "$out/stat.txt"
done
for e in branch-misses:u:5003 mem_load_retired.l2_miss:u:2003 mem_load_retired.l1_miss:u:10007 cycles:u:1000003 L1-icache-load-misses:u:5003; do
  name=${e%:*}; name=${name%:u}; period=${e##*:}; ev=${e%:*}
  perf record -q -c "$period" -e "$ev" -o "$out/$name.data" ./stockfish bench > /dev/null 2> "$out/$name.log"
  echo "RESULT --- $name"
  perf report --stdio -i "$out/$name.data" --sort symbol 2> /dev/null | grep -v '^$' | head -45 | cut -c1-170 | tee "$out/report_$name.txt"
  perf annotate --stdio -i "$out/$name.data" 2> /dev/null | gzip > "$out/annotate_$name.txt.gz"
  rm -f "$out/$name.data"
done
