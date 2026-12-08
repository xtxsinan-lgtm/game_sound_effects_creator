"""Safe in-place asset installer & SHA-256 prompt provenance ledger helper."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def should_skip_cc0_overwrite(existing_entry: dict[str, Any] | None, *, explicit_key: bool = False) -> bool:
    """Protect approved `ai_sfx` / `licensed` entries during bulk CC0/DSP rebuilds."""
    if explicit_key or not existing_entry:
        return False
    return str(existing_entry.get("source", "")) in ("ai_sfx", "licensed")


def record_ledger_entry(
    ledger_path: Path,
    *,
    rel_asset_path: str,
    abs_asset_path: Path,
    source_kind: str,
    model: str = "",
    prompt: str = "",
    decision_ref: str = "",
    params: dict[str, Any] | None = None,
    note: str = "",
    needs_commercial_rerender: bool = False,
) -> dict[str, Any]:
    """Upsert an exact provenance entry into a sorted JSON prompt ledger."""
    if source_kind.startswith("ai_") and len(prompt.strip()) < 24:
        raise ValueError(f"AI asset '{rel_asset_path}' requires exact verbatim prompt (>= 24 chars).")
    if ledger_path.is_file():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    else:
        ledger = {"version": 1, "assets": {}}
    assets = ledger.setdefault("assets", ledger)
    entry: dict[str, Any] = {
        "media_type": "audio",
        "sha256": sha256_file(abs_asset_path),
        "source_kind": source_kind,
        "prompt_status": "exact" if source_kind.startswith("ai_") else "non_ai",
    }
    if model:
        entry["model"] = model
    if prompt:
        entry["prompt"] = prompt.strip()
    if decision_ref:
        entry["decision_ref"] = decision_ref
    if params:
        entry["params"] = params
    if note:
        entry["note"] = note
    if needs_commercial_rerender:
        entry["needs_commercial_rerender"] = True

    assets[rel_asset_path] = entry
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return entry


def install_selected_keys(
    src_dir: Path,
    dst_dir: Path,
    keys: list[str],
    *,
    source_label: str = "ai_sfx",
    variant_map: dict[str, list[int]] | None = None,
    backup_dir: Path | None = None,
) -> list[str]:
    """Copy approved keys from candidate `src_dir` into prod `dst_dir` keeping exact 1:1 filenames."""
    src_m = json.loads((src_dir / "manifest.json").read_text(encoding="utf-8"))["sounds"]
    dst_m_path = dst_dir / "manifest.json"
    dst_data = json.loads(dst_m_path.read_text(encoding="utf-8"))
    dst_sounds = dst_data["sounds"]
    copied: list[str] = []

    for k in keys:
        if k not in src_m:
            raise KeyError(f"Candidate key '{k}' not found in {src_dir / 'manifest.json'}")
        if k not in dst_sounds:
            raise KeyError(f"Destination key '{k}' not found in {dst_m_path}")
        se = src_m[k]
        de = dst_sounds[k]
        src_files = se["files"]
        dst_files = de["files"]
        picks = (variant_map or {}).get(k) or list(range(1, len(dst_files) + 1))
        if len(picks) != len(dst_files):
            raise ValueError(f"{k}: picked {len(picks)} variant(s), destination expects {len(dst_files)}")
        for pi, d_rel in zip(picks, dst_files):
            s_rel = src_files[pi - 1]
            s_fp = src_dir / s_rel
            d_fp = dst_dir / d_rel
            if backup_dir and d_fp.is_file():
                b_fp = backup_dir / d_rel
                b_fp.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(d_fp, b_fp)
            d_fp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s_fp, d_fp)
            copied.append(d_rel)
        updated = dict(de)
        updated["duration"] = se["duration"]
        updated["gain"] = se["gain"]
        updated["lufs"] = se.get("lufs", de.get("lufs"))
        updated["source"] = source_label
        if se.get("loop"):
            updated["loopStart"] = se["loopStart"]
            updated["loopEnd"] = se["loopEnd"]
        dst_sounds[k] = updated

    dst_m_path.write_text(json.dumps(dst_data, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return copied
