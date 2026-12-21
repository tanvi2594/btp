"""Run Fast Downward and PANDA on exported problems (inside Linux; standard library only).

    python3 scripts/run_planners.py JOBS.json --root /opt/planners --workers 2 --limit 300

JOBS.json: a list of {"id", "dir", "config"}; "dir" holds domain/problem.pddl or .hddl. Writes
one JSON line per job next to JOBS.json: whether a plan was found, its steps as printed by the
planner, the time of each stage and the planner's own statistics. Each planner process is
limited in time and memory and runs on one core.

Planning jobs are named t<aircraft>s<seed>[-<order>]. They run size by size, and a planner that
solved no bank of one size is not run on larger ones (``--all`` runs them anyway).
"""

from __future__ import annotations

import argparse
import json
import re
import resource
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

FD = {
    # satisficing: the first iteration of LAMA 2011 (FF and landmarks), and GBFS with h_FF
    "lama-first": ["--alias", "lama-first"],
    "gbfs-ff": ["--search", "eager_greedy([ff()], preferred=[ff()])"],
    # optimal: A* with LM-cut
    "astar-lmcut": ["--alias", "seq-opt-lmcut"],
    # LAMA's anytime search, for repairs: better and better plans until the limit
    "lama": ["--alias", "lama"],
}
PANDA = {
    "panda-gbfs": ["--suboptimal", "-g", "none", "-H", "rc2(ff)"],  # greedy best first, RC^FF
    "panda-astar": ["-H", "rc2(ff)"],  # its default: A* with RC^FF
}


def run(cmd: list[str], cwd: Path, limit_s: float, memory_mb: int) -> tuple[int | None, str, float]:
    def caps() -> None:
        resource.setrlimit(resource.RLIMIT_AS, (memory_mb << 20, memory_mb << 20))

    t0 = time.perf_counter()
    try:
        done = subprocess.run(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit_s, preexec_fn=caps
        )
        code, out = done.returncode, done.stdout
    except subprocess.TimeoutExpired as exc:
        code, out = None, exc.stdout or b""
    return code, out.decode("utf-8", "replace"), time.perf_counter() - t0


TMP: str | None = None  # where each job works (--tmp); the default is the system folder


def number(pattern: str, text: str) -> float | None:
    found = re.findall(pattern, text)
    return float(found[-1]) if found else None


def solve(job: dict, root: Path, limit_s: float, memory_mb: int) -> dict:
    src, config = Path(job["dir"]), job["config"]
    row = {"id": job["id"], "config": config, "limit_s": limit_s, "memory_mb": memory_mb}
    with tempfile.TemporaryDirectory(dir=TMP) as tmp:
        work = Path(tmp)
        kind = job.get("files", "pddl" if config in FD else "hddl")
        suffix = "pddl" if config in FD else "hddl"
        for name in ("domain", "problem"):
            shutil.copy(src / f"{name}.{kind}", work / f"{name}.{suffix}")
        if config in FD:
            cmd = ["python3", str(root / "downward/fast-downward.py"), "--overall-memory-limit", f"{memory_mb}M"]
            alias = FD[config][0] == "--alias"
            limit = ["--overall-time-limit", f"{int(limit_s)}s", "--plan-file", "plan"]
            files = ["domain.pddl", "problem.pddl"]
            cmd += [*FD[config], *limit, *files] if alias else [*limit, *files, *FD[config]]
            code, out, wall = run(cmd, work, limit_s + 30, 1 << 20)
            plans = []
            for p in [work / "plan", *sorted(work.glob("plan.*"), key=lambda q: int(q.suffix[1:]))]:
                if p.exists():
                    plans.append([x for x in p.read_text().splitlines() if x.startswith("(")])
            row.update(
                code=code,
                wall_s=round(wall, 2),
                plans=plans,
                operators=number(r"Translator operators: (\d+)", out),
                expanded=number(r"Expanded (\d+) state", out),
                search_s=number(r"Search time: ([\d.]+)s", out),
            )
        else:
            base, stages, left, out, code = root, {}, limit_s, "", 0
            for stage, cmd in (
                ("parse", [f"{base}/pandaPIparser/pandaPIparser", "domain.hddl", "problem.hddl", "p.parsed"]),
                ("ground", [f"{base}/pandaPIgrounder/pandaPIgrounder", "p.parsed", "p.psas"]),
                ("search", [f"{base}/pandaPIengine/build/pandaPIengine", *PANDA[config], "p.psas"]),
            ):
                if stage == "search":
                    cmd = [cmd[0], f"--timelimit={max(1, int(left))}", *cmd[1:]]
                code, out, took = run(cmd, work, max(1.0, left) + 5, memory_mb)
                stages[stage], left = round(took, 2), left - took
                if code != 0 or left <= 0:
                    break
            (work / "log.txt").write_text(out)
            plans = []
            if stage == "search" and "==>" in out:
                run([f"{base}/pandaPIparser/pandaPIparser", "-c", "log.txt", "conv.txt"], work, 60, memory_mb)
                text = (work / "conv.txt").read_text() if (work / "conv.txt").exists() else ""
                steps = []
                for line in text.splitlines():
                    if line.startswith("root"):
                        break
                    m = re.match(r"\d+ ([a-z].*)$", line)
                    if m:
                        steps.append(f"({m.group(1).strip()})")
                plans.append(steps)
            row.update(
                code=code,
                wall_s=round(sum(stages.values()), 2),
                stages=stages,
                plans=plans,
                expanded=number(r"Generated (\d+) search nodes", out),
                end=(re.findall(r"Status: (.*)", out) or [stage])[-1],
            )
        if not row["plans"]:
            row["tail"] = out[-400:]
    return row


