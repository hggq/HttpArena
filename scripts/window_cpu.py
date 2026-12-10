#!/usr/bin/env python3
"""Run gcannon --skew and read the server's CPU over each of its two windows.

    window_cpu.py --cpu-stat FILE -- <gcannon command...>

gcannon --skew (0.13.1 or later) marks both windows on stderr: "gcannon: even
window open" and "... closed" around the first, "gcannon: skewed window open"
and "... closed" around the second. The server cgroup's usage_usec (FILE, its
cpu.stat) is read at each mark, with the time, so the CPU is the server's over
exactly that window rather than averaged over the whole run: the settle, both
windows and the wait between them.

stdout is gcannon's JSON with "server_cpu" added, {"even": {"usec": N, "sec":
S}, "skewed": {...}}, leaving out a window whose marks were not both seen.
stderr passes through, and the exit status is gcannon's.
"""

import argparse
import json
import re
import subprocess
import sys
import threading
import time

MARK = re.compile(r"^gcannon: (even|skewed) window (open|closed)$")


def cpu_usec(path):
    try:
        with open(path) as f:
            for line in f:
                if line.startswith("usage_usec"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def windows(marks):
    out = {}
    for w in ("even", "skewed"):
        o, c = marks.get((w, "open")), marks.get((w, "closed"))
        if o and c and o[0] is not None and c[0] is not None and c[0] >= o[0] and c[1] > o[1]:
            out[w] = {"usec": c[0] - o[0], "sec": round(c[1] - o[1], 3)}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpu-stat", required=True)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd

    marks = {}
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True)

    def watch():
        for line in proc.stderr:
            m = MARK.match(line.rstrip("\n"))
            if m:
                marks[(m.group(1), m.group(2))] = (cpu_usec(a.cpu_stat), time.monotonic())
            sys.stderr.write(line)
        sys.stderr.flush()

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    # Not communicate(): it reads stderr too, and would race the thread for the marks
    out = proc.stdout.read()
    proc.wait()
    t.join(timeout=10)

    s, e = out.find("{"), out.rfind("}")
    try:
        d = json.loads(out[s:e + 1])
    except ValueError:
        sys.stdout.write(out)
        return proc.returncode
    d["server_cpu"] = windows(marks)
    sys.stdout.write(json.dumps(d, indent=2) + "\n")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
