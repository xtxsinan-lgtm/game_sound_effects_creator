"""Resumable multi-endpoint Gemini Omni native-audio SFX collector.

Supports:
  * `--backend chrome` (default on macOS): drives 1-2 background AI Studio tabs via JXA,
    auto-opens/closes its own tabs, mutes all media, fails over on quota exhaustion,
    auto-retries silent/corrupt `INVALID_AUDIO_MP4` clips, and fails closed on SSO/dialogs.
  * `--backend api`: calls the public paid Gemini API (`google-genai` Interactions API)
    using `GEMINI_API_KEY` from the environment for clean commercial release re-renders.
"""
from __future__ import annotations

import base64
import concurrent.futures
import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any

from .audio_io import valid_media_with_audio
from .chrome_jxa import (
    activate_tab_briefly, close_tabs, eval_tab_js, get_main_chrome_pid,
    navigate_tab, open_background_tabs, restore_tab,
)

DEFAULT_ENDPOINTS = (
    ("aistudio.google.com", "gemini-omni-1.2-flash"),
    ("aistudio.google.com", "gemini-omni-1.1-flash"),
)


def parse_endpoints(raw: str | None) -> list[tuple[str, str]]:
    if not raw or not raw.strip():
        return list(DEFAULT_ENDPOINTS)
    out: list[tuple[str, str]] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if "/" not in item:
            raise ValueError(f"Endpoint must be 'host/model', got: {item!r}")
        host, model = item.split("/", 1)
        out.append((host.strip(), model.strip()))
    if not out:
        raise ValueError("No valid endpoints parsed.")
    return out


def _is_quota_err(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in (
        "quota exceeded", "rate limit", "too many requests",
        "resource_exhausted", "resource exhausted", "daily limit",
    ))


def _wait_ready(pid: int, tab_id: str, timeout_s: int = 40) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        st = eval_tab_js(pid, tab_id, r'''(() => {
          if (/accounts\.google\.com/i.test(location.href)) return "SSO_REDIRECT";
          if (document.querySelectorAll("mat-dialog-container").length > 0) return "DIALOG";
          const rs = document.querySelector("ms-run-settings");
          const ta = document.querySelector("textarea");
          const sels = document.querySelectorAll("ms-run-settings mat-select").length;
          const turns = document.querySelectorAll("ms-chat-turn").length;
          if (rs && ta && sels >= 2 && turns === 0) return "READY";
          return "WAIT";
        })()''')
        if st == "READY":
            time.sleep(0.4)
            return
        if st in ("SSO_REDIRECT", "DIALOG"):
            raise RuntimeError(f"BLOCKED:{st}")
        time.sleep(1.0)
    raise RuntimeError("READY_TIMEOUT")


def _set_duration(pid: int, tab_id: str, seconds: int) -> None:
    eval_tab_js(pid, tab_id, f'''(() => {{
      const inputs = [...document.querySelectorAll('input[aria-label="Video duration in seconds"]')];
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
      for (const inp of inputs) {{
        const mx = parseInt(inp.max || "15", 10) || 15;
        setter.call(inp, String(Math.min({int(seconds)}, mx)));
        inp.dispatchEvent(new Event("input", {{ bubbles: true }}));
        inp.dispatchEvent(new Event("change", {{ bubbles: true }}));
      }}
    }})()''')


