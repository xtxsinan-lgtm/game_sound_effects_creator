"""Unified CLI for `game_sound_effects_creator` (`gsfx.py`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analyzer import build_contact_sheet, inspect_clip
from .audition import write_audition_html
from .bank_audit import audit_sfx_bank
from .omni_runner import parse_endpoints, run_batch_api, run_batch_chrome
from .prompt_lint import lint_manifest, load_manifest_tasks
from .provenance import install_selected_keys, validate_ai_sfx_ledger
from .qa import format_markdown_table, measure_manifest, validate_bank
from .server import serve_directory
from .slicer import batch_slice
from .venue_audio import validate_venue_audio_config


def _filter_tasks(tasks: list[dict], tiers: str, only: str) -> list[dict]:
    wt = {x.strip().upper() for x in tiers.split(",") if x.strip()} if tiers else set()
    wi = {x.strip() for x in only.split(",") if x.strip()} if only else set()
    return [t for t in tasks if (not wt or str(t.get("tier", "P0")).upper() in wt) and (not wi or str(t.get("id")) in wi)]


def cmd_lint(args: argparse.Namespace) -> int:
    findings = lint_manifest(Path(args.manifest), max_model_dur_s=args.max_dur)
    errs = [f for f in findings if f.level == "ERROR"]
    warns = [f for f in findings if f.level == "WARN"]
    for f in findings:
        print(f"[{f.level}] {f.task_id:18} {f.code}: {f.message}")
    print(f"Lint summary: {len(errs)} error(s), {len(warns)} warning(s)")
    if errs or (args.strict and warns):
        return 1
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    findings = lint_manifest(Path(args.manifest), max_model_dur_s=args.max_dur)
    errs = [f for f in findings if f.level == "ERROR"]
    if errs and not args.skip_lint:
        for f in errs:
            print(f"[ERROR] {f.task_id}: {f.code}: {f.message}", file=sys.stderr)
        print("[FAIL] Fix lint errors before spending quota (or pass --skip-lint).", file=sys.stderr)
        return 1
    _meta, tasks = load_manifest_tasks(Path(args.manifest))
    tasks = _filter_tasks(tasks, args.tiers, args.only)
    force = {x.strip() for x in args.force.split(",") if x.strip()}
    if args.backend == "api":
        run_batch_api(tasks, Path(args.out), model=args.model, force_ids=force)
    else:
        eps = parse_endpoints(args.endpoints)
        run_batch_chrome(tasks, Path(args.out), endpoints=eps, workers=args.workers, retries=args.retries, force_ids=force)
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    raw_dir = Path(args.dir)
    task_map = {}
    if args.manifest:
        _meta, tasks = load_manifest_tasks(Path(args.manifest))
        task_map = {str(t["id"]): t for t in tasks}
    files = sorted(p for p in raw_dir.iterdir() if p.is_file() and p.suffix.lower() in (".mp4", ".m4a", ".wav", ".mp3", ".flac", ".ogg"))
    report = {}
    flagged = 0
    for p in files:
        t = task_map.get(p.stem, {})
        if args.only and p.stem not in {x.strip() for x in args.only.split(",")}:
            continue
        is_loop = bool(t.get("loop", p.stem.startswith(("bed_", "amb_"))))
        res = inspect_clip(
            p,
            expected_hits=None if is_loop else t.get("hits"),
            expected_dur_s=t.get("duration"),
            is_loop=is_loop,
            allow_tonal=bool(t.get("allow_tonal", t.get("qa_class") == "hero")),
            no_voice=bool(t.get("no_voice", True)),
        )
        report[p.stem] = res
        if res["flags"]:
            flagged += 1
        fl_str = f"  !! {','.join(res['flags'])}" if res["flags"] else ""
        hit_str = "LOOP" if is_loop else str([h["onset_s"] for h in res["hits"]])
        print(f"{p.stem:18} {res['duration_s']:4.1f}s pk={res['peak']:.2f} lf={res['lufs']:5.1f} mid={res['bands_db']['mid_300_6k']:5.1f} |{res['envelope']}| {hit_str}{fl_str}")
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Inspected {len(report)} file(s); flagged={flagged}")
    return 1 if (args.fail_on_flags and flagged > 0) else 0


def cmd_contact_sheet(args: argparse.Namespace) -> int:
    raw_dir = Path(args.dir)
    vids = sorted(raw_dir.glob("*.mp4"))
    if args.only:
        want = {x.strip() for x in args.only.split(",")}
        vids = [v for v in vids if v.stem in want]
    out = build_contact_sheet(vids, Path(args.out), cols=args.cols)
    print(f"[OK] Wrote contact sheet -> {out} ({len(vids)} videos)")
    return 0


def cmd_slice(args: argparse.Namespace) -> int:
    _meta, tasks = load_manifest_tasks(Path(args.manifest))
    tasks = _filter_tasks(tasks, args.tiers, args.only)
    raw_dir = Path(args.raw_dir)
    sum_path = raw_dir / "run_summary.json"
    run_sum = json.loads(sum_path.read_text(encoding="utf-8")) if sum_path.is_file() else None
    manifest, reports = batch_slice(
        tasks, raw_dir, Path(args.out),
        baseline_manifest=Path(args.baseline_manifest) if args.baseline_manifest else None,
        baseline_dir=Path(args.baseline_dir) if args.baseline_dir else None,
        allow_pitch_fill=args.allow_pitch_fill,
        run_summary=run_sum,
    )
    flagged = {k: v["flags"] for k, v in reports.items() if v.get("flags")}
    print(f"[OK] Sliced {len(manifest['sounds'])} key(s) -> {args.out} (flagged={len(flagged)})")
    for k, fl in sorted(flagged.items()):
        print(f"  [FLAG] {k}: {', '.join(fl)}")
    return 0


def cmd_qa(args: argparse.Namespace) -> int:
    specs = None
    if args.specs:
        _meta, tasks = load_manifest_tasks(Path(args.specs))
        specs = {str(t["id"]): t for t in tasks}
    errs, nm = validate_bank(Path(args.manifest), base_dir=Path(args.base_dir) if args.base_dir else None, specs=specs, no_voice=not args.allow_voice)
    om = measure_manifest(Path(args.old_manifest), Path(args.old_base_dir) if args.old_base_dir else None) if args.old_manifest else None
    flags_map = None
    if args.slice_report and Path(args.slice_report).is_file():
        sr_data = json.loads(Path(args.slice_report).read_text(encoding="utf-8"))
        flags_map = {k: v.get("flags", []) for k, v in sr_data.items()}
    if args.json_out and nm:
        Path(args.json_out).write_text(json.dumps({"keys": nm, "old_keys": om or {}, "errors": errs}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if nm and (args.table or args.md_out):
        md = format_markdown_table(nm, om, flags_map)
        if args.md_out:
            Path(args.md_out).write_text(md, encoding="utf-8")
        if args.table:
            print(md)
    if errs:
        for e in errs:
            print(f"[FAIL] {e}", file=sys.stderr)
        return 1
    print(f"[OK] QA passed: {len(nm)} key(s) within thresholds")
    return 0


def cmd_audition(args: argparse.Namespace) -> int:
    metrics = None
    if args.metrics and Path(args.metrics).is_file():
        raw = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
        metrics = raw.get("keys", raw)
    else:
        nm_p = Path(args.manifest) if args.manifest else Path(args.dir) / "manifest.json"
        if nm_p.is_file():
            metrics = measure_manifest(nm_p, Path(args.dir))
    flags_map = None
    if args.slice_report and Path(args.slice_report).is_file():
        sr_data = json.loads(Path(args.slice_report).read_text(encoding="utf-8"))
        flags_map = {k: v.get("flags", []) for k, v in sr_data.items()}
    out = write_audition_html(
        Path(args.dir), Path(args.out),
        new_manifest=Path(args.manifest) if args.manifest else None,
        old_dir=Path(args.old_dir) if args.old_dir else None,
        old_manifest=Path(args.old_manifest) if args.old_manifest else None,
        metrics=metrics, flags_map=flags_map,
        bench_id=args.id or "", title=args.title, subtitle=args.subtitle,
    )
    print(f"[OK] Wrote audition bench -> {out}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    serve_directory(Path(args.root), port=args.port, host=args.host)
    return 0


def cmd_install_assets(args: argparse.Namespace) -> int:
    keys = [x.strip() for x in args.keys.split(",") if x.strip()]
    vmap = json.loads(args.variant_map) if args.variant_map else None
    copied = install_selected_keys(
        Path(args.src), Path(args.dst), keys,
        source_label=args.source_label, variant_map=vmap,
        backup_dir=Path(args.backup) if args.backup else None,
    )
    print(f"[OK] Installed {len(copied)} file(s) across {len(keys)} key(s) into {args.dst}")
    return 0


def cmd_audit_bank(args: argparse.Namespace) -> int:
    res = audit_sfx_bank(
        Path(args.manifest),
        base_dir=Path(args.base_dir) if args.base_dir else None,
        max_disk_mb=args.max_disk_mb,
        max_ram_mb=args.max_ram_mb,
        ceiling_dbtp=args.ceiling_dbtp,
    )
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if res["ok"] else 1


def cmd_audit_ledger(args: argparse.Namespace) -> int:
    res = validate_ai_sfx_ledger(
        Path(args.ledger),
        manifest_path=Path(args.manifest) if args.manifest else None,
        base_dir=Path(args.base_dir) if args.base_dir else None,
        credits_path=Path(args.credits) if args.credits else None,
    )
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if res["ok"] else 1


def cmd_audit_venue(args: argparse.Namespace) -> int:
    res = validate_venue_audio_config(
        Path(args.venues),
        manifest_path=Path(args.manifest) if args.manifest else None,
        story_audio_path=Path(args.story_audio) if args.story_audio else None,
        require_native_cues=args.require_native,
    )
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if res["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gsfx", description="Self-auditing game sound effects production CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("lint", help="Lint task manifest & prompts before generation")
    sp.add_argument("manifest")
    sp.add_argument("--strict", action="store_true")
    sp.add_argument("--max-dur", type=float, default=15.0)
    sp.set_defaults(fn=cmd_lint)

    sp = sub.add_parser("generate", help="Generate raw native-audio Foley MP4 clips")
    sp.add_argument("manifest")
    sp.add_argument("--out", required=True)
    sp.add_argument("--backend", choices=("chrome", "api"), default="chrome")
    sp.add_argument("--endpoints", default="", help="Comma-separated host/model pairs")
    sp.add_argument("--model", default="gemini-omni-1.2-flash")
    sp.add_argument("--workers", type=int, default=2)
    sp.add_argument("--retries", type=int, default=1)
    sp.add_argument("--tiers", default="")
    sp.add_argument("--only", default="")
    sp.add_argument("--force", default="")
    sp.add_argument("--max-dur", type=float, default=15.0)
    sp.add_argument("--skip-lint", action="store_true")
    sp.set_defaults(fn=cmd_generate)

    sp = sub.add_parser("inspect", help="Self-audit raw clips (ASCII envelope, hits, bleed flags)")
    sp.add_argument("dir")
    sp.add_argument("--manifest", default="")
    sp.add_argument("--only", default="")
    sp.add_argument("--out", default="")
    sp.add_argument("--fail-on-flags", action="store_true")
    sp.set_defaults(fn=cmd_inspect)

    sp = sub.add_parser("contact-sheet", help="Build JPEG thumbnail grid of raw MP4 Foley scenes")
    sp.add_argument("dir")
    sp.add_argument("--out", required=True)
    sp.add_argument("--only", default="")
    sp.add_argument("--cols", type=int, default=5)
    sp.set_defaults(fn=cmd_contact_sheet)

    sp = sub.add_parser("slice", help="Auto-slice, tile 36s seamless loops, and BS.1770 master")
    sp.add_argument("manifest")
    sp.add_argument("--raw-dir", required=True)
    sp.add_argument("--out", required=True)
    sp.add_argument("--baseline-manifest", default="")
    sp.add_argument("--baseline-dir", default="")
    sp.add_argument("--tiers", default="")
    sp.add_argument("--only", default="")
    sp.add_argument("--allow-pitch-fill", action="store_true")
    sp.set_defaults(fn=cmd_slice)

    sp = sub.add_parser("qa", help="Run fail-closed objective QA gate on manifest.json")
    sp.add_argument("manifest")
    sp.add_argument("--base-dir", default="")
    sp.add_argument("--specs", default="")
    sp.add_argument("--old-manifest", default="")
    sp.add_argument("--old-base-dir", default="")
    sp.add_argument("--slice-report", default="")
    sp.add_argument("--json-out", default="")
    sp.add_argument("--md-out", default="")
    sp.add_argument("--table", action="store_true")
    sp.add_argument("--allow-voice", action="store_true")
    sp.set_defaults(fn=cmd_qa)

    sp = sub.add_parser("audition", help="Generate standalone Old-vs-New HTML5 A/B audition page")
    sp.add_argument("--dir", required=True)
    sp.add_argument("--manifest", default="")
    sp.add_argument("--old-dir", default="")
    sp.add_argument("--old-manifest", default="")
    sp.add_argument("--metrics", default="")
    sp.add_argument("--slice-report", default="")
    sp.add_argument("--id", default="")
    sp.add_argument("--title", default="SFX Audition & Old/New A/B Bench")
    sp.add_argument("--subtitle", default="Manifest-calibrated loudness · Round-Robin · Multi-layer loop mixer")
    sp.add_argument("--out", required=True)
    sp.set_defaults(fn=cmd_audition)

    sp = sub.add_parser("serve", help="Start no-cache HTTP 206 Byte-Range local preview server")
    sp.add_argument("port", type=int, nargs="?", default=8795)
    sp.add_argument("--root", default=".")
    sp.add_argument("--host", default="127.0.0.1")
    sp.set_defaults(fn=cmd_serve)

    sp = sub.add_parser("install-assets", help="Copy approved 1:1 keys into production SFX dir")
    sp.add_argument("--src", required=True)
    sp.add_argument("--dst", required=True)
    sp.add_argument("--keys", required=True, help="Comma-separated approved keys")
    sp.add_argument("--source-label", default="ai_sfx")
    sp.add_argument("--variant-map", default="", help='Optional JSON e.g. {"drum":[2,3]}')
    sp.add_argument("--backup", default="")
    sp.set_defaults(fn=cmd_install_assets)

    sp = sub.add_parser("audit-bank", help="Audit SFX bank for 4x true-peak dBTP, DC offset, clone variants, memory budget & Steam disclosure")
    sp.add_argument("manifest")
    sp.add_argument("--base-dir", default="")
    sp.add_argument("--max-disk-mb", type=float, default=None)
    sp.add_argument("--max-ram-mb", type=float, default=None)
    sp.add_argument("--ceiling-dbtp", type=float, default=-0.95)
    sp.add_argument("--json-out", default="")
    sp.set_defaults(fn=cmd_audit_bank)

    sp = sub.add_parser("audit-ledger", help="Validate cue- or asset-level AI SFX provenance ledger, SHA-256 parity & privacy hygiene")
    sp.add_argument("ledger")
    sp.add_argument("--manifest", default="")
    sp.add_argument("--base-dir", default="")
    sp.add_argument("--credits", default="")
    sp.add_argument("--json-out", default="")
    sp.set_defaults(fn=cmd_audit_ledger)

    sp = sub.add_parser("audit-venue", help="Validate 5-layer anti-fatigue venues.json (+ optional story_audio.json & manifest.json)")
    sp.add_argument("venues")
    sp.add_argument("--manifest", default="")
    sp.add_argument("--story-audio", default="")
    sp.add_argument("--require-native", action="store_true")
    sp.add_argument("--json-out", default="")
    sp.set_defaults(fn=cmd_audit_venue)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    raise SystemExit(main())
