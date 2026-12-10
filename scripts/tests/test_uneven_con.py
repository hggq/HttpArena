"""The uneven-con profile's gcannon adapter (scripts/lib/tools/gcannon.sh): the
arguments it builds, the longer timeout a --skew run gets, the CPU wrapper it
runs gcannon under, the parser of gcannon's --json report, and
scripts/window_cpu.py, which reads the server's CPU over each window."""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "scripts/lib/tools/gcannon.sh"
WINDOW_CPU = ROOT / "scripts/window_cpu.py"

# gcannon --skew 50% --json against nginx with 8 workers, keep-alive 1 s (so
# the server closed every quiet connection before the second window)
REPORT = """{
  "version": "0.13.0",
  "target": "127.0.0.1:18304/",
  "mode": "http",
  "connections": 512,
  "threads": 8,
  "pipeline_depth": 1,
  "duration_sec": 3,
  "elapsed_sec": 3.000,
  "requests": 4019784,
  "responses": 4019784,
  "rps": 1339813.53,
  "bandwidth_bps": 211690537.58,
  "bytes_read": 635125872,
  "latency_us": {"avg": 207, "p50": 215, "p90": 249, "p99": 259, "p999": 267, "samples": 4019784},
  "status": {"2xx": 4019784, "3xx": 0, "4xx": 0, "5xx": 0, "other": 0},
  "errors": {"connect": 0, "read": 0, "timeout": 0},
  "reconnects": 0,
  "skew": {"share_pct": 50, "settle_sec": 3, "looks": 16, "agreement": 1.0000, "cpus": 8, "cpus_quiet": 4, "connections": 512, "connections_quiet": 233, "connections_unplaced": 0, "quiet_closed_by_server": 233, "busy_closed_by_server": 3,
    "even": {"sec": 3.000, "rps": 1920488.14, "p50_us": 275, "p99_us": 377}, "ratio": 0.6976},
  "server_cpu": {"even": {"usec": 23040000, "sec": 3.0}, "skewed": {"usec": 9000000, "sec": 3.0}}
}"""


def adapter(script, **env):
    harness = 'set -euo pipefail\nfail() { echo "FAIL $*" >&2; exit 3; }\nsource "$1"\n'
    return subprocess.run(["bash", "-c", harness + script, "test", str(ADAPTER)],
                          env={**os.environ, **env}, capture_output=True, text=True, check=False)


def keys(out):
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


