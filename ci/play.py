# Plays games of the engine against itself with a fixed number of nodes per move
import random, subprocess, sys, time

eng, book, seed, nodes, minutes = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], float(sys.argv[5])
random.seed(seed)
lines = open(book).read().splitlines()
p = subprocess.Popen([eng], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)


def send(s):
    p.stdin.write(s + "\n")
    p.stdin.flush()


def wait(w):
    while True:
        l = p.stdout.readline()
        if not l:
            raise SystemExit("engine died")
        if l.startswith(w):
            return l


send("uci"); wait("uciok")
send("setoption name Hash value 16"); send("isready"); wait("readyok")
end = time.time() + 60 * minutes
games = plies = 0
while time.time() < end:
    fen = " ".join(random.choice(lines).split()[:4]) + " 0 1"
    send("ucinewgame"); send("isready"); wait("readyok")
    moves, high, low = [], 0, 0
    while len(moves) < 200 and high < 4 and low < 16 and time.time() < end:
        send(f"position fen {fen} moves {' '.join(moves)}" if moves else f"position fen {fen}")
        send("go nodes " + nodes)
        cp = 0
        while True:
            l = p.stdout.readline()
            if not l:
                raise SystemExit("engine died")
            t = l.split()
            if "score" in t:
                i = t.index("score")
                cp = int(t[i + 2]) if t[i + 1] == "cp" else 10000
            if l.startswith("bestmove"):
                break
        if t[1] in ("(none)", "0000"):
            break
        moves.append(t[1])
        plies += 1
        high = high + 1 if abs(cp) >= 600 else 0
        low = low + 1 if abs(cp) <= 3 and len(moves) > 40 else 0
    games += 1
send("quit")
p.wait()
print(f"RESULT seed {seed} games {games} plies {plies} exit {p.returncode}")
