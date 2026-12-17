# Game Sound Effects Creator (`gsfx`)

主题无关、可自动发现缺陷的 **AI 游戏音效（SFX）工业化生产工具链与 Agent Skill**。提炼自《凿空：西域争霸》全库 62 键 / 161 条音效的四轮实战升级（`D-278` → `D-285` → `D-346` → `D-359`，`Gemini Omni` 物理拟音盲听采纳率 **22 / 22 = 100%**）。

---

## 核心特性（为什么能让 AI 自己先查错、少打扰人）

1. **生成前防呆 Lint（`lint`）**：拦截把短 SFX 错发给歌曲模型（`Lyria` / `Suno` / `Udio`）、缺 `ZERO background music` / `ZERO human voices`、缺无人/仅拍器物构图、多击过密（尾音相撞）以及时间戳超过模型上限（如 `10s` `1.1-flash` 写了 `12.8s`）。
2. **双标签页并行断点续跑采集（`generate`）**：
   - `chrome` 后端（macOS）：PID 锁主 Chrome、动态寻窗、自动开关独立后台标签页、全程静音、下载即验音轨（`INVALID_AUDIO_MP4` 自动重试）、触达配额自动切端点、遇到 SSO/弹窗立即 Fail-Closed 停机。
   - `api` 后端：支持 `GEMINI_API_KEY` 走公开付费 Gemini API（商业发售前合规重制）。
3. **AI 原始原片自检（`inspect` + `contact-sheet`）**：
   - 自动解码 `.mp4/.m4a/.mp3/.wav/.flac/.ogg`（macOS 原生 `/usr/bin/afconvert` 零 `ffmpeg` 依赖；Linux/Win 自动回退 `ffmpeg`；修复 stdlib `wave.open` 遇到 `WAVE_FORMAT_EXTENSIBLE / 65534` 崩溃的坑）。
   - 自动输出 ASCII 波形 + 撞击时刻，并标记 `SILENT`、`NEAR_CLIP`、`DURATION_SHORT`、`MISSING_HITS`、`LOW_MID_BODY`、`NON_STEADY_LOOP`、`POSSIBLE_MUSIC_OR_VOICE_BLEED`（频谱平坦度 + 3–8 Hz 音节调制启发式）。
   - 一键生成视频帧接触表 JPEG，方便多模态 Agent 目检是否有意外喊叫人脸/穿帮道具。
4. **自动切片、36s 无缝循环与 BS.1770 响度母带（`slice`）**：瞬态前 2 ms 对齐、连续低频平衡 `balance_lows`（解决笔记本/平板外放听不清闷鼓与重击）、等功率余弦交叉淡化 + 微变调 36s 无缝循环（带 0.14s AAC 编码缓冲）、按旧库有效 LUFS 同响度对齐（杜绝“大声更好听”偏差）。
5. **Fail-Closed CI 门禁（`qa`）**：断言 `onset <= 20 ms`、`300Hz–6kHz >= -9 dB`、变奏响度差 `<= 1.5 LU`、角色响度偏差 `<= 1.5 LU`、循环周期 `>= 30 s`、接缝跳变 `<= 2.5 dB`、如实溯源 `SHIPPED_REAL_SOURCES = ("cc0", "ai_sfx", "licensed")` 与无人声键前缀守卫。
6. **零依赖 HTTP 206 新旧 A/B 试听台（`audition` + `serve`）**：支持清单音量播放、`▶ RR` 轮播、多轨循环音床叠放、镜头缩放/声像空间模拟、**AI 告警 `⚠` 徽章筛选**、`用新 / 用旧` + 备注 + 一键 `复制结果` / `复制 JSON`。
7. **安全 1:1 原地安装、防覆写台账与隐私守卫（`install-assets` + `audit-ledger`）**：零孤儿文件、保护 `"ai_sfx"` 不被 CC0 重混误删、SHA-256 / SHA-256-16 精确终版提示词台账校验（支持 `cues` 与 `assets` 双格式），并拦截客户端 `manifest.json`/`CREDITS.md` 泄露内部域名。
8. **五层防听腻场所音频架构与校验（`audit-venue` + `audit-bank`）**：支持 Google Flow `360p 10s x1` 剧场拟音与 `30.6 s` 立体声环境床工作流、D 类情境同义槽 + E 类偶发环境点缀校验、纯 SHA-256 零 RNG 场景变体抽签、Python↔JS 逐比特一致的季节雨天同步，以及全库 4× True-Peak / DC 偏移 / 近克隆变体 / Steam 2026 AI 披露审计。

