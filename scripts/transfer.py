"""Other domains (v3.3): the same repair core in the laboratory and the warehouse, and a
policy that has never seen the domain it repairs (H8, leave one domain out).

  uv run python scripts/transfer.py record           # lab and warehouse gaps, seeds 5-19
  uv run python scripts/transfer.py train            # policies on two domains, and on one
  uv run python scripts/transfer.py gaps             # per gap, test seeds 20-39, every domain
  uv run python scripts/transfer.py episodes         # whole episodes, lab and warehouse

Policies: ``other`` is trained on the other two domains with name-free features; ``own`` is
trained on the domain itself, with name-free features; ``named`` on the domain itself with
its names. ``uniform`` is an untrained policy. Training uses seeds 5-19 only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from apron_families import FAMILIES, _setup

from nshtn.core.actions import GroundAction
from nshtn.core.domain import Domain
from nshtn.domains.apron.simulation import ApronAdapter
from nshtn.domains.lab.domain import timed as lab
from nshtn.domains.timed import TimedDomain, run_episode
from nshtn.domains.warehouse.timed import timed as warehouse
from nshtn.families import load_family
from nshtn.repair.proposal import Proposal
from nshtn.repair.proposers.search import ReferenceProposer
from nshtn.repair.recorder import CaseRecorder, iter_gaps
from nshtn.repair.search import SearchConfig
from nshtn.repair.settings import load_repair_settings
from nshtn.repair.validator import Validator
from nshtn.retrieval.relevance import relevance_closure
from nshtn.rl.abstract import AbstractFeaturizer
from nshtn.rl.features import Featurizer
from nshtn.rl.policy import LinearPolicy
from nshtn.rl.proposer import RLProposer
from nshtn.rl.train import GapData, build_dataset, sft

OUT = Path("runs/v33/transfer")
STORE = "runs/v33/solves"
SMALL = {"lab": lab, "warehouse": warehouse}
DOMAINS = ("apron", "lab", "warehouse")
APRON_GAPS = ["T1", "T3", "T4", "T5", "T6", "T7", "T9", "T10"]
POLICIES = ("uniform", "other", "own", "named")
TRIES = 8
_TD: dict[str, TimedDomain] = {}


def small(name: str) -> TimedDomain:
    if name not in _TD:
        _TD[name] = SMALL[name]()
    return _TD[name]


def core(name: str) -> tuple[Domain, tuple[str, ...]]:
    if name == "apron":
        return _setup()[1], tuple(ApronAdapter.symmetric_types)
    return small(name).domain, small(name).symmetric


def cases(name: str) -> list[Path]:
    return sorted((Path("runs/v33/cases") if name == "apron" else OUT / "cases" / name).glob("*.jsonl"))


def featurizer(domain: str, policy: str) -> Featurizer:
    dom, symmetric = core(domain)
    return Featurizer(dom, symmetric) if policy == "named" else AbstractFeaturizer(dom, symmetric)


def weights(domain: str, policy: str) -> LinearPolicy:
    return LinearPolicy() if policy == "uniform" else LinearPolicy.load(OUT / f"{domain}_{policy}.npz")


# ---- training data and policies --------------------------------------------------------


def record_worker(name: str, family: str, seed: int) -> str:
    td = small(name)
    rec = CaseRecorder(OUT / "cases" / name / f"{family}-{seed}.jsonl", {"family": family, "seed": seed})
    prop = ReferenceProposer(SearchConfig(node_budget=20_000), td.symmetric)
    return f"{name} {family} {seed} {run_episode(td, family, seed, 'v3', proposer=prop, recorder=rec).status}"


def cmd_record(args: argparse.Namespace) -> None:
    jobs = [(n, f, s) for n in SMALL for f in small(n).families for s in range(5, 20)]
    with ProcessPoolExecutor(args.workers) as pool:
        for line in pool.map(record_worker, *zip(*jobs, strict=True)):
            print(line, flush=True)


def balanced(parts: Sequence[Sequence[GapData]]) -> list[GapData]:
    """The same number of gaps from every domain: small domains are repeated."""
    most = max(len(p) for p in parts)
    return [p[i % len(p)] for p in parts for i in range(most)]


def cmd_train(args: argparse.Namespace) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    data: dict[tuple[str, str], list[GapData]] = {}
    log: dict[str, Any] = {}
    for n in DOMAINS:
        for kind in ("own", "named"):
            data[(n, kind)] = build_dataset(featurizer(n, kind), list(iter_gaps(cases(n))))
        log[n] = {"gaps": len(data[(n, "own")]), "repairs": sum(len(d.expert) for d in data[(n, "own")])}
    for n in DOMAINS:
        sets = {
            "own": data[(n, "own")],
            "named": data[(n, "named")],
            "other": balanced([data[(m, "own")] for m in DOMAINS if m != n]),
        }
        for kind, d in sets.items():
            policy, history = sft(d, epochs=args.epochs)
            policy.save(OUT / f"{n}_{kind}.npz")
            log[f"{n}_{kind}"] = history[-1]
    (OUT / "train_log.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(json.dumps(log, indent=1))


# ---- per gap -------------------------------------------------------------------------


def gap_rows(domain: str, family: str, seed: int) -> list[dict[str, Any]]:
    """Every policy on every live gap of one episode, with full validation."""
    k_max, depth = load_repair_settings().k_max, load_repair_settings().closure_depth
    out: list[dict[str, Any]] = []

    def on_gap(site: Any, task: Any) -> None:
        dom = site.domain
        closure = relevance_closure(dom, site.at_gap, dom.task_goal(task), (), depth)
        ctx = site.gap_context(task, closure, k_max)
        validator = Validator()
        row: dict[str, Any] = {"domain": domain, "family": family, "seed": seed, "gap": task.id}
        for name in POLICIES:
            fz = featurizer(domain, name)
            info, policy = fz.info_from_ctx(ctx), weights(domain, name)
            rng = np.random.default_rng([seed, sum(map(ord, family)), len(out)])
            tried: set[tuple[str, ...]] = set()
            checks: list[int | None] = []
            for k in range(5 * TRIES):
                acts: list[GroundAction] = policy.rollout(fz, info, k_max, rng, greedy=k == 0).actions
                key = tuple(map(str, acts))
                if not acts or key in tried:
                    continue
                tried.add(key)
                verdict = validator.validate(Proposal.of(task.id, acts, name), ctx)
                checks.append(verdict.first_failed_check)
                if verdict.admitted or len(checks) >= TRIES:
                    break
            row[name] = {"first": checks[:1] == [None], "any": None in checks, "validations": len(checks)}
        out.append(row)

    if domain == "apron":
        from nshtn.domains.apron.simulation import run_episode as run_apron

        cfg, dom = _setup()
        schedule = cfg.sim.schedule.model_copy(update={"store": STORE})
        cfg = cfg.model_copy(update={"sim": cfg.sim.model_copy(update={"schedule": schedule})})
        try:
            run_apron(cfg, seed, family=load_family(FAMILIES / f"{family}.yaml"), domain=dom, on_gap=on_gap)
        except LookupError:
            pass  # no target in this bank
        except RuntimeError as exc:  # no plan before any disruption (T6 seed 34): left out, as in every arm
            if "initial plan failed" not in str(exc):
                raise
    else:
        run_episode(small(domain), family, seed, "v3", on_gap=on_gap)
    return out


def cmd_gaps(args: argparse.Namespace) -> None:
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    names = args.domains or DOMAINS
    jobs = [(n, f, s) for n in names for f in (APRON_GAPS if n == "apron" else small(n).families) for s in seeds]
    rows: list[dict[str, Any]] = []
    path = OUT / f"{args.out}.jsonl"
    marker, key = path.with_suffix(".done"), json.dumps(jobs)  # the marker names the episodes it holds
    if path.exists() and marker.exists() and marker.read_text(encoding="utf-8") == key:
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        print(f"{path} already holds these {len(jobs)} episodes (another --out runs them again)")
    else:
        parts = OUT / f"{args.out}_parts"  # one file per episode, so a failure loses nothing else
        parts.mkdir(parents=True, exist_ok=True)

        def part(job: tuple[str, str, int]) -> Path:
            return parts / f"{job[0]}_{job[1]}_{job[2]}.json"

        failed: list[tuple[tuple[str, str, int], BaseException]] = []
        with ProcessPoolExecutor(args.workers) as pool:
            futures = {pool.submit(gap_rows, *job): job for job in jobs if not part(job).exists()}
            for fut in as_completed(futures):
                try:
                    part(futures[fut]).write_text(json.dumps(fut.result()), encoding="utf-8")
                except Exception as exc:  # reported below, after the other episodes
                    failed.append((futures[fut], exc))
        if failed:
            raise RuntimeError(f"{len(failed)} episodes failed, e.g. {failed[0][0]}: {failed[0][1]!r}"[:2000])
        rows = [r for job in jobs for r in json.loads(part(job).read_text(encoding="utf-8"))]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        marker.write_text(key, encoding="utf-8")
    for n in names:
        mine = [r for r in rows if r["domain"] == n]
        for p in POLICIES:
            got = [r[p] for r in mine]
            print(
                f"{n:10} {p:8} gaps {len(got):4}  first proposal admitted {np.mean([g['first'] for g in got]):.2f}"
                f"  within {TRIES} {np.mean([g['any'] for g in got]):.2f}"
                f"  validations {np.mean([g['validations'] for g in got]):.1f}"
            )


# ---- whole episodes ----------------------------------------------------------------------

ARMS = ("static", "replan", "v3", "v3_other", "v3_ref", "naive")


def episode_rows(domain: str, family: str, seed: int) -> list[dict[str, Any]]:
    td, rows = small(domain), []
    for arm in ARMS:
        proposer: Any = None
        if arm == "v3_ref":
            proposer = ReferenceProposer(SearchConfig(node_budget=20_000), td.symmetric)
        elif arm == "v3_other":
            fz = AbstractFeaturizer(td.domain, td.symmetric)
            proposer = RLProposer(weights(domain, "other"), td.domain, seed=seed, featurizer=fz)
        row = run_episode(td, family, seed, arm.split("_")[0], proposer=proposer).row()
        rows.append(row | {"arm": arm})
    return rows


def cmd_episodes(args: argparse.Namespace) -> None:
    t0 = time.perf_counter()
    seeds = range(args.first_seed, args.first_seed + args.seeds)
    jobs = [(n, f, s) for n in SMALL for f in small(n).families for s in seeds]
    with ProcessPoolExecutor(args.workers) as pool:
        rows = [r for batch in pool.map(episode_rows, *zip(*jobs, strict=True)) for r in batch]
    path = OUT / f"{args.out}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    for n in SMALL:
        stop = small(n).must_stop
        for arm in ARMS:
            mine = [
                r
                for r in rows
                if r["domain"] == n and r["arm"] == arm and r["status"] not in ("no_target", "no_impact")
            ]
            ok = [r for r in mine if r["status"] == ("stopped" if r["family"] in stop else "completed")]
            due = [r for r in mine if r["family"] not in stop]
            on_time = sum(r["on_time"] for r in due) / max(1, sum(r["deadlines"] for r in due))
            unsafe = sum(r["status"] == "unsafe" for r in mine)
            print(f"{n:10} {arm:9} right outcome {len(ok):3}/{len(mine):3}  unsafe {unsafe:3}  on time {on_time:.2f}")
    print(f"{len(rows)} episodes in {time.perf_counter() - t0:.0f} s")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("record", cmd_record), ("train", cmd_train), ("gaps", cmd_gaps), ("episodes", cmd_episodes)):
        p = sub.add_parser(name)
        p.add_argument("--workers", type=int, default=10)
        p.add_argument("--epochs", type=int, default=8)
        p.add_argument("--domains", nargs="+", choices=DOMAINS)
        p.add_argument("--first-seed", type=int, default=20)
        p.add_argument("--seeds", type=int, default=20)
        p.add_argument("--out", default=name)
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
