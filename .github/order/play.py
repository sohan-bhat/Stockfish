#!/usr/bin/env python3
"""Self-play of one engine from a book for some time. Only the searched positions matter here."""
import argparse
import os
import random
import subprocess
import time

p = argparse.ArgumentParser()
p.add_argument("--engine", required=True)
p.add_argument("--book", required=True)
p.add_argument("--seconds", type=float, required=True)
p.add_argument("--seed", type=int, required=True)
a = p.parse_args()
rng = random.Random(a.seed)
book = [line.split() for line in open(a.book) if line.strip()]
e = subprocess.Popen([a.engine], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)


def send(s):
    e.stdin.write(s + "\n")
    e.stdin.flush()


def wait(word):
    lines = []
    while True:
        line = e.stdout.readline()
        if not line:
            raise SystemExit("engine stopped")
        lines.append(line)
        if line.startswith(word):
            return lines


send("uci")
wait("uciok")
send("setoption name Hash value 16")
end = time.time() + a.seconds
games = plies = 0
while time.time() < end:
    fen = " ".join(rng.choice(book)[:4]) + " 0 1"
    send("ucinewgame")
    send("isready")
    wait("readyok")
    moves, high, low = [], 0, 0
    nodes = int(20000 * 15 ** rng.random())  # 20 to 300 thousand, like the moves of a short game
    while len(moves) < 240 and time.time() < end:
        send(f"position fen {fen}" + (" moves " + " ".join(moves) if moves else ""))
        send(f"go nodes {int(nodes * rng.uniform(0.5, 1.5))}")
        lines = wait("bestmove")
        best = lines[-1].split()[1]
        if best in ("(none)", "0000"):
            break
        moves.append(best)
        score = [line.split(" score ")[1].split() for line in lines if " score " in line]
        if score:
            value = 10000 if score[-1][0] == "mate" else abs(int(score[-1][1]))
            high = high + 1 if value > 600 else 0
            low = low + 1 if value < 6 and len(moves) > 70 else 0
        if high >= 6 or low >= 12:
            break
    games += 1
    plies += len(moves)
send("quit")
e.wait()
print(f"RESULT {games} games, {plies} moves, {os.path.getsize(os.environ['SF_ACT_FILE']) // 128} samples", flush=True)
