"""Pre-generation manifest & prompt linter (prevents wasted video/audio quota).

Distilled directly from production SFX runs:
  1. Never send short 1-3 s Foley or military signal cues to music models (e.g. Lyria).
  2. Anchor every video-native-audio prompt with explicit physical dry Foley language.
  3. Enforce anti-music & anti-voice clauses plus unmanned/silent framing when `no_voice=true`.
  4. Verify multi-hit timestamp arithmetic fits cleanly inside `duration` with >= 1.2 s spacing.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MUSIC_MODEL_RE = re.compile(r"\b(lyria|suno|udio)\b", re.I)
DRY_ANCHOR_RE = re.compile(r"\b(foley|field[- ]recorded|(?:field|nature|woodland|outdoor|desert|alpine|oasis)\s+recording|close[- ]miked|unamplified|acoustic)\b", re.I)
NO_MUSIC_RE = re.compile(r"\b(zero|no)\s+(background\s+)?music\b", re.I)
NO_VOICE_RE = re.compile(r"\b(zero|no)\s+(human\s+)?(voice|voices|shout|shouts|vocal|vocals|dialogue)\b", re.I)
SILENT_FRAME_RE = re.compile(
    r"\b(no people|unmanned|deserted|empty|mouths? (closed|not visible)|only a |showing only|bare hands|"
    r"two fingertips|a hand lifts|no riders|no shouting riders|silent|lower legs|macro close-up|nature shot|wooden mallets?)\b",
    re.I,
)
TIMESTAMP_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*s\b")
VALID_CLASSES = {
    "impact", "heavy", "release", "texture", "light", "voice", "hero",
    "ui_click", "loop", "ambience", "accent",
}
FLOW_PROVIDERS = {"flow", "google_flow", "google-flow"}
FLOW_MAX_DURATION_S = 10.0


@dataclass
class LintFinding:
    task_id: str
    level: str   # "ERROR" | "WARN"
    code: str
    message: str


def load_manifest_tasks(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {}, data
    if isinstance(data, dict) and isinstance(data.get("tasks"), list):
        return data, data["tasks"]
    raise ValueError(f"Expected JSON list or object with 'tasks' list in {path}")


def lint_task(task: dict[str, Any], *, no_voice_default: bool = True, max_model_dur_s: float = 15.0) -> list[LintFinding]:
    findings: list[LintFinding] = []
    tid = str(task.get("id") or "<missing-id>")
    prompt = str(task.get("prompt") or "").strip()
    model = str(task.get("model") or "gemini-omni-1.2-flash")
    provider = str(task.get("provider") or task.get("backend") or "").strip().lower()
    is_loop = bool(task.get("loop", str(task.get("qa_class") or "") in ("loop", "ambience")))
    dur = float(task.get("duration", 10.0))
    hits = int(task.get("hits", 0 if is_loop else 1))
    qa_class = str(task.get("qa_class") or ("loop" if is_loop else "texture"))
    no_voice = bool(task.get("no_voice", no_voice_default))

    if not task.get("id"):
        findings.append(LintFinding(tid, "ERROR", "MISSING_ID", "Task missing required 'id' field."))
    if len(prompt) < 40:
        findings.append(LintFinding(tid, "ERROR", "SHORT_PROMPT", f"Prompt too short ({len(prompt)} chars < 40)."))
    if qa_class not in VALID_CLASSES:
        findings.append(LintFinding(tid, "ERROR", "BAD_QA_CLASS", f"Unknown qa_class '{qa_class}'."))

    # 1. Model-role guardrail (Lyria/Suno/Udio are song generators, not Foley/cue samplers)
    if MUSIC_MODEL_RE.search(model):
        findings.append(LintFinding(
            tid, "ERROR", "MUSIC_MODEL_FOR_SFX",
            f"Model '{model}' is a song composer — use a native-audio video/Foley model (e.g. gemini-omni-1.2-flash) for SFX.",
        ))

    # 2. Duration bounds (Google Flow Omni 1.2 Flash clips cap at 10 s)
    if provider in FLOW_PROVIDERS and dur > FLOW_MAX_DURATION_S:
        findings.append(LintFinding(
            tid, "ERROR", "FLOW_DURATION_EXCEEDS_10S",
            f"provider='{provider}' caps raw clips at {FLOW_MAX_DURATION_S:.0f}s, got duration={dur}s (tile 10s beds to >=30s offline).",
        ))
    elif dur < 3.0 or dur > max_model_dur_s:
        findings.append(LintFinding(
            tid, "ERROR", "BAD_DURATION",
            f"duration={dur}s outside supported [3, {max_model_dur_s}]s.",
        ))

    # 3. Physical Foley anchor
    if not DRY_ANCHOR_RE.search(prompt):
        findings.append(LintFinding(
            tid, "WARN", "MISSING_FOLEY_ANCHOR",
            "Add explicit physical anchor (e.g. 'raw, dry, close-miked real-world Foley' or 'field recording').",
        ))

    # 4. Anti-music & anti-voice guardrails
    if not NO_MUSIC_RE.search(prompt):
        findings.append(LintFinding(
            tid, "ERROR", "MISSING_NO_MUSIC",
            "Missing explicit 'ZERO background music' directive — video models often invent cinematic score.",
        ))
    if no_voice and qa_class != "voice":
        if not NO_VOICE_RE.search(prompt):
            findings.append(LintFinding(
                tid, "ERROR", "MISSING_NO_VOICE",
                "no_voice=true but prompt lacks explicit 'ZERO human voices / shouts' directive.",
            ))
        if not SILENT_FRAME_RE.search(prompt):
            findings.append(LintFinding(
                tid, "WARN", "MISSING_SILENT_FRAMING",
                "Frame shot as unmanned/hands-only/deserted/mouths-closed so video model never leaks human yells.",
            ))

    # 5. Multi-hit spacing & timestamp overflow guard
    if not is_loop and hits > 1:
        per_hit = (dur - 0.6) / hits
        min_gap = 1.25 if qa_class in ("impact", "ui_click", "release") else 1.5
        if per_hit < min_gap:
            findings.append(LintFinding(
                tid, "ERROR", "HITS_TOO_DENSE",
                f"{hits} hits in {dur:.1f}s gives only {per_hit:.2f}s/hit (< {min_gap:.2f}s min gap; tails will collide).",
            ))

    # Check inline timestamps like '12.8s' don't exceed requested duration
    for m in TIMESTAMP_RE.finditer(prompt):
        t_val = float(m.group(1))
        # Ignore decay/loop references like '36s seamless loop'
        ctx = prompt[max(0, m.start() - 18):min(len(prompt), m.end() + 18)].lower()
        if any(w in ctx for w in ("loop", "decay", "tail", "pause", "take", "last", "duration", "steps")):
            continue
        if t_val > dur + 0.05 and t_val <= 30.0:
            findings.append(LintFinding(
                tid, "ERROR", "TIMESTAMP_EXCEEDS_DURATION",
                f"Prompt mentions timestamp {t_val}s which exceeds clip duration={dur}s (will be clipped on 10s models!).",
            ))

    if is_loop and not re.search(r"(steady|continuous|constant|seamless)", prompt, re.I):
        findings.append(LintFinding(
            tid, "WARN", "LOOP_STEADINESS",
            "Loop prompt should explicitly demand steady continuous volume from 0s to end (no fade-in/fade-out).",
        ))

    return findings


def lint_manifest(path: Path, *, max_model_dur_s: float = 15.0) -> list[LintFinding]:
    meta, tasks = load_manifest_tasks(path)
    no_voice_default = bool(meta.get("no_voice", True))
    seen: set[str] = set()
    out: list[LintFinding] = []
    for t in tasks:
        tid = str(t.get("id") or "")
        if tid in seen and tid:
            out.append(LintFinding(tid, "ERROR", "DUPLICATE_ID", f"Duplicate task id '{tid}'."))
        seen.add(tid)
        out.extend(lint_task(t, no_voice_default=no_voice_default, max_model_dur_s=max_model_dur_s))
    return out
