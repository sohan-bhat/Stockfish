#!/usr/bin/env bash
# Sample self-play, look for a better order of the transformer neurons, and write the nets.
set -euo pipefail
out=$1
mkdir -p "$out"
echo "RESULT cpu $(lscpu | sed -n 's/^Model name: *//p')"
(cd src && make -j4 profile-build ARCH=x86-64-avx2 COMP=gcc > "$out/build.log" 2>&1) || { tail -50 "$out/build.log"; exit 1; }
net=$(ls src/nn-*.nnue)
echo "RESULT net $net"
curl -sSL --retry 3 -o book.zip https://github.com/official-stockfish/books/raw/master/UHO_Lichess_4852_v1.epd.zip
python3 -I -c "import zipfile; zipfile.ZipFile('book.zip').extractall('book')"
book=$(ls book/*.epd)
pids=()
for i in 1 2 3 4; do
  SF_ACT_FILE=$PWD/act.$i SF_ACT_EVERY=397 python3 .github/order/play.py --engine src/stockfish --book "$book" --seconds 420 --seed "$i" &
  pids+=($!)
done
for p in "${pids[@]}"; do wait "$p"; done
SF_ACT_FILE=$PWD/act.bench SF_ACT_EVERY=7 src/stockfish bench 2>&1 | grep "Nodes searched"
ls -l act.*
g++ -O3 -march=native -std=c++17 -pthread -o order .github/order/order.cpp
./order 420 "$out/order_" act.1 act.2 act.3 -- act.4 -- act.bench
mkdir -p "$out/nets"
for o in climbed best sorted; do
  python3 .github/order/reorder.py "$net" "$out/order_$o.txt" "$out/nets" 59808 4560 67584 | tee "$out/$o.log"
done
cp "$net" "$out/nets/"
# The evaluations must not change, and the same executable can load every net
for n in "$out"/nets/*.nnue; do
  (echo "setoption name EvalFile value $n"; echo bench; echo quit) | src/stockfish 2>&1 | grep -E "Nodes searched|Nodes/second|ERROR" | tr '\n' ' '
  echo "$n"
done
cp src/stockfish "$out/stockfish"
