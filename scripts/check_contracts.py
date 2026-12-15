"""Catalog validator, linter, and isolated per-contract pytest runner for TeamworkBench."""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import tomllib

from loop.store import read_contract_params

ROOT = pathlib.Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "catalog.json"
VALID_STATUS = {"verified", "draft", "skeleton"}
VALID_REVIEW = {
    "panel_verified",
    "human_verified",
    "panel_draft",
    "single_model_draft",
    "unstarted",
}


def load_catalog() -> list[dict]:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def cmd_status() -> int:
    entries = load_catalog()
    counts = {s: sum(1 for e in entries if e["status"] == s) for s in ("verified", "draft", "skeleton")}
    print(
        f"TeamworkBench: {len(entries)} contracts "
        f"({counts['verified']} verified, {counts['draft']} draft, {counts['skeleton']} skeleton)\n"
    )
    print(f"{'#':>2}  {'Status':<10} {'Review':<19} {'Contract ID':<35} Title")
    print("-" * 104)
    for e in entries:
        print(f"{e['number']:>2}  {e['status']:<10} {e['review']:<19} {e['id']:<35} {e['title']}")
    return 0


def cmd_validate() -> int:
    entries = load_catalog()
    errors: list[str] = []
    seen_ids: set[str] = set()
    expected_dirs: set[pathlib.Path] = set()

    for e in entries:
        cid = e["id"]
        if cid in seen_ids:
            errors.append(f"duplicate catalog id: {cid}")
        seen_ids.add(cid)

        cdir = ROOT / e["path"]
        expected_dirs.add(cdir.resolve())
        for req in ("contract.toml", "contract.py", "test_contract.py", "README.md"):
            if not (cdir / req).is_file():
                errors.append(f"{cid}: missing {req}")

        toml_path = cdir / "contract.toml"
        if not toml_path.is_file():
            continue
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        meta = data.get("contract", {})
        if meta.get("id") != cid:
            errors.append(f"{cid}: contract.toml id={meta.get('id')!r} != catalog id")
        if meta.get("status") != e["status"] or meta.get("status") not in VALID_STATUS:
            errors.append(f"{cid}: invalid/mismatched status {meta.get('status')!r}")
        if meta.get("review") != e["review"] or meta.get("review") not in VALID_REVIEW:
            errors.append(f"{cid}: invalid/mismatched review {meta.get('review')!r}")
        if int(meta.get("number", -1)) != int(e["number"]):
            errors.append(f"{cid}: contract.toml number mismatch")
        try:
            read_contract_params(cdir)
        except ValueError as exc:
            errors.append(f"{cid}: loop read_contract_params failed: {exc}")

    # Ensure no stray contract.toml exists outside catalog.json
    actual_dirs = {p.parent.resolve() for p in (ROOT / "contracts").rglob("contract.toml")}
    for stray in sorted(actual_dirs - expected_dirs):
        errors.append(f"untracked contract directory not in catalog.json: {stray.relative_to(ROOT)}")

    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"OK: validated {len(entries)} catalog entries and manifests.")
    return 0


def cmd_lint() -> int:
    entries = load_catalog()
    failed: list[str] = []
    root_res = subprocess.run([sys.executable, "-m", "ruff", "check", "scripts", "tests"], cwd=ROOT)
    if root_res.returncode != 0:
        failed.append("root(scripts,tests)")
    for e in entries:
        cdir = ROOT / e["path"]
        res = subprocess.run([sys.executable, "-m", "ruff", "check", "."], cwd=cdir)
        if res.returncode != 0:
            failed.append(e["id"])
    if failed:
        print(f"LINT FAILED: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"OK: ruff clean across root + all {len(entries)} contract directories.")
    return 0


def cmd_test(status_filter: str, contract_id: str | None) -> int:
    entries = load_catalog()
    if contract_id:
        selected = [e for e in entries if e["id"] == contract_id or e["number"] == contract_id]
        if not selected:
            print(f"ERROR: unknown contract {contract_id!r}", file=sys.stderr)
            return 2
    elif status_filter == "all":
        selected = [e for e in entries if e["status"] in {"verified", "draft"}]
    else:
        selected = [e for e in entries if e["status"] == status_filter]

    failed: list[str] = []
    for e in selected:
        cdir = ROOT / e["path"]
        print(f"=== {e['number']} {e['id']} [{e['status']}] ===")
        res = subprocess.run(
            [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", "--tb=short"],
            cwd=cdir,
        )
        if res.returncode != 0:
            failed.append(e["id"])
    if failed:
        print(f"\nTESTS FAILED ({len(failed)}): {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"\nOK: passed isolated pytest suites for {len(selected)} contract(s).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TeamworkBench catalog and test runner.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("validate")
    sub.add_parser("lint")
    tp = sub.add_parser("test")
    tp.add_argument("--status", choices=("verified", "draft", "skeleton", "all"), default="all")
    tp.add_argument("--contract", default=None)
    args = parser.parse_args()
    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "validate":
        return cmd_validate()
    if args.cmd == "lint":
        return cmd_lint()
    return cmd_test(args.status, args.contract)


if __name__ == "__main__":
    raise SystemExit(main())