class UnevenTests(unittest.TestCase):
    def test_args(self):
        r = adapter('nproc() { echo 128; }\nPROF_CPU=0-31,64-95 PORT=8080 THREADS=64 REQUESTS_DIR=/req '
                    'gcannon_build_args uneven-con 64000 1 5s 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        args = r.stdout.split("\n")
        # one request on every connection, the baseline GET
        self.assertEqual(args[0], "http://127.0.0.1:8080/baseline11?a=1&b=2")
        self.assertNotIn("--raw", args)
        line = " ".join(args)
        for want in ("-c 64000", "-t 64", "-d 10s", "-p 1", "--settle 5s", "--skew-keep 2", "--skew-active 1024",
                     "--skew-settle 10s", "--json", "--skew-cpus 0-31,64-95",
                     "--connect-limit 64", "--warmup-max 60s"):
            self.assertIn(want, line)
        self.assertNotIn(" -r ", line)

    def test_no_server_cpus_on_a_box_too_small_for_them(self):
        # framework_start gives the server every CPU then, so none is left out
        r = adapter('nproc() { echo 32; }\nPROF_CPU=0-31,64-95 PORT=8080 THREADS=64 REQUESTS_DIR=/req '
                    'gcannon_build_args uneven-con 64000 1 5s 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--skew-cpus", r.stdout)

    def test_skew_run_gets_a_longer_timeout(self):
        script = ('timeout() { echo "LIMIT $1"; }\nGCANNON_MODE=native GCANNON_CPUS=0 GCANNON=gcannon\n'
                  'gcannon_run http://localhost:8080 -c 8 --skew-keep 2\n'
                  'gcannon_run http://localhost:8080 -c 8\n')
        r = adapter(script)
        self.assertEqual(r.stdout.split(), ["LIMIT", "155", "LIMIT", "45"], r.stderr)

    def test_skew_run_goes_under_the_cpu_wrapper(self):
        script = ('timeout() { echo "$@"; }\n_cgroup_cpu_path() { printf /cg/cpu.stat; }\n'
                  'GCANNON_MODE=native GCANNON_CPUS=0 GCANNON=gcannon SCRIPT_DIR=/s CONTAINER_NAME=srv\n'
                  'gcannon_run http://localhost:8080 -c 8 --skew-keep 2\n'
                  'gcannon_run http://localhost:8080 -c 8\n')
        r = adapter(script)
        skewed, plain = r.stdout.splitlines()
        self.assertTrue(skewed.startswith("155 python3 /s/window_cpu.py --cpu-stat /cg/cpu.stat -- taskset"), skewed)
        self.assertNotIn("window_cpu", plain)

    def test_parse(self):
        r = adapter('gcannon_parse uneven-con "$REPORT"', REPORT=REPORT)
        self.assertEqual(r.returncode, 0, r.stderr)
        k = keys(r.stdout)
        self.assertEqual(k["rps"], "1339814")
        self.assertEqual(k["even_rps"], "1920488")
        self.assertEqual(k["skew_ratio"], "0.6976")
        self.assertEqual((k["skew_cpus"], k["skew_cpus_quiet"]), ("8", "4"))
        self.assertEqual((k["skew_connections_quiet"], k["skew_quiet_closed"]), ("233", "233"))
        self.assertEqual(k["skew_busy_closed"], "3")
        self.assertEqual(k["skew_agreement"], "1.0000")
        self.assertEqual((k["p99_lat"], k["even_p99_lat"]), ("259.0us", "377.0us"))
        self.assertEqual(k["status_2xx"], "4019784")
        self.assertEqual(k["duration"], "3s")
        # the server's CPU over each window, from window_cpu.py
        self.assertEqual((k["cpu_usec_window"], k["cpu_pct_window"]), ("9000000", "300.0"))
        self.assertEqual(k["even_cpu_pct"], "768.0")
        self.assertEqual(k["even_cpu_per_req_us"], "4.00")

    def test_no_skew_block_is_a_failed_run(self):
        # what a gcannon older than 0.13.0 prints for --skew
        r = adapter('gcannon_parse uneven-con "$OUT"',
                    OUT="Usage: gcannon <url> -c <conns> -t <threads> -d <duration>")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("needs gcannon >= 0.13.2", r.stderr)
        self.assertNotIn("rps=", r.stdout)


class WindowCpuTests(unittest.TestCase):
    def test_reads_the_cgroup_at_each_mark(self):
        # A stand-in gcannon: it sets the cgroup's usage_usec, prints a mark, and
        # waits for the wrapper to read it, for each of the four marks
        with tempfile.TemporaryDirectory() as d:
            stat = os.path.join(d, "cpu.stat")
            fake = os.path.join(d, "fake.py")
            with open(fake, "w") as f:
                f.write("""import sys, time
stat = sys.argv[1]
for usec, mark in ((1000, "even window open"), (51000, "even window closed"),
                   (60000, "skew: 62 of 64 server CPUs quiet"), (70000, "skewed window open"),
                   (80000, "skewed window closed")):
    with open(stat, "w") as f:
        f.write("usage_usec %d\\nuser_usec 0\\n" % usec)
    sys.stderr.write("gcannon: " + mark + "\\n"); sys.stderr.flush()
    time.sleep(0.2)
print('{"rps": 5, "skew": {"ratio": 0.5}}')
""")
            r = subprocess.run([sys.executable, str(WINDOW_CPU), "--cpu-stat", stat, "--",
                                sys.executable, fake, stat], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["rps"], 5)
        self.assertEqual(d["server_cpu"]["even"]["usec"], 50000)
        self.assertEqual(d["server_cpu"]["skewed"]["usec"], 10000)
        self.assertGreater(d["server_cpu"]["skewed"]["sec"], 0.1)
        self.assertIn("gcannon: skewed window closed", r.stderr)

    def test_no_marks_no_windows(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(WINDOW_CPU), "--cpu-stat", os.path.join(d, "none"), "--",
                                sys.executable, "-c", 'print(\'{"rps": 1}\')'],
                               capture_output=True, text=True, check=False)
        self.assertEqual(json.loads(r.stdout)["server_cpu"], {})


if __name__ == "__main__":
    unittest.main()
