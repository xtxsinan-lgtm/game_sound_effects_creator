"""PID-locked macOS Google Chrome JXA controller for background AI Studio tabs.

Key reliability guardrails learned in production:
  * Never call `Application("Google Chrome")` by name (headless screenshot Chrome collides).
    Always bind by main process PID from `pgrep -f "MacOS/Google Chrome$"`.
  * Never hardcode Chrome window indices (z-order changes dynamically). Always locate by
    tab URL substring or unique tab ID.
  * Pass JS payload via temp file (`NSString.stringWithContentsOfFile`) to avoid shell/JXA
    escaping bugs, and wrap calls in a thread lock + retry loop for `-1728` AppleEvent jitter.
  * Keep Chrome permanently muted & in the background; if `<video>` requires brief tab
    activation to mount under virtual scrolling, save & restore the user's `frontmost` app.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path

JXA_LOCK = threading.Lock()


def get_main_chrome_pid() -> int:
    out = subprocess.check_output(["pgrep", "-f", "MacOS/Google Chrome$"], text=True)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip().isdigit()]
    if not lines:
        raise RuntimeError("No running main Google Chrome process found.")
    return int(lines[0])


def open_background_tabs(pid: int, urls: list[str], *, match_host_substr: str = "aistudio") -> list[str]:
    """Open fresh background tabs inside the window already holding `match_host_substr`."""
    jxa = (
        "function run(argv) {\n"
        "  const chrome = Application(parseInt(argv[0], 10));\n"
        "  const needle = argv[1];\n"
        "  const urls = JSON.parse(argv[2]);\n"
        "  let win = null;\n"
        "  for (const w of chrome.windows()) {\n"
        "    for (const t of w.tabs()) {\n"
        "      if (String(t.url() || '').includes(needle)) { win = w; break; }\n"
        "    }\n"
        "    if (win) break;\n"
        "  }\n"
        "  if (!win) win = chrome.windows[0];\n"
        "  if (!win) throw new Error('NO_CHROME_WINDOW');\n"
        "  const origIdx = win.activeTabIndex();\n"
        "  const ids = [];\n"
        "  for (const u of urls) {\n"
        "    win.tabs.push(chrome.Tab({ url: u }));\n"
        "    const all = win.tabs();\n"
        "    ids.push(String(all[all.length - 1].id()));\n"
        "  }\n"
        "  win.activeTabIndex = origIdx;\n"
        "  return JSON.stringify(ids);\n"
        "}\n"
    )
    with JXA_LOCK:
        raw = subprocess.check_output(
            ["osascript", "-l", "JavaScript", "-e", jxa, str(pid), match_host_substr, json.dumps(urls)],
            text=True,
        ).strip()
    return json.loads(raw)


def close_tabs(pid: int, tab_ids: list[str]) -> list[str]:
    """Close specific Chrome tabs by ID (never touches any other user tab)."""
    if not tab_ids:
        return []
    jxa = (
        "function run(argv) {\n"
        "  const chrome = Application(parseInt(argv[0], 10));\n"
        "  const ids = new Set(argv.slice(1));\n"
        "  const closed = [];\n"
        "  for (const w of chrome.windows()) {\n"
        "    for (const t of w.tabs()) {\n"
        "      const id = String(t.id());\n"
        "      if (ids.has(id)) { try { t.close(); closed.push(id); } catch (e) {} }\n"
        "    }\n"
        "  }\n"
        "  return JSON.stringify(closed);\n"
        "}\n"
    )
    with JXA_LOCK:
        raw = subprocess.check_output(["osascript", "-l", "JavaScript", "-e", jxa, str(pid), *map(str, tab_ids)], text=True).strip()
    return json.loads(raw)


def eval_tab_js(pid: int, tab_id: str, page_js: str, *, timeout_s: int = 45, retries: int = 3) -> str:
    jxa = (
        "ObjC.import('Foundation');\n"
        "function run(argv) {\n"
        "  const chrome = Application(parseInt(argv[0], 10));\n"
        "  const targetId = argv[1];\n"
        "  const code = $.NSString.stringWithContentsOfFileEncodingError(argv[2], $.NSUTF8StringEncoding, null).js;\n"
        "  for (const w of chrome.windows()) {\n"
        "    for (const t of w.tabs()) {\n"
        "      if (String(t.id()) === targetId) {\n"
        "        const res = t.execute({ javascript: code });\n"
        "        return res === undefined || res === null ? '' : String(res);\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "  throw new Error('TAB_NOT_FOUND:' + targetId);\n"
        "}\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
        tf.write(page_js)
        tmp = Path(tf.name)
    try:
        last_err: Exception | None = None
        for attempt in range(max(1, retries)):
            try:
                with JXA_LOCK:
                    proc = subprocess.run(
                        ["osascript", "-l", "JavaScript", "-e", jxa, str(pid), str(tab_id), str(tmp)],
                        capture_output=True, text=True, timeout=timeout_s, check=True,
                    )
                return proc.stdout.rstrip("\n")
            except Exception as exc:
                last_err = exc
                time.sleep(1.0 + attempt * 0.5)
        raise RuntimeError(f"eval_tab_js({tab_id}) failed: {last_err}")
    finally:
        tmp.unlink(missing_ok=True)


def navigate_tab(pid: int, tab_id: str, url: str) -> None:
    jxa = (
        "function run(argv) {\n"
        "  const chrome = Application(parseInt(argv[0], 10));\n"
        "  for (const w of chrome.windows()) {\n"
        "    for (const t of w.tabs()) {\n"
        "      if (String(t.id()) === argv[1]) { t.url = argv[2]; return 'OK'; }\n"
        "    }\n"
        "  }\n"
        "  throw new Error('TAB_NOT_FOUND:' + argv[1]);\n"
        "}\n"
    )
    with JXA_LOCK:
        subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa, str(pid), str(tab_id), url], check=True, capture_output=True)


def activate_tab_briefly(pid: int, tab_id: str) -> tuple[str, int]:
    jxa = (
        "function run(argv) {\n"
        "  const se = Application('System Events');\n"
        "  const front = se.processes.whose({ frontmost: true })[0].name();\n"
        "  const chrome = Application(parseInt(argv[0], 10));\n"
        "  for (const w of chrome.windows()) {\n"
        "    const tabs = w.tabs();\n"
        "    for (let i = 0; i < tabs.length; i++) {\n"
        "      if (String(tabs[i].id()) === argv[1]) {\n"
        "        const origIdx = w.activeTabIndex();\n"
        "        w.activeTabIndex = i + 1;\n"
        "        return JSON.stringify({ front: String(front), origIdx });\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "  return JSON.stringify({ front: String(front), origIdx: -1 });\n"
        "}\n"
    )
    with JXA_LOCK:
        d = json.loads(subprocess.check_output(["osascript", "-l", "JavaScript", "-e", jxa, str(pid), str(tab_id)], text=True).strip())
    return str(d["front"]), int(d["origIdx"])


def restore_tab(pid: int, tab_id: str, front_app: str, orig_idx: int) -> None:
    jxa = (
        "function run(argv) {\n"
        "  const chrome = Application(parseInt(argv[0], 10));\n"
        "  const origIdx = parseInt(argv[2], 10);\n"
        "  if (origIdx > 0) {\n"
        "    for (const w of chrome.windows()) {\n"
        "      for (const t of w.tabs()) {\n"
        "        if (String(t.id()) === argv[1]) { try { w.activeTabIndex = origIdx; } catch(e){} break; }\n"
        "      }\n"
        "    }\n"
        "  }\n"
        "  if (argv[3] && argv[3] !== 'Google Chrome') { try { Application(argv[3]).activate(); } catch(e){} }\n"
        "}\n"
    )
    with JXA_LOCK:
        subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa, str(pid), str(tab_id), str(orig_idx), front_app], capture_output=True)