def _extract_video(pid: int, tab_id: str, chunk_size: int = 240_000) -> bytes:
    def get_src() -> str:
        return eval_tab_js(pid, tab_id, r'''(() => {
          const vs = [...document.querySelectorAll("video")];
          for (const v of vs) { v.muted = true; v.volume = 0; try { v.pause(); } catch(e){} }
          const v = vs.pop();
          if (!v) return "";
          return v.currentSrc || v.src || (v.querySelector("source") ? v.querySelector("source").src : "") || "";
        })()''')

    src = get_src()
    front, orig_idx = "", -1
    if not src:
        front, orig_idx = activate_tab_briefly(pid, tab_id)
        try:
            for _ in range(18):
                time.sleep(0.55)
                src = get_src()
                if src:
                    break
        finally:
            if not src:
                restore_tab(pid, tab_id, front, orig_idx)
    if not src:
        raise RuntimeError("NO_VIDEO_SRC")
    try:
        eval_tab_js(pid, tab_id, f'''(() => {{
          window.__gsfxSt = "FETCH"; window.__gsfxData = ""; window.__gsfxErr = "";
          const s = {json.dumps(src)};
          if (s.startsWith("data:")) {{ window.__gsfxData = s.slice(s.indexOf(",")+1); window.__gsfxSt = "DONE"; return; }}
          fetch(s).then(r => {{ if (!r.ok) throw new Error("HTTP " + r.status); return r.blob(); }})
            .then(b => new Promise((res, rej) => {{
              const fr = new FileReader();
              fr.onload = () => {{ const d = String(fr.result||""); window.__gsfxData = d.includes(",") ? d.slice(d.indexOf(",")+1) : d; window.__gsfxSt = "DONE"; res(); }};
              fr.onerror = () => rej(fr.error);
              fr.readAsDataURL(b);
            }})).catch(e => {{ window.__gsfxErr = String(e); window.__gsfxSt = "ERR"; }});
        }})()''')
        deadline = time.time() + 50
        while time.time() < deadline:
            st = json.loads(eval_tab_js(pid, tab_id, r'JSON.stringify({s:window.__gsfxSt||"",n:(window.__gsfxData||"").length,e:window.__gsfxErr||""})'))
            if st["s"] == "DONE" and st["n"] > 80_000:
                total = int(st["n"])
                parts = [eval_tab_js(pid, tab_id, f"window.__gsfxData.slice({i},{i+chunk_size})") for i in range(0, total, chunk_size)]
                eval_tab_js(pid, tab_id, "window.__gsfxData='';window.__gsfxSt='';")
                return base64.b64decode("".join(parts))
            if st["s"] == "ERR":
                raise RuntimeError(f"FETCH_ERR:{st['e']}")
            time.sleep(0.6)
        raise RuntimeError("FETCH_TIMEOUT")
    finally:
        try:
            eval_tab_js(pid, tab_id, r'document.querySelectorAll("video,audio").forEach(m=>{m.muted=true;m.volume=0;try{m.pause();}catch(e){}})', retries=1)
        except Exception:
            pass
        if orig_idx > 0:
            restore_tab(pid, tab_id, front, orig_idx)


