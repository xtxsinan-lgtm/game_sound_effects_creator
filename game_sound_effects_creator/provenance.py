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


def _extract_manifest_ai_cues(manifest_data: dict[str, Any]) -> dict[str, list[str]]:
    """Extract `{cue_id: [rel_src, ...]}` for AI SFX entries from either `sounds` or `cues` manifests."""
    out: dict[str, list[str]] = {}
    if isinstance(manifest_data.get("cues"), dict):
        sources_map = manifest_data.get("sources") if isinstance(manifest_data.get("sources"), dict) else {}
        for cid, entry in manifest_data["cues"].items():
            if not isinstance(entry, dict):
                continue
            variants = entry.get("variants") or []
            is_ai = str(entry.get("source_kind") or entry.get("source") or "") == "ai_sfx"
            if not is_ai:
                for v in variants:
                    if isinstance(v, dict):
                        sid = str(v.get("source") or "")
                        if sid in sources_map and str(sources_map[sid].get("source_kind") or "") == "ai_sfx":
                            is_ai = True
                            break
            if is_ai:
                out[cid] = [str(v.get("src") if isinstance(v, dict) else v) for v in variants]
    elif isinstance(manifest_data.get("sounds"), dict):
        for cid, entry in manifest_data["sounds"].items():
            if not isinstance(entry, dict):
                continue
            if str(entry.get("source") or entry.get("source_kind") or "") == "ai_sfx":
                out[cid] = [str(x) for x in (entry.get("files") or [])]
    return out


def validate_ai_sfx_ledger(
    ledger_path: Path,
    *,
    manifest_path: Path | None = None,
    base_dir: Path | None = None,
    credits_path: Path | None = None,
    internal_host_markers: tuple[str, ...] = (".corp.",),
) -> dict[str, Any]:
    """Validate cue-grouped (`cues`) or flat (`assets`) AI SFX ledgers, SHA-256 parity & privacy hygiene."""
    ledger_path = Path(ledger_path)
    errors: list[str] = []
    warnings: list[str] = []
    if not ledger_path.is_file():
        return {"ok": False, "schema": "missing", "checked_entries": 0, "checked_files": 0, "errors": [f"missing ledger {ledger_path}"], "warnings": []}

    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    root = Path(base_dir) if base_dir else (Path(manifest_path).parent if manifest_path else ledger_path.parent)
    manifest_data: dict[str, Any] | None = None
    manifest_ai_cues: dict[str, list[str]] = {}
    if manifest_path and Path(manifest_path).is_file():
        m_text = Path(manifest_path).read_text(encoding="utf-8")
        for marker in internal_host_markers:
            if marker in m_text:
                errors.append(f"client manifest {manifest_path.name} exposes internal hostname marker {marker!r} (keep exact host only in private ledger)")
        manifest_data = json.loads(m_text)
        manifest_ai_cues = _extract_manifest_ai_cues(manifest_data)

    if credits_path and Path(credits_path).is_file():
        c_text = Path(credits_path).read_text(encoding="utf-8")
        for marker in internal_host_markers:
            if marker in c_text:
                errors.append(f"client credits {credits_path.name} exposes internal hostname marker {marker!r}")

    checked_entries = 0
    checked_files = 0
    rerender_needed: list[str] = []

    if isinstance(ledger.get("cues"), dict):
        schema_kind = "cues"
        cues = ledger["cues"]
        for cid, entry in sorted(cues.items()):
            checked_entries += 1
            if not isinstance(entry, dict):
                errors.append(f"{cid}: ledger cue entry must be an object")
                continue
            if not str(entry.get("model") or "").strip():
                errors.append(f"{cid}: missing model provenance")
            if not str(entry.get("host") or entry.get("provider") or "").strip():
                errors.append(f"{cid}: missing host/provider provenance")
            prompt = str(entry.get("prompt") or "").strip()
            if len(prompt) < 24:
                errors.append(f"{cid}: missing or too-short verbatim prompt (< 24 chars)")
            status = str(entry.get("commercial_release_status") or "")
            if entry.get("needs_commercial_rerender") or "requires_public_paid_api" in status:
                rerender_needed.append(cid)
            l_vars = entry.get("variants") or []
            if not isinstance(l_vars, list) or not l_vars:
                errors.append(f"{cid}: ledger entry has no variants")
                continue
            if manifest_data is not None:
                if cid not in manifest_ai_cues:
                    errors.append(f"{cid}: listed in ledger but not an active ai_sfx cue in manifest")
                else:
                    l_srcs = [str(v.get("src") or "") for v in l_vars if isinstance(v, dict)]
                    if l_srcs != manifest_ai_cues[cid]:
                        errors.append(f"{cid}: ledger variants {l_srcs} diverge from manifest {manifest_ai_cues[cid]}")
            for v in l_vars:
                if not isinstance(v, dict) or not v.get("src"):
                    errors.append(f"{cid}: malformed variant object (missing 'src')")
                    continue
                rel = str(v["src"])
                fp = root / rel
                exp_full = str(v.get("sha256") or "")
                exp_16 = str(v.get("sha256_16") or "")
                if not fp.is_file():
                    if base_dir or manifest_path:
                        errors.append(f"{cid}: missing file on disk {rel}")
                    continue
                checked_files += 1
                got = sha256_file(fp)
                if exp_full and got != exp_full:
                    errors.append(f"{cid}/{rel}: sha256 mismatch ({got[:16]} != {exp_full[:16]})")
                elif exp_16 and got[:16] != exp_16:
                    errors.append(f"{cid}/{rel}: sha256_16 mismatch ({got[:16]} != {exp_16})")
                elif not exp_full and not exp_16:
                    warnings.append(f"{cid}/{rel}: missing sha256 / sha256_16 digest")

        if manifest_data is not None:
            for cid in sorted(manifest_ai_cues):
                if cid not in cues:
                    errors.append(f"{cid}: active ai_sfx cue in manifest missing from ledger")
    elif isinstance(ledger.get("assets"), dict):
        schema_kind = "assets"
        for rel, entry in sorted(ledger["assets"].items()):
            checked_entries += 1
            if not isinstance(entry, dict):
                errors.append(f"{rel}: ledger asset entry must be an object")
                continue
            sk = str(entry.get("source_kind") or "")
            if sk.startswith("ai_"):
                if not str(entry.get("model") or "").strip():
                    errors.append(f"{rel}: missing model provenance")
                if len(str(entry.get("prompt") or "").strip()) < 24:
                    errors.append(f"{rel}: missing verbatim prompt (< 24 chars)")
            if entry.get("needs_commercial_rerender"):
                rerender_needed.append(rel)
            fp = root / rel
            if fp.is_file():
                checked_files += 1
                exp = str(entry.get("sha256") or "")
                if exp and sha256_file(fp) != exp:
                    errors.append(f"{rel}: sha256 mismatch")
    else:
        schema_kind = "unknown"
        errors.append("ledger JSON must contain a top-level 'cues' or 'assets' object")

    return {
        "ok": len(errors) == 0,
        "schema": schema_kind,
        "checked_entries": checked_entries,
        "checked_files": checked_files,
        "rerender_needed_count": len(rerender_needed),
        "rerender_needed": sorted(rerender_needed),
        "errors": errors,
        "warnings": warnings,
    }
