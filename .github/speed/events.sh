#!/usr/bin/env bash
# Which resources do the cycles of a build wait for, and where? Needs hardware counters.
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
lscpu > "$out/lscpu.txt"
cd src || exit 1
make -j4 profile-build ARCH=x86-64-avx2 COMP="$comp" > "$out/build.log" 2>&1 || { tail -50 "$out/build.log"; exit 1; }
perf list --details 2> /dev/null | grep -iE "^  [a-z_0-9.]+$" | sort -u > "$out/events.txt"
groups=(
  cycles,instructions,uops_issued.any,uops_retired.slots
  topdown.slots_p,topdown.backend_bound_slots,topdown.bad_spec_slots,topdown.br_mispredict_slots,idq_bubbles.core
  topdown.memory_bound_slots
  cycle_activity.stalls_total,cycle_activity.stalls_l1d_miss,cycle_activity.stalls_l2_miss
  cycle_activity.stalls_l3_miss,exe_activity.bound_on_loads,exe_activity.bound_on_stores
  ld_blocks.store_forward,ld_blocks.address_alias,ld_blocks.no_sr
  l1d_pend_miss.fb_full,l1d_pend_miss.l2_stalls,resource_stalls.sb
  frontend_retired.dsb_miss
  frontend_retired.l1i_miss
  frontend_retired.latency_ge_4
  frontend_retired.latency_ge_16
  frontend_retired.unknown_branch
  idq.mite_uops,idq.dsb_uops,idq.ms_uops,dsb2mite_switches.penalty_cycles
  int_misc.clear_resteer_cycles,machine_clears.count,machine_clears.memory_ordering,baclears.any
  br_misp_retired.cond,br_misp_retired.indirect,br_misp_retired.ret
  l2_rqsts.demand_data_rd_miss,l2_rqsts.demand_data_rd_hit,l2_rqsts.swpf_miss,l2_rqsts.swpf_hit
  l2_rqsts.rfo_miss,l2_rqsts.rfo_hit,l2_rqsts.code_rd_miss,l2_rqsts.code_rd_hit
)
for args in "bench" "bench 64 1 17"; do
  echo "RESULT --- $args"
  for g in "${groups[@]}"; do
    for e in ${g//,/ }; do evs=${evs:+$evs,}$e:u; done
    perf stat -e "$evs" ./stockfish $args 2>&1 >/dev/null | grep -E "^ +[0-9<][0-9,a-z <>]* +[a-z][a-z0-9_.]+:u" | sed "s/^/RESULT /" | tee -a "$out/stat.txt"
    evs=
  done
done
for e in cycle_activity.stalls_l2_miss:100003 cycle_activity.stalls_l1d_miss:400009 cycle_activity.stalls_total:400009 \
         l1d_pend_miss.fb_full:100003 ld_blocks.store_forward:2003 ld_blocks.address_alias:20011 \
         frontend_retired.latency_ge_8:10007 topdown.backend_bound_slots:10000019 cycles:1000003; do
  name=${e%:*}; period=${e##*:}
  perf record -q -c "$period" -e "$name:u" -o "$out/$name.data" ./stockfish bench > /dev/null 2> "$out/$name.log"
  echo "RESULT --- $name"
  perf report --stdio -i "$out/$name.data" --sort symbol 2> /dev/null | grep -v '^$' | head -36 | cut -c1-150 | tee "$out/report_$name.txt"
  perf annotate --stdio -i "$out/$name.data" 2> /dev/null | gzip > "$out/annotate_$name.txt.gz"
  rm -f "$out/$name.data"
done