def _generate_one_chrome(pid: int, tab_id: str, host: str, model: str, task: dict[str, Any], out_mp4: Path) -> int:
    navigate_tab(pid, tab_id, f"https://{host}/prompts/new_chat?model={model}")
    time.sleep(3.2)
    _wait_ready(pid, tab_id)
    _set_duration(pid, tab_id, int(task.get("duration", 10)))
    inj = eval_tab_js(pid, tab_id, f'''(() => {{
      const ta = document.querySelector('textarea[aria-label="Enter a prompt"], textarea');
      if (!ta) return "NO_TA";
      ta.focus();
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, {json.dumps(task["prompt"])});
      ta.dispatchEvent(new Event("input", {{ bubbles: true }}));
      ta.dispatchEvent(new Event("change", {{ bubbles: true }}));
      return "OK";
    }})()''')
    if inj != "OK":
        raise RuntimeError(f"INJECT:{inj}")
    time.sleep(0.4)
    clk = eval_tab_js(pid, tab_id, r'''(() => {
      const b = [...document.querySelectorAll("button")]
        .find(x => /^Run\b/i.test((x.textContent || "").replace(/\s+/g, " ").trim()) || /^Run$/i.test((x.getAttribute("aria-label") || "").trim()));
      if (!b || b.disabled) return "NO_RUN";
      b.click();
      return "OK";
    })()''')
    if clk != "OK":
        raise RuntimeError(f"CLICK:{clk}")
    time.sleep(6.0)
    seen_running = False
    deadline = time.time() + 260
    while time.time() < deadline:
        st = json.loads(eval_tab_js(pid, tab_id, r'''(() => {
          document.querySelectorAll("video,audio").forEach(m => { m.muted = true; m.volume = 0; try { m.pause(); } catch(e){} });
          const stop = [...document.querySelectorAll("button")]
            .some(b => /\b(Stop|Cancel)\b/i.test((b.textContent || "") + " " + (b.getAttribute("aria-label") || "")));
          const videos = document.querySelectorAll("video").length;
          const turns = document.querySelectorAll("ms-chat-turn").length;
          const dlg = document.querySelectorAll("mat-dialog-container").length;
          const errs = [...document.querySelectorAll(".error-message,[role=alert],ms-error,.mat-mdc-snack-bar-label")]
            .map(e => (e.textContent || "").trim())
            .filter(s => s && !/saved|copied|Feature Availability/i.test(s));
          const bodyTxt = (document.querySelector("ms-chat-turn:last-child")?.textContent || "").slice(0, 260);
          return JSON.stringify({ stop, videos, turns, dlg, errs: errs.slice(0, 2), bodyTxt });
        })()'''))
        if st["dlg"] > 0:
            raise RuntimeError("BLOCKED:DIALOG")
        if st["stop"]:
            seen_running = True
        blob = " | ".join(st["errs"]) + " | " + st["bodyTxt"]
        if _is_quota_err(blob) and not st["stop"]:
            raise RuntimeError("QUOTA_EXCEEDED")
        if st["errs"] and not st["stop"] and st["videos"] == 0:
            raise RuntimeError(f"UI_ERR:{st['errs'][0][:140]}")
        if not st["stop"] and (st["videos"] > 0 or (seen_running and st["turns"] >= 2)):
            time.sleep(1.8)
            raw = _extract_video(pid, tab_id)
            tmp = out_mp4.with_suffix(".mp4.tmp")
            tmp.write_bytes(raw)
            if not valid_media_with_audio(tmp):
                tmp.unlink(missing_ok=True)
                raise RuntimeError("INVALID_AUDIO_MP4")
            tmp.replace(out_mp4)
            return len(raw)
        time.sleep(4.0)
    raise RuntimeError("GEN_TIMEOUT")


