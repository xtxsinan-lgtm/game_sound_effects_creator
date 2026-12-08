#!/usr/bin/env python3
"""Install, verify, or uninstall the `game-sound-effects-creator` Agent Skill.

Examples:
  python3 install.py                                  # symlink into ~/.gemini/config/skills/
  python3 install.py --copy                           # copy into ~/.gemini/config/skills/
  python3 install.py --target /path/to/my-game --copy # copy into <repo>/.agents/skills/
  python3 install.py --verify                         # verify installation status
  python3 install.py --uninstall                      # remove installed skill entry
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SKILL_NAME = "game-sound-effects-creator"
REPO_ROOT = Path(__file__).resolve().parent
SRC_DIR = REPO_ROOT / "skills" / SKILL_NAME
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "*.tmp")


def resolve_parent(args: argparse.Namespace) -> Path:
    if args.skills_dir:
        return Path(args.skills_dir).expanduser().resolve()
    if args.target:
        t = Path(args.target).expanduser().resolve()
        if not t.is_dir():
            raise FileNotFoundError(f"Target repository not found: {t}")
        return t / ".agents" / "skills"
    return Path.home() / ".gemini" / "config" / "skills"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"Install or verify the {SKILL_NAME} Agent Skill")
    ap.add_argument("--target", default="", help="Install into <repo>/.agents/skills/")
    ap.add_argument("--skills-dir", default="", help="Explicit parent skills directory")
    ap.add_argument("--copy", action="store_true", help="Copy files instead of symlinking")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args(argv)

    if not (SRC_DIR / "SKILL.md").is_file():
        print(f"[FAIL] Bundled skill missing at {SRC_DIR}", file=sys.stderr)
        return 1

    parent = resolve_parent(args)
    dst = parent / SKILL_NAME

    if args.verify:
        ok = (dst / "SKILL.md").is_file()
        kind = "symlink" if dst.is_symlink() else ("dir" if dst.is_dir() else "missing")
        print(f"[{'OK' if ok else 'MISS'}] {dst} ({kind})")
        return 0 if ok else 1

    if args.uninstall:
        if args.dry_run:
            print(f"[DRY-RUN] would remove {dst}")
            return 0
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        elif dst.is_dir():
            shutil.rmtree(dst)
        print(f"[OK] Removed {dst}")
        return 0

    mode = "copy" if args.copy else "symlink"
    if args.dry_run:
        print(f"[DRY-RUN] would {mode} {SRC_DIR} -> {dst}")
        return 0

    parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink() or dst.is_file():
        dst.unlink()
    elif dst.is_dir():
        shutil.rmtree(dst)
    if args.copy:
        shutil.copytree(SRC_DIR, dst, ignore=IGNORE)
    else:
        dst.symlink_to(SRC_DIR, target_is_directory=True)
    print(f"[OK] Installed {SKILL_NAME} ({mode}) -> {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
