"""Repository-level integrity checks for TeamworkBench."""
from __future__ import annotations

import json
import pathlib
import tomllib

from loop.store import read_contract_params

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_catalog_has_all_36_contracts_in_order() -> None:
    entries = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    assert len(entries) == 36
    assert [e["number"] for e in entries] == [f"{i:02d}" for i in range(1, 37)]


def test_every_contract_manifest_matches_catalog_and_loop_loader() -> None:
    entries = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    for entry in entries:
        cdir = ROOT / entry["path"]
        assert cdir.is_dir(), entry["id"]
        for name in ("contract.toml", "contract.py", "test_contract.py", "README.md"):
            assert (cdir / name).is_file(), f"{entry['id']} missing {name}"
        toml_data = tomllib.loads((cdir / "contract.toml").read_text(encoding="utf-8"))
        meta = toml_data["contract"]
        assert meta["id"] == entry["id"]
        assert meta["status"] == entry["status"]
        assert meta["review"] == entry["review"]
        assert int(meta["number"]) == int(entry["number"])
        read_contract_params(cdir)


def test_status_breakdown_is_explicit() -> None:
    entries = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
    statuses = {e["status"] for e in entries}
    assert statuses <= {"verified", "draft", "skeleton"}
    verified = [e["id"] for e in entries if e["status"] == "verified"]
    assert "classics/lmsr_prediction_market" in verified