---

## 环境与安装

```sh
pip install -r requirements.txt          # 仅 numpy, scipy
# 可选：接触表需要 opencv-python-headless；公开付费 API 后端需要 google-genai

# 安装 Agent Skill 到全局 ~/.gemini/config/skills/game-sound-effects-creator
python3 install.py

# 或复制到指定游戏仓库 <repo>/.agents/skills/game-sound-effects-creator
python3 install.py --target /path/to/your-game --copy
python3 install.py --target /path/to/your-game --verify
```

---

## 快速上手（7 步标准流）

```sh
# 1. 提示词与时长算术 Lint（通过再花配额）
python3 gsfx.py lint examples/xiyu_wave2_manifest.json --strict

# 2. 双标签页后台断点续跑生成（默认公开端点；可用 --endpoints 自定义多端点）
python3 gsfx.py generate examples/xiyu_wave2_manifest.json --out out/raw --workers 2

# 3. AI 自动体检（发现静音/缺击/低频闷/疑似人声音乐）+ 生成视觉接触表
python3 gsfx.py inspect out/raw --manifest examples/xiyu_wave2_manifest.json --out out/inspect.json
python3 gsfx.py contact-sheet out/raw --out out/contact.jpg

# 4. 自动切片、36s 无缝循环与 BS.1770 同响度母带
python3 gsfx.py slice examples/xiyu_wave2_manifest.json --raw-dir out/raw --out out/new_sfx \
  --baseline-manifest /path/to/game/assets/audio/sfx/manifest.json \
  --baseline-dir /path/to/game/assets/audio/sfx

# 5. Fail-Closed 客观 QA 门禁与 Old → New 指标表
python3 gsfx.py qa out/new_sfx/manifest.json --specs examples/xiyu_wave2_manifest.json \
  --old-manifest out/old_sfx/manifest.json --slice-report out/new_sfx/slice_report.json \
  --json-out out/metrics.json --md-out out/metrics.md --table

# 6. 生成独立 HTML5 新旧 A/B 试听台并用 HTTP 206 禁缓存服务预览
python3 gsfx.py audition --dir out/new_sfx --old-dir out/old_sfx \
  --metrics out/metrics.json --slice-report out/new_sfx/slice_report.json \
  --out out/audition.html
python3 gsfx.py serve 8795 --root .

# 7. 用户勾选拍板后，按 1:1 原文件名安全安装
python3 gsfx.py install-assets --src out/new_sfx --dst /path/to/game/assets/audio/sfx \
  --keys cb_cat_hit,drum --variant-map '{"drum":[2,3]}' --backup out/backup
```

---

## 文档与测试

- Agent Skill 主文档：[skills/game-sound-effects-creator/SKILL.md](skills/game-sound-effects-creator/SKILL.md)
- 五层防听腻场所音频架构与 Google Flow 工作流：[docs/VENUE_AUDIO_ARCHITECTURE.md](docs/VENUE_AUDIO_ARCHITECTURE.md)
- 完整复盘、模型/工具矩阵与踩坑录：[docs/LESSONS_AND_PLAYBOOK.md](docs/LESSONS_AND_PLAYBOOK.md)
- 36 键实战清单模板：[examples/xiyu_wave2_manifest.json](examples/xiyu_wave2_manifest.json)
- 模块地图：[CODEMAP.md](CODEMAP.md)

```sh
python3 -m pytest -v
```
