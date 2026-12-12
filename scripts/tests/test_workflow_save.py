"""benchmark-pr.yml's "Commit saved results" step, run as written against local repos.

Two runs asked for on one pull request are both pinned to the head they were asked on.
The second saves onto the first one's results commit, and must keep what that commit
saved: once it copied its whole results files and every log of the entry over it (#1972).
"""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
TOKEN = "T"


def save_step_script():
    """The run: block of the "Commit saved results" step."""
    lines = (ROOT / ".github/workflows/benchmark-pr.yml").read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "- name: Commit saved results")
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    body, indent = [], None
    for line in lines[run + 1:]:
        if not line.strip():
            body.append("")
            continue
        depth = len(line) - len(line.lstrip())
        indent = depth if indent is None else indent
        if depth < indent:
            break
        body.append(line[indent:])
    return "\n".join(body).replace("${{ github.repository }}", "o/r") + "\n"


def results_file(rows):
    """A results file as rebuild_site_data.merge_results writes it."""
    return json.dumps({"framework": "alpha", "results": dict(sorted(rows.items()))}, indent=2) + "\n"


class SaveStepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_AUTHOR_NAME": "Test", "GIT_COMMITTER_NAME": "Test",
                    "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_EMAIL": "test@example.com"}
        self.origin = self.tmp / "origin"
        self.origin.mkdir()
        self.git(self.origin, "init", "-q", "-b", "main")
        self.write(self.origin, {
            "scripts/rebuild_site_data.py": (ROOT / "scripts/rebuild_site_data.py").read_text(),
            "frameworks/a/meta.json": '{"display_name": "alpha"}\n',
            "site/data/results/alpha.json": results_file({"p1-100": {"framework": "alpha", "rps": 1},
                                                          "p2-100": {"framework": "alpha", "rps": 2}}),
            "site/static/logs/p1/100/a.log": "p1 before\n",
            "site/static/logs/p2/100/a.log": "p2 before\n",
            "site/data/spec/a.json": '{"score": 0}\n',
            "site/data/current.json": '{"host": 0}\n',
        })
        self.commit(self.origin, "base")
        self.git(self.origin, "checkout", "-q", "-b", "feature")
        self.write(self.origin, {"frameworks/a/server.txt": "the change under test\n"})
        self.ran = self.commit(self.origin, "the pull request")
        # main moves on, so the job's checkout is a merge
        self.git(self.origin, "checkout", "-q", "main")
        self.write(self.origin, {"site/static/logs/p1/100/b.log": "another entry\n"})
        self.commit(self.origin, "main: another entry's log")
        # another run, asked for at the same time, saved first
        self.git(self.origin, "checkout", "-q", "feature")
        self.write(self.origin, {
            "site/data/results/alpha.json": results_file({"p1-100": {"framework": "alpha", "rps": 1},
                                                          "p2-100": {"framework": "alpha", "rps": 22}}),
            "site/static/logs/p2/100/a.log": "p2 by the other run\n",
            "site/static/logs/p4/100/a.log": "p4 by the other run\n",
            "site/data/spec/a.json": '{"score": 1}\n',
        })
        self.other = self.commit(self.origin, "the other run's results")
        self.git(self.origin, "checkout", "-q", "main")
        self.git(self.origin, "update-ref", "refs/pull/1/head", self.other)

        self.stubs = self.tmp / "bin"
        self.stubs.mkdir()
        gh = self.stubs / "gh"
        gh.write_text('#!/bin/sh\necho "$*" >> "$GH_LOG"\n[ "$1" = api ] && echo "$GH_PR_DATA"\nexit 0\n')
        gh.chmod(0o755)

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), *args], env=self.env, capture_output=True,
                              text=True, check=True).stdout.strip()

    def write(self, repo, files):
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def commit(self, repo, message):
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", message)
        return self.git(repo, "rev-parse", "HEAD")

    def checkout(self, sha):
        """The bench job's checkout: the pinned commit, merged with main."""
        work = self.tmp / "work"
        subprocess.run(["git", "clone", "-q", "--no-local", str(self.origin), str(work)], env=self.env,
                       check=True)
        self.git(work, "checkout", "-q", "--detach", sha)
        self.git(work, "merge", "-q", "--no-edit", "origin/main")
        self.git(work, "config", f"url.{self.origin}.insteadOf",
                 f"https://x-access-token:{TOKEN}@github.com/o/r.git")
        return work

    def fold(self, work, rows):
        """What benchmark.sh --save leaves: raw rows in results/, folded into site/data."""
        for key, row in rows.items():
            profile, conns = key.rsplit("-", 1)
            self.write(work, {f"results/{profile}/{conns}/a.json": json.dumps(row)})
        subprocess.run(["python3", "-c", 'import sys; sys.path.insert(0, "scripts"); '
                        'import rebuild_site_data as r; from pathlib import Path; '
                        'r.merge_results(Path("results"), Path("site/data"))'],
                       cwd=work, env=self.env, check=True, capture_output=True)

    def save(self, work, now, pinned, **env):
        script = save_step_script()
        self.assertNotIn("${{", script)
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=work,
            env={**self.env, "PATH": f"{self.stubs}:{os.environ['PATH']}", "GH_TOKEN": TOKEN,
                 "GH_LOG": str(self.tmp / "gh.log"), "GH_PR_DATA": f"feature o/r {now}",
                 "RUNNER_TEMP": str(self.tmp / "runner"), "GITHUB_WORKSPACE": str(work),
                 "LIST": "a", "COUNT": "1", "PROFILE": "", "SPEC_ONLY": "", "RESILIENCE_ONLY": "",
                 "PINNED_SHA": pinned, "PR": "1", **env},
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def saved(self, name):
        found = subprocess.run(["git", "-C", str(self.origin), "show", f"feature:{name}"], env=self.env,
                               capture_output=True, text=True)
        return found.stdout if found.returncode == 0 else None

    def test_a_run_saved_onto_another_runs_results_keeps_them(self):
        work = self.checkout(self.ran)
        self.fold(work, {"p1-100": {"framework": "alpha", "rps": 11}})
        self.write(work, {"site/static/logs/p1/100/a.log": "p1 by this run\n",
                          "site/data/current.json": '{"host": 1}\n'})

        out = self.save(work, now=self.other, pinned=self.ran, PROFILE="p1")

        self.assertIn("saving onto it", out)
        self.assertEqual(self.git(self.origin, "rev-parse", "feature^"), self.other)
        self.assertEqual(json.loads(self.saved("site/data/results/alpha.json"))["results"], {
            "p1-100": {"framework": "alpha", "rps": 11}, "p2-100": {"framework": "alpha", "rps": 22}})
        self.assertEqual(self.saved("site/static/logs/p1/100/a.log"), "p1 by this run\n")
        self.assertEqual(self.saved("site/static/logs/p2/100/a.log"), "p2 by the other run\n")
        self.assertEqual(self.saved("site/static/logs/p4/100/a.log"), "p4 by the other run\n")
        self.assertEqual(self.saved("site/data/spec/a.json"), '{"score": 1}\n')
        self.assertEqual(self.saved("site/data/current.json"), '{"host": 1}\n')

    def test_a_spec_run_removing_the_entrys_scores_carries_the_removal_and_nothing_else(self):
        work = self.checkout(self.other)
        (work / "site/data/spec/a.json").unlink()
        self.write(work, {"results/spec/a/h1.json": '{"framework": "alpha", "rps": 0}\n'})

        self.save(work, now=self.other, pinned=self.other, SPEC_ONLY="true")

        self.assertEqual(self.git(self.origin, "rev-parse", "feature^"), self.other)
        self.assertIsNone(self.saved("site/data/spec/a.json"))
        changed = self.git(self.origin, "diff", "--name-only", self.other, "feature").split()
        self.assertNotIn("site/data/results/alpha.json", changed)
        self.assertNotIn("site/static/logs/p2/100/a.log", changed)


if __name__ == "__main__":
    unittest.main()
