"""Zero-dependency standalone HTML5 Old-vs-New SFX A/B audition bench generator.

Features:
  * Exact in-game manifest `gain` calibration (toggleable)
  * Numbered variant buttons (`1`, `2`, ...) + `▶ RR` non-repeating round-robin trigger
  * Simultaneous multi-track loop/bed mixer with `■ Stop All (<count>)`
  * Optional Web Audio spatial camera zoom (air-absorption lowpass) & pan simulation
  * Decoded QA metrics chips + amber AI self-audit warning badges (`⚠`)
  * Per-key `用新 / 用旧` (`保留 / 不要` when no old baseline) + inline notes persisted in
    `localStorage`, plus sticky footer with one-click `复制结果` & `复制 JSON` + fallback box
"""
from __future__ import annotations

import html
import json
import os
from pathlib import Path
from typing import Any


def _rel(target: Path, base_dir: Path) -> str:
    return Path(os.path.relpath(target.resolve(), base_dir.resolve())).as_posix()


def write_audition_html(
    new_dir: Path,
    out_html: Path,
    *,
    new_manifest: Path | None = None,
    old_dir: Path | None = None,
    old_manifest: Path | None = None,
    metrics: dict[str, dict[str, Any]] | None = None,
    flags_map: dict[str, list[str]] | None = None,
    bench_id: str = "",
    title: str = "SFX Audition & Old/New A/B Bench",
    subtitle: str = "Manifest-calibrated loudness · Round-Robin · Multi-layer loop mixer",
) -> Path:
    new_dir = Path(new_dir).expanduser().resolve()
    out_html = Path(out_html).expanduser().resolve()
    out_html.parent.mkdir(parents=True, exist_ok=True)

    nm_path = new_manifest or (new_dir / "manifest.json")
    new_sounds = json.loads(nm_path.read_text(encoding="utf-8")).get("sounds", {})
    old_sounds: dict[str, Any] = {}
    if old_dir:
        old_dir = Path(old_dir).expanduser().resolve()
        om_path = old_manifest or (old_dir / "manifest.json")
        if om_path.is_file():
            old_sounds = json.loads(om_path.read_text(encoding="utf-8")).get("sounds", {})

    rows: list[dict[str, Any]] = []
    for key in sorted(new_sounds, key=lambda k: (str(new_sounds[k].get("category", "sfx")), k)):
        ne = new_sounds[key]
        oe = old_sounds.get(key)
        ng = float(ne.get("gain", 1.0))
        nf = ne.get("files") or []
        new_vars = [{"u": _rel(new_dir / f, out_html.parent), "g": ng, "n": Path(f).name} for f in nf]
        old_vars = []
        if oe and old_dir:
            og = float(oe.get("gain", 1.0))
            of = oe.get("files") or []
            old_vars = [{"u": _rel(old_dir / f, out_html.parent), "g": og, "n": Path(f).name} for f in of]
        m = (metrics or {}).get(key)
        qa = ""
        if m:
            seam = f" · seam {m['seam_delta_db']:.2f}dB" if m.get("seam_delta_db") is not None else ""
            qa = f"{m.get('effective_lufs', 0):.1f} LUFS · Δ{m.get('variant_spread_lu', 0):.1f}LU · onset {m.get('onset_max_ms', 0):.0f}ms · mid {m.get('mid_min_db', 0):.1f}dB{seam}"
        rows.append({
            "key": key,
            "label": str(ne.get("label") or key),
            "cat": str(ne.get("category") or "sfx"),
            "src": str(ne.get("source") or ""),
            "loop": bool(ne.get("loop", False)),
            "dur": round(float(ne.get("duration", 0.0)), 2),
            "gain": round(ng, 3),
            "ls": float(ne.get("loopStart", 0.0)),
            "le": float(ne.get("loopEnd", 0.0)),
            "qa": qa,
            "flags": list((flags_map or {}).get(key, [])),
            "nw": new_vars,
            "ol": old_vars,
        })

    bid = bench_id or out_html.stem
    data_json = json.dumps(rows, ensure_ascii=False)
    has_old = any(r["ol"] for r in rows)

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root{{--bg:#191511;--card:#241e18;--line:#3a3026;--fg:#efe4d0;--muted:#a89982;--gold:#d8b263;--green:#4a8f5c;--red:#b04a3f;--warn:#c78b2f}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 -apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",sans-serif;padding:20px 24px 96px}}
header{{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-bottom:14px}}
h1{{margin:0;font-size:21px;color:var(--gold);letter-spacing:.3px}}
.sub{{color:var(--muted);font-size:12px;margin-top:4px}}
.bar{{display:flex;flex-wrap:wrap;gap:12px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin-bottom:12px;font-size:12px}}
.bar label{{display:inline-flex;align-items:center;gap:6px;color:var(--muted)}}
input[type=range]{{accent-color:var(--gold);width:96px}}
input[type=text],input[type=search]{{background:#14100d;color:var(--fg);border:1px solid var(--line);border-radius:5px;padding:5px 8px;font-size:12px}}
.filters{{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px;align-items:center}}
.pill,button{{background:#2b241c;color:var(--fg);border:1px solid var(--line);border-radius:5px;padding:5px 10px;font-size:12px;cursor:pointer}}
button:hover,.pill:hover{{border-color:var(--gold)}}
.pill.on{{background:var(--gold);color:#1a140d;border-color:var(--gold);font-weight:600}}
.cat-h{{display:flex;justify-content:space-between;border-left:3px solid var(--gold);padding-left:8px;margin:18px 0 8px;color:var(--gold);font-weight:600}}
.row{{display:grid;grid-template-columns:minmax(260px,1.5fr) minmax(140px,.85fr) minmax(180px,1fr) minmax(220px,1.1fr);gap:10px;align-items:center;background:var(--card);border:1px solid var(--line);border-left:3px solid transparent;border-radius:6px;padding:10px 12px;margin-bottom:6px}}
.row.v-new{{border-left-color:var(--green)}}
.row.v-old{{border-left-color:var(--red)}}
.lbl{{font-weight:600;font-size:13px}}
.tag{{display:inline-block;font-size:10px;padding:1px 6px;border-radius:3px;margin-left:5px;background:#2f4a37;color:#c8f0d3;vertical-align:middle}}
.tag.loop{{background:#562d28;color:#f6cfc8}}
.tag.warn{{background:#573f17;color:#f8dfa5}}
.meta{{color:var(--muted);font-size:11px;margin-top:2px}}
.btns{{display:flex;flex-wrap:wrap;gap:4px}}
.btns button.playing{{background:var(--gold);color:#1a140d;border-color:var(--gold);font-weight:600}}
.pick{{display:flex;gap:5px;align-items:center}}
.pick button.on-new{{background:var(--green);border-color:var(--green);color:#fff;font-weight:600}}
.pick button.on-old{{background:var(--red);border-color:var(--red);color:#fff;font-weight:600}}
.pick input{{flex:1;min-width:90px}}
footer{{position:fixed;left:0;right:0;bottom:0;background:#14100d;border-top:1px solid var(--line);padding:10px 24px;display:flex;justify-content:space-between;align-items:center;gap:12px;z-index:20}}
footer .primary{{background:var(--gold);color:#1a140d;border-color:var(--gold);font-weight:600}}
#exportBox{{width:100%;height:110px;background:#100d0a;color:var(--fg);border:1px solid var(--line);border-radius:6px;padding:8px;font:12px ui-monospace,monospace;margin-top:12px;display:none}}
.hdr-row{{display:grid;grid-template-columns:minmax(260px,1.5fr) minmax(140px,.85fr) minmax(180px,1fr) minmax(220px,1.1fr);gap:10px;color:var(--muted);font-size:11px;padding:0 12px 4px}}
</style>
</head>
<body>
<header>
  <div><h1>{html.escape(title)}</h1><div class="sub">{html.escape(subtitle)}</div></div>
  <button id="stopAll">■ 停止全部声音 / 循环音床 (0)</button>
</header>
<div class="bar">
  <label>总音量 <input id="volM" type="range" min="0" max="150" value="85"><span id="volMv">85%</span></label>
  <label>单次 <input id="volO" type="range" min="0" max="150" value="100"><span id="volOv">100%</span></label>
  <label>循环 <input id="volL" type="range" min="0" max="150" value="80"><span id="volLv">80%</span></label>
  <label><input id="spOn" type="checkbox"> 空间声像模拟</label>
  <label>缩放 <input id="zoom" type="range" min="1" max="4" step="0.1" value="2.0"><span id="zoomv">2.0×</span></label>
  <label>声源X <input id="pan" type="range" min="-1" max="1" step="0.05" value="0"><span id="panv">居中</span></label>
  <label><input id="calGain" type="checkbox" checked> 按清单游戏音量播放</label>
</div>
<div class="filters" id="filters"></div>
<div id="list"></div>
<textarea id="exportBox" readonly></textarea>
<footer>
  <div id="stats"></div>
  <div style="display:flex;gap:8px">
    <button id="markRest">未选的全部用新</button>
    <button id="clearAll">清空选择</button>
    <button id="copyTxt" class="primary">复制结果</button>
    <button id="copyJson">复制 JSON</button>
  </div>
</footer>
<script>
const ROWS = {data_json};
const HAS_OLD = {"true" if has_old else "false"};
const STORE_KEY = "gsfx_audition_" + {json.dumps(bid)};
const SIG = ROWS.map(r => r.key + ":" + r.nw.length).join("|");
let state = {{ sig: SIG, pick: {{}}, note: {{}} }};
try {{
  const saved = JSON.parse(localStorage.getItem(STORE_KEY) || "null");
  if (saved && saved.sig === SIG) state = saved;
}} catch(e) {{}}
const save = () => {{ try {{ localStorage.setItem(STORE_KEY, JSON.stringify(state)); }} catch(e) {{}} }};

let ctx = null, lpNode = null, panNode = null, masterGain = null;
const bufCache = new Map();
const activeLoops = new Map();
const activeShots = new Set();
const rrLast = {{}};
let curCat = "ALL", query = "";

function ensureCtx() {{
  if (!ctx) {{
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    lpNode = ctx.createBiquadFilter(); lpNode.type = "lowpass"; lpNode.frequency.value = 20000;
    panNode = ctx.createStereoPanner();
    masterGain = ctx.createGain();
    lpNode.connect(panNode); panNode.connect(masterGain); masterGain.connect(ctx.destination);
    syncControls();
  }}
  if (ctx.state === "suspended") ctx.resume();
}}
function syncControls() {{
  const vm = +volM.value/100, vo = +volO.value/100, vl = +volL.value/100;
  volMv.textContent = volM.value + "%"; volOv.textContent = volO.value + "%"; volLv.textContent = volL.value + "%";
  const z = +zoom.value, p = +pan.value;
  zoomv.textContent = z.toFixed(1) + "×";
  panv.textContent = Math.abs(p) < 0.05 ? "居中" : (p < 0 ? "左 " + Math.round(-p*100) + "%" : "右 " + Math.round(p*100) + "%");
  if (masterGain) masterGain.gain.value = vm;
  if (lpNode) lpNode.frequency.value = spOn.checked ? Math.min(12000, 5200 + 6800 * (z - 1) / 3) : 20000;
  if (panNode) panNode.pan.value = spOn.checked ? p : 0;
  for (const [, it] of activeLoops) it.g.gain.value = (calGain.checked ? it.baseG : 1) * vl;
}}
[volM, volO, volL, spOn, zoom, pan, calGain].forEach(el => el.addEventListener("input", syncControls));

async function loadBuf(u) {{
  if (bufCache.has(u)) return bufCache.get(u);
  const r = await fetch(u);
  const ab = await r.arrayBuffer();
  const b = await ctx.decodeAudioData(ab);
  bufCache.set(u, b);
  return b;
}}
function updateStopBtn() {{
  stopAll.textContent = `■ 停止全部声音 / 循环音床 (${{activeLoops.size + activeShots.size}})`;
}}
function stopEverything() {{
  for (const [, it] of activeLoops) {{ try {{ it.s.stop(); }} catch(e){{}} it.btn.classList.remove("playing"); }}
  activeLoops.clear();
  for (const it of activeShots) {{ try {{ it.s.stop(); }} catch(e){{}} it.btn.classList.remove("playing"); }}
  activeShots.clear();
  updateStopBtn();
}}
stopAll.onclick = stopEverything;

async function playOne(v, btn) {{
  ensureCtx();
  const b = await loadBuf(v.u);
  const s = ctx.createBufferSource(); s.buffer = b;
  const g = ctx.createGain(); g.gain.value = (calGain.checked ? v.g : 1) * (+volO.value / 100);
  s.connect(g); g.connect(lpNode);
  const rec = {{ s, btn }}; activeShots.add(rec); btn.classList.add("playing"); updateStopBtn();
  s.onended = () => {{ activeShots.delete(rec); btn.classList.remove("playing"); updateStopBtn(); }};
  s.start();
}}
async function toggleLoop(id, v, row, btn) {{
  if (activeLoops.has(id)) {{
    const it = activeLoops.get(id); try {{ it.s.stop(); }} catch(e){{}} it.btn.classList.remove("playing"); activeLoops.delete(id); updateStopBtn(); return;
  }}
  ensureCtx();
  const b = await loadBuf(v.u);
  const s = ctx.createBufferSource(); s.buffer = b; s.loop = true;
  if (row.le > row.ls && row.le <= b.duration) {{ s.loopStart = row.ls; s.loopEnd = row.le; }}
  const g = ctx.createGain(); g.gain.value = (calGain.checked ? v.g : 1) * (+volL.value / 100);
  s.connect(g); g.connect(lpNode);
  activeLoops.set(id, {{ s, g, baseG: v.g, btn }}); btn.classList.add("playing"); updateStopBtn();
  s.start(0, row.ls > 0 ? row.ls : 0);
}}

function render() {{
  const cats = ["ALL", ...new Set(ROWS.map(r => r.cat)), "UNDECIDED", "FLAGGED"];
  const fbox = document.getElementById("filters"); fbox.innerHTML = "";
  for (const c of cats) {{
    const cnt = c==="ALL" ? ROWS.length : c==="UNDECIDED" ? ROWS.filter(r => !state.pick[r.key]).length : c==="FLAGGED" ? ROWS.filter(r => r.flags.length).length : ROWS.filter(r => r.cat===c).length;
    if (c==="FLAGGED" && cnt===0) continue;
    const b = document.createElement("button");
    b.className = "pill" + (curCat===c ? " on" : "");
    b.textContent = (c==="ALL"?"全部":c==="UNDECIDED"?"只看未选":c==="FLAGGED"?"⚠ AI告警":c) + ` (${{cnt}})`;
    b.onclick = () => {{ curCat = c; render(); }};
    fbox.appendChild(b);
  }}
  const sInp = document.createElement("input"); sInp.type = "search"; sInp.placeholder = "搜索键名 / 标签..."; sInp.value = query; sInp.style.marginLeft = "auto";
  sInp.oninput = () => {{ query = sInp.value.trim().toLowerCase(); renderList(); }};
  fbox.appendChild(sInp);
  renderList(); updateStats();
}}

function renderList() {{
  const box = document.getElementById("list"); box.innerHTML = "";
  const vis = ROWS.filter(r => {{
    if (curCat==="UNDECIDED" && state.pick[r.key]) return false;
    if (curCat==="FLAGGED" && !r.flags.length) return false;
    if (!["ALL","UNDECIDED","FLAGGED"].includes(curCat) && r.cat!==curCat) return false;
    if (query && !(r.key.toLowerCase().includes(query) || r.label.toLowerCase().includes(query))) return false;
    return true;
  }});
  const byCat = new Map();
  for (const r of vis) {{ if (!byCat.has(r.cat)) byCat.set(r.cat, []); byCat.get(r.cat).push(r); }}
  for (const [cat, items] of byCat) {{
    const h = document.createElement("div"); h.className = "cat-h";
    h.innerHTML = `<span>${{cat}}</span><span>${{items.length}} 键</span>`;
    box.appendChild(h);
    const hdr = document.createElement("div"); hdr.className = "hdr-row";
    hdr.innerHTML = `<span>音效键</span><span>${{HAS_OLD?"旧版 (Old)":"—"}}</span><span>新版 (New)</span><span>选择与备注</span>`;
    box.appendChild(hdr);
    for (const r of items) {{
      const p = state.pick[r.key] || "";
      const div = document.createElement("div");
      div.className = "row" + (p==="new"?" v-new":p==="old"?" v-old":"");
      const warnHtml = r.flags.map(fl => `<span class="tag warn">⚠ ${{fl}}</span>`).join("");
      const info = document.createElement("div");
      info.innerHTML = `<div class="lbl">${{r.label}}<span class="tag">${{r.src}}</span>${{r.loop?'<span class="tag loop">loop</span>':""}}${{warnHtml}}</div>`
        + `<div class="meta">${{r.key}} · ${{r.nw.length}} 变体 · gain=${{r.gain}} · ${{r.dur}}s</div>`
        + (r.qa ? `<div class="meta">${{r.qa}}</div>` : "");
      const oldC = document.createElement("div"); oldC.className = "btns";
      const newC = document.createElement("div"); newC.className = "btns";
      const fillBtns = (el, vars, side) => {{
        if (!vars.length) {{ el.textContent = "—"; return; }}
        if (r.loop) {{
          const b = document.createElement("button"); b.textContent = "▶ 循环";
          const lid = side + ":" + r.key;
          if (activeLoops.has(lid)) b.classList.add("playing");
          b.onclick = () => toggleLoop(lid, vars[0], r, b);
          el.appendChild(b); return;
        }}
        if (vars.length > 1) {{
          const rr = document.createElement("button"); rr.textContent = "▶ RR";
          rr.onclick = () => {{
            const rk = side + ":" + r.key;
            let idx = Math.floor(Math.random() * vars.length);
            if (idx === rrLast[rk]) idx = (idx + 1) % vars.length;
            rrLast[rk] = idx; playOne(vars[idx], rr);
          }};
          el.appendChild(rr);
        }}
        vars.forEach((v, i) => {{
          const b = document.createElement("button"); b.textContent = String(i + 1); b.title = v.n;
          b.onclick = () => playOne(v, b); el.appendChild(b);
        }});
      }};
      fillBtns(oldC, r.ol, "old"); fillBtns(newC, r.nw, "new");
      const pk = document.createElement("div"); pk.className = "pick";
      const bn = document.createElement("button"); bn.textContent = r.ol.length ? "用新" : "保留";
      const bo = document.createElement("button"); bo.textContent = r.ol.length ? "用旧" : "不要";
      if (p==="new") bn.className = "on-new"; if (p==="old") bo.className = "on-old";
      bn.onclick = () => {{ state.pick[r.key] = (state.pick[r.key]==="new"?"":"new"); save(); render(); }};
      bo.onclick = () => {{ state.pick[r.key] = (state.pick[r.key]==="old"?"":"old"); save(); render(); }};
      const ni = document.createElement("input"); ni.type = "text"; ni.placeholder = "备注(如 #2)..."; ni.value = state.note[r.key] || "";
      ni.oninput = () => {{ state.note[r.key] = ni.value; save(); }};
      pk.append(bn, bo, ni);
      div.append(info, oldC, newC, pk);
      box.appendChild(div);
    }}
  }}
}}

function updateStats() {{
  const nN = ROWS.filter(r => state.pick[r.key]==="new").length;
  const nO = ROWS.filter(r => state.pick[r.key]==="old").length;
  stats.textContent = `用新 ${{nN}} · 用旧 ${{nO}} · 未选 ${{ROWS.length - nN - nO}} / 共 ${{ROWS.length}}`;
}}
function buildSummary() {{
  const fmt = r => `${{r.label}}(${{r.key}})`;
  const yn = ROWS.filter(r => state.pick[r.key]==="new").map(fmt);
  const yo = ROWS.filter(r => state.pick[r.key]==="old").map(fmt);
  const un = ROWS.filter(r => !state.pick[r.key]).map(fmt);
  const notes = ROWS.filter(r => (state.note[r.key]||"").trim()).map(r => `- ${{fmt(r)}}: ${{state.note[r.key].trim()}}`);
  let t = `用新/保留：${{yn.length?yn.join("、"):"无"}}\\n用旧/不要：${{yo.length?yo.join("、"):"无"}}\\n未选：${{un.length?un.join("、"):"无"}}`;
  if (notes.length) t += `\\n备注：\\n` + notes.join("\\n");
  return t;
}}
function showCopy(txt) {{
  exportBox.value = txt; exportBox.style.display = "block";
  navigator.clipboard?.writeText(txt).catch(() => {{}});
}}
markRest.onclick = () => {{ ROWS.forEach(r => {{ if (!state.pick[r.key]) state.pick[r.key] = "new"; }}); save(); render(); }};
clearAll.onclick = () => {{ state.pick = {{}}; state.note = {{}}; save(); render(); }};
copyTxt.onclick = () => showCopy(buildSummary());
copyJson.onclick = () => showCopy(JSON.stringify(state, null, 2));
render();
</script>
</body>
</html>
"""
    out_html.write_text(doc, encoding="utf-8")
    return out_html