def run_batch_chrome(
    tasks: list[dict[str, Any]],
    out_dir: Path,
    *,
    endpoints: list[tuple[str, str]],
    workers: int = 2,
    retries: int = 1,
    force_ids: set[str] | None = None,
    match_host_substr: str = "aistudio",
) -> dict[str, Any]:
    """Run resumable multi-tab background generation and automatically close opened tabs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "run_summary.json"
    results: dict[str, Any] = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    q: queue.Queue[dict[str, Any]] = queue.Queue()
    force = force_ids or set()

    for t in tasks:
        tid = str(t["id"])
        mp4 = out_dir / f"{tid}.mp4"
        if tid not in force and valid_media_with_audio(mp4):
            results.setdefault(tid, {"status": "ok", "bytes": mp4.stat().st_size, "endpoint": "cached"})
            print(f"[SKIP] {tid} ({mp4.stat().st_size}B)", flush=True)
            continue
        q.put(t)

    if q.empty():
        summary_path.write_text(json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        return results

    n_workers = max(1, min(int(workers), q.qsize()))
    pid = get_main_chrome_pid()
    init_urls = [f"https://{endpoints[i % len(endpoints)][0]}/prompts/new_chat?model={endpoints[i % len(endpoints)][1]}" for i in range(n_workers)]
    tab_ids = open_background_tabs(pid, init_urls, match_host_substr=match_host_substr)
    lock = threading.Lock()
    exhausted: set[tuple[str, str]] = set()
    stop_all = threading.Event()
    retries_left: dict[str, int] = {}

    def save() -> None:
        summary_path.write_text(json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")

    def loop(widx: int, tab_id: str) -> None:
        # Rotate preferred endpoint order across workers to parallelize distinct hosts
        ordered = endpoints[widx % len(endpoints):] + endpoints[:widx % len(endpoints)]
        while not stop_all.is_set():
            with lock:
                avail = [ep for ep in ordered if ep not in exhausted]
            if not avail:
                return
            try:
                task = q.get_nowait()
            except queue.Empty:
                return
            tid = str(task["id"])
            mp4 = out_dir / f"{tid}.mp4"
            host, model = avail[0]
            t0 = time.monotonic()
            print(f"[W{widx+1} START] {tid} @ {host}/{model}", flush=True)
            try:
                nb = _generate_one_chrome(pid, tab_id, host, model, task, mp4)
                dt = round(time.monotonic() - t0, 1)
                with lock:
                    results[tid] = {"status": "ok", "bytes": nb, "host": host, "model": model, "endpoint": f"{host}/{model}", "elapsed_s": dt}
                    save()
                print(f"[W{widx+1} OK] {tid} ({nb}B, {dt}s)", flush=True)
            except Exception as exc:
                msg = str(exc)
                print(f"[W{widx+1} ERR] {tid} @ {host}/{model}: {msg}", flush=True)
                with lock:
                    if msg.startswith("BLOCKED:"):
                        results[tid] = {"status": "blocked", "error": msg}
                        save()
                        stop_all.set()
                        q.task_done()
                        return
                    if "QUOTA_EXCEEDED" in msg:
                        exhausted.add((host, model))
                        q.put(task)
                    else:
                        left = retries_left.get(tid, retries)
                        if left > 0:
                            retries_left[tid] = left - 1
                            q.put(task)
                        else:
                            results[tid] = {"status": "error", "error": msg, "endpoint": f"{host}/{model}"}
                            save()
            finally:
                q.task_done()

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
            futs = [pool.submit(loop, i, tid) for i, tid in enumerate(tab_ids)]
            for f in futs:
                f.result()
    finally:
        close_tabs(pid, tab_ids)
        save()
    return results


def run_batch_api(
    tasks: list[dict[str, Any]],
    out_dir: Path,
    *,
    model: str = "gemini-omni-1.2-flash",
    force_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Commercial-release backend using public paid Gemini API (`GEMINI_API_KEY`)."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Set GEMINI_API_KEY environment variable for --backend api.")
    from google import genai  # optional dependency

    client = genai.Client(api_key=api_key)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "run_summary.json"
    results: dict[str, Any] = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}
    force = force_ids or set()

    for t in tasks:
        tid = str(t["id"])
        mp4 = out_dir / f"{tid}.mp4"
        if tid not in force and valid_media_with_audio(mp4):
            print(f"[SKIP] {tid}", flush=True)
            continue
        t0 = time.monotonic()
        print(f"[API START] {tid} @ {model}", flush=True)
        interaction = client.interactions.create(model=model, input=str(t["prompt"]))
        vid = getattr(interaction, "output_video", None)
        if not vid or not getattr(vid, "data", None):
            results[tid] = {"status": "error", "error": "EMPTY_OUTPUT_VIDEO", "model": model}
            continue
        raw = base64.b64decode(vid.data) if isinstance(vid.data, str) else bytes(vid.data)
        tmp = mp4.with_suffix(".mp4.tmp")
        tmp.write_bytes(raw)
        if not valid_media_with_audio(tmp):
            tmp.unlink(missing_ok=True)
            results[tid] = {"status": "error", "error": "INVALID_AUDIO_MP4", "model": model}
            continue
        tmp.replace(mp4)
        results[tid] = {"status": "ok", "bytes": len(raw), "host": "generativelanguage.googleapis.com", "model": model, "elapsed_s": round(time.monotonic() - t0, 1)}
        summary_path.write_text(json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[API OK] {tid} ({len(raw)}B)", flush=True)
    return results
