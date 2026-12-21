"""The artifact archive: tracked files, raw results and a manifest with checksums (item 16).

    uv run python scripts/make_release.py            # -> dist/nshtn-artifact.zip, dist/MANIFEST.json

It packs what git tracks plus the results listed in ``RESULTS`` (schedules in runs/v33/solves are
left out: they are recomputed). Nothing is uploaded. It stops if a file holds something that looks
like an API key or an e-mail address, except the addresses of third parties in ``uv.lock``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import subprocess
import sys
import zipfile
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
RESULTS = (
    # New campaigns keep their manifests, ledgers and exact-answer cache together.
    "runs/v33_review/test/**/*.json*",
    "runs/v33_review/test/analysis.md",
    "runs/v33/test/*.json*",
    "runs/v33/test/analysis.md",
    "runs/v33/test/repeat/*.jsonl",
    "runs/v33/memory/*",
    "runs/v33/rl/*.npz",
    "runs/v33/rl/*.json*",
    "runs/v33/llm_cache/**/*.json*",
    "runs/v33/llm_cache_nvidia/**/*.json*",
    "runs/v33/rl/lofo/*",
    "runs/v33/cases/*.jsonl",
    "runs/v33/transfer/**/*",
    "runs/v33/sensitivity/*.json*",
    "runs/planners/*.json*",
    "runs/planners/ext/*.json*",
)
SECRETS = {
    "API key": re.compile(rb"gsk_[A-Za-z0-9]{8,}|nvapi-[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}"),
    "e-mail address": re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.(?:ac\.in|com|org|net|edu|in)\b"),
}
PUBLIC = {b"noreply@anthropic.com"}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def files() -> list[Path]:
    tracked = [ROOT / p for p in git("ls-files", "-z").split("\0") if p]
    found = {p for pattern in RESULTS for p in ROOT.glob(pattern) if p.is_file()}
    return sorted({p for p in tracked if p.is_file()} | found)


def findings(path: Path, data: bytes) -> list[str]:
    out = []
    for what, pattern in SECRETS.items():
        hits = {m for m in pattern.findall(data) if m not in PUBLIC}
        if hits and not (what == "e-mail address" and path.suffix in (".lock", ".png", ".pdf")):
            out.append(f"{path.relative_to(ROOT)}: {what}")  # the value itself is never printed
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only look for secrets")
    args = ap.parse_args()
    chosen, bad, sums = files(), [], {}
    for p in chosen:
        data = p.read_bytes()
        bad += findings(p, data)
        sums[p.relative_to(ROOT).as_posix()] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    if bad:
        sys.exit("not packed, remove these first:\n  " + "\n  ".join(bad))
    print(f"{len(chosen)} files, {sum(v['bytes'] for v in sums.values()) / 1e6:.0f} MB, no key and no address found")
    if args.check:
        return
    DIST.mkdir(exist_ok=True)
    manifest = {
        "commit": git("rev-parse", "HEAD").strip(),
        "uncommitted_changes": bool(git("status", "--porcelain").strip()),
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
        "packages": {d.metadata["Name"]: d.version for d in sorted(distributions(), key=lambda d: d.metadata["Name"])},
        "seeds": {"development": "0-4", "training": "5-19", "test": "20-39"},
        "files": sums,
    }
    text = json.dumps(manifest, indent=1)
    (DIST / "MANIFEST.json").write_text(text, encoding="utf-8")
    out = DIST / "nshtn-artifact.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("nshtn/MANIFEST.json", text)
        for p in chosen:
            z.write(p, f"nshtn/{p.relative_to(ROOT).as_posix()}")
    print(out.relative_to(ROOT), f"{out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