def size(job: dict) -> int | None:
    m = re.match(r"t(\d+)s\d+", job["id"])
    return int(m.group(1)) if m else None


def method(job: dict) -> tuple[str, str]:
    return job["config"], job["id"].partition("-")[2] if size(job) is not None else ""


def hopeless(job: dict, jobs: list[dict], solved: dict[tuple[str, str], bool]) -> bool:
    """Every bank of some smaller size was tried with this planner and none was solved."""
    n = size(job)
    if n is None:
        return False
    smaller: dict[int, list[bool | None]] = {}
    for j in jobs:
        k = size(j)
        if k is not None and k < n and method(j) == method(job):
            smaller.setdefault(k, []).append(solved.get((j["id"], j["config"])))
    return any(all(x is False for x in results) for results in smaller.values())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs", type=Path)
    ap.add_argument("--root", type=Path, default=Path("/opt/planners"))
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--limit", type=float, default=300.0)
    ap.add_argument("--memory-mb", type=int, default=3000)
    ap.add_argument("--all", action="store_true", help="also run sizes above one where the planner solved nothing")
    ap.add_argument("--tmp", default=None, help="folder for the working files of each job")
    args = ap.parse_args()
    global TMP
    TMP = args.tmp
    out = args.jobs.with_name(args.jobs.stem + "_out.jsonl")
    solved: dict[tuple[str, str], bool] = {}
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            solved[(r["id"], r["config"])] = bool(r["plans"])
    jobs = json.loads(args.jobs.read_text())
    left = [j for j in jobs if (j["id"], j["config"]) not in solved]
    print(len(left), "jobs", flush=True)
    batches: list[list[dict]] = []  # consecutive jobs of one size; the order of the file is kept
    for j in left:
        if batches and size(batches[-1][0]) == size(j):
            batches[-1].append(j)
        else:
            batches.append([j])
    with ThreadPoolExecutor(args.workers) as pool, out.open("a") as fh:
        for batch in batches:
            run_now = [j for j in batch if args.all or not hopeless(j, jobs, solved)]
            if len(run_now) < len(batch):
                print(len(batch) - len(run_now), "jobs of size", size(batch[0]), "not run", flush=True)
            futures = [pool.submit(solve, j, args.root, j.get("limit", args.limit), args.memory_mb) for j in run_now]
            for f in as_completed(futures):
                r = f.result()
                solved[(r["id"], r["config"])] = bool(r["plans"])
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                print(r["id"], r["config"], "solved" if r["plans"] else "no plan", r["wall_s"], flush=True)


if __name__ == "__main__":
    main()
