# 游戏音效工业化制作复盘与避坑手册（实战案例：《凿空：西域争霸》）

本文档沉淀自《凿空：西域争霸》（公元前 119 年西汉历史 4X 战略游戏，全库 **62 键 / 161 条 `.m4a`**）四轮完整音效演进（`D-278` → `D-285` → `D-346` → `D-359`）的真实数据、工具选型、踩坑记录与自动化自检方案。

---

## 1. 用到的 Agent、模型、外部库与本地工具

| 层级 | 使用对象 | 实际角色 | 实战结论 |
| :--- | :--- | :--- | :--- |
| **AI 编排 Agent** | Antigravity 主 Agent（配合 `chrome-devtools-headless` MCP 无头截图验收） | 提示词编写、Chrome JXA 后台并发采集、解码波形分析、接触表视觉巡检、自动切片/归一、A/B 试听台搭建、门禁验证与 worktree 推送 | **严禁使用内置有头侧边栏浏览器**抢焦点，也不要让 Agent 主观声称“听起来很逼真”；把客观测量与视觉接触表交给 Agent，把最终听感裁定交给人类。 |
| **原生音画视频模型** | **`Gemini Omni 1.2 Flash`**（`360p`, `3–15s`）<br>**`Gemini Omni 1.1 Flash`**（`360p`, `3–10s`） | 核心物理拟音（Foley）与单发军令/器物/环境音生成引擎 | **绝对主力！** Wave 1+2 实测 **38/38 全部出片**，已盲听的 **22/22 键 100% 采纳**（攻城槌、破门、抛石机、滚石、战车、骑兵冲阵、云梯、木轮、战败残角、侧袭告警、更月建鼓/手鼓、玉玺、竹简、玉璧、宣战、中伏、丰收、千骑/混战 36s 音床）。`1.2-flash` 的 15s 时长与多击节奏精准度显著优于 `1.1-flash`。 |
| **音乐生成模型** | **`Lyria 3.5`** | 40 首历史古乐 BGM（`game_music_creator`）；曾试点 4 个短战斗信号音 | **BGM 极强，短 SFX 不适用！** 4 个战斗信号音切片（`cb_start` / `cb_retreat_gong` / `cb_flank_alert` / `cb_victory`）盲听 **0/4 全部淘汰**——歌曲模型本能会加节拍、底鼓与和声。 |
| **开源 CC0 真录库** | *Still North Media*（`192kHz/24bit` 中世纪兵器与反曲弓/弩）、Kenney *RPG/Impact*、rubberduck *wood/metal/breaking/loops*、*Storm Arwen 2022*、BigSoundBank | 初版底盘（`D-278` / `D-285`）；其中 *Still North Media* 刀剑与弓弩保留为长期基石 | 高频干声（`cb_melee_blade`/`heavy`、`cb_bow`/`crossbow`/`arrow_flight`/`javelin`）`192kHz` 实录极扎实，**不必用 AI 替换**；但 Kenney/rubberduck 小包拼装大型攻城重击（如用挖矿镐拼抛石机、用 0.6× 挥矛拼抛臂）质感明显不足。 |
| **商业免版税免费包** | *Sonniss GDC Game Audio Bundle*（`sonniss.com/gameaudiogdc`） | 计划用于高频短干声与 30–60s 真长风声 | **被 Cloudflare `403 cf-mitigated: challenge` 拦截**；按规范严禁绕过验证，由用户在普通浏览器按需人工下载 `.zip` 分卷后导入。 |
| **系统音频编解码** | macOS 原生 **`/usr/bin/afconvert`**（Linux/Win 回退 `ffmpeg`） | 直接从 `.mp4` 解码 AAC 原生音轨为 WAV，并将处理后 PCM 编码为 AAC-LC `.m4a` | **零 `ffmpeg` 依赖**，单条 15s MP4 解码耗时 `< 0.2s`；注意立体声 WAV 会写入 `WAVE_FORMAT_EXTENSIBLE (tag 65534)`。 |
| **本地 DSP / 视觉库** | Python `numpy` + `scipy` + `opencv-python-headless` | K 加权 BS.1770-4 LUFS、连续 `balance_lows`、包络起音检测、等功率余弦交叉淡化、接触表拼图 | 全部离线确定性执行，无外部云服务依赖。 |

### 本项目新增/演进的本地辅助代码工具
- **原仓库既有与升级模块（`xiyu_strategy/tools/audio/`）**：
  - `sfx_cc0_specs.py` — 角色响度、变奏数、QA 类别与 `SHIPPED_REAL_SOURCES = ("cc0", "ai_sfx")` 单一真相源（`D-285` / `D-346`）。
  - `sfx_cc0_lib.py` — `afconvert` 解码、BS.1770 K-加权 LUFS、瞬态对齐 `tighten`、连续低频平衡 `balance_lows`、频段占比 `band_share_db`。
  - `sfx_cc0_mix.py` — CC0 可复现分层混音器（`D-346` 增加全量重混默认跳过 `"ai_sfx"` 防误覆写）。
  - `gen_sfx.py` — DSP 回退渲染器、`--import-file` 热替换与 `--check` 文件头校验（保护 `SHIPPED_REAL_SOURCES`）。
  - `sfx_qa.py` — 接入 `gate_fast.py`（步骤 `16d`）的硬门禁（起音 ≤ 20 ms、中频 ≥ −9 dB、变奏差 ≤ 1.5 LU、角色偏差 ≤ 1.5 LU、循环 ≥ 30 s）。
  - `tools/test_sfx_system.js` — 102 项 JS 音频总线/路由/无人声/循环周期回归测试（需 `jsc -m` 运行）。
  - `tools/test_media_prompt_ledger.py` — 全量 prod 音视图精确提示词 + SHA-256 强制登记门禁（`D-344`，`source_kind: "ai_audio_sfx"`）。
- **本次沉淀并抽离为独立可复用包（`game_sound_effects_creator/`）**：
  - `gsfx.py` + `cli.py`：统一 9 命令 CLI（`lint` / `generate` / `inspect` / `contact-sheet` / `slice` / `qa` / `audition` / `serve` / `install-assets`）。
  - `audio_io.py`：修复 `WAVE_FORMAT_EXTENSIBLE (65534)` 的纯 Python RIFF WAV 读取器 + `afconvert`/`ffmpeg` 双后端。
  - `prompt_lint.py`：生成前防呆拦截（禁音乐模型、时间戳越界、多击过密、缺去音乐/去人声/无人构图）。
  - `analyzer.py`：全自动原始音频缺陷探测器（`SILENT` / `NEAR_CLIP` / `MISSING_HITS` / `NON_STEADY_LOOP` / `LOW_MID_BODY` / `POSSIBLE_MUSIC_OR_VOICE_BLEED` + ASCII 波形 + 视觉接触表）。
  - `omni_runner.py` + `chrome_jxa.py`：双标签页并行断点续跑采集器（支持 `chrome` JXA 与公开付费 `api` 双后端）。
  - `slicer.py` + `qa.py` + `audition.py` + `server.py` + `provenance.py`：自动切片、36s 无缝循环、门禁、带 AI 告警徽章的 HTTP 206 新旧 A/B 试听台、1:1 原地安装与防覆写台账。

---

## 2. 核心成功经验（可直接复用）

1. **单条视频多击批产，省 70%–85% 配额**：`cb_gate_ram` 1 条 `15s` 视频直接打出 4 次攻城槌撞击，`cb_shield_thud` / `cb_arrow_hit` 1 条 `10s` 视频直接打出精确 6 击，间隔静默干净到可以直接自动切出全套变奏。
2. **「无人 / 仅拍手部与器物」视觉锁杜绝人声泄露**：写明 `unmanned mechanical test rig`、`no people visible`、`showing only a wooden mallet`、`saddled horses with no riders`、`lower legs only (mouths not visible)`，从源头杜绝视频模型看到张嘴人脸就脑补呐喊惨叫。
3. **`360p` 分辨率足够抽音频**：画面只需让模型理解物理材质与碰撞动作，省时、省流量、分块 base64 回传快。
4. **同感知 LUFS 对齐后再做盲听**：旧版与新版有效响度差控制在 **`≤ 0.2 LU`**，消除“更大声听起来更好听”的心理偏差，选出的全是真的质感升级。
5. **UI 更月鼓与高频器物 ROI 极高**：玩家每分钟点几十次的 `drum`（汉建鼓中频从 `-24.5 → -8.5 dB`、起音 `252 → 3 ms`）、`seal`（`-17.7 → -8.2 dB`）、`bamboo`、`jade`，换掉 DSP 后整款游戏的器物手感立刻上一个档次。
6. **双标签页跨端点并行 + 断点续跑**：把任务队列分发到 2 个独立后台标签页，AppleEvent 加互斥锁串行化，单条落盘即写 `run_summary.json`；19 键批产不到 10 分钟全部完成。

---

## 3. 踩过的 10 个硬坑与自动化防线

| # | 真实踩坑 | 后果 | 已固化的自动化防线 |
| :---: | :--- | :--- | :--- |
| 1 | 用 `Lyria 3.5` 切短促军令信号音 | 4/4 盲听全淘汰，自带底鼓与编曲味（如 `cb_retreat_gong` 在铜钲间插入 `sub=-0.4 dB` 低鼓） | `prompt_lint.py` 强制拦截 `lyria/suno/udio` 用于 SFX（`MUSIC_MODEL_FOR_SFX`）。 |
| 2 | `wave.open()` 读取 macOS `afconvert` 立体声 WAV | 直接抛 `wave.Error: unknown format: 65534`（`WAVE_FORMAT_EXTENSIBLE`） | `audio_io.read_wav_float32()` 原生解析 `0xFFFE` subformat。 |
| 3 | `1.1-flash` 最大仅 10s，Prompt 写了 `12.8s` | 回落到 `1.1-flash` 时末尾撞击被裁掉 | `prompt_lint.py` 校验内联时间戳 `<= duration`；多击 Prompt 统一放 10s 内，仅连续循环用 15s。 |
| 4 | Omni 偶发产出无音轨/极短 MP4（`drum_xn`、`stone`、`cb_shield_thud` 等约 ~10% 概率） | 下游切片报错或产出静音 | `omni_runner.py` 下载后立刻 `valid_media_with_audio()`，失败自动回队列重试。 |
| 5 | 期望 4 击但模型只敲响 1 次（`seal`: `pk=0.63, 0.014, 0.010, 0.012`） | 盲切出 3 条静音变体 | `analyzer.py` 自动报 `MISSING_HITS(1/4)`；`slicer.py` 仅在 `--allow-pitch-fill` 时微变调补齐并挂 `⚠ PITCH_FILLED_VARIANTS` 徽章明示。 |
| 6 | 切片起点落在弱前奏上（`cb_start_2` 起音 `1006 ms`、`cb_cat_launch` `409 ms`） | 游戏内点击/命中延迟发软 | `dsp.snap_onset()` + `tighten()` 自动贴紧瞬态前 `2 ms`；`qa.py` 断言 `onset <= 20 ms`。 |
| 7 | 硬编码 Chrome `windows[2]` 索引 | 窗口 z-order 一变就误打开到别的账号窗口 | `chrome_jxa.py` 永远动态扫描含目标 URL 子串的窗口 + 锁定主进程 PID（防撞无头 Chrome）。 |
| 8 | JXA 模板字符串内嵌 `\s` / `\r\n` 转义丢失 | `tab.execute()` 静默返回 `null` | 统一写入临时 `.js` 文件再由 `NSString.stringWithContentsOfFile` 读取执行。 |
| 9 | 把 AI 生成音效标成 `"source": "cc0"` 或被 CC0 重混覆盖 | 版权溯源失真 / 日后跑 `sfx_cc0_mix.py` 误删已审定的 AI 音效 | 引入 `SHIPPED_REAL_SOURCES = ("cc0", "ai_sfx", "licensed")` + `should_skip_cc0_overwrite()` + 精确提示词台账。 |
| 10 | 试听页用普通 `http.server`（缺 `206` Byte-Range） | Chrome `<audio>` 无法拖动进度条、重播异常 | 内置 `server.py` 支持 `206 Partial Content` + `Cache-Control: no-store`。 |

---

## 4. 商业发售前合规提醒
- 若开发/内测阶段通过预览环境（如 preprod / dogfood AI Studio 或 Google Flow 预览通道）采集了 `ai_sfx`，请在台账中标记 `needs_commercial_rerender: true`（或 `commercial_release_status: "requires_public_paid_api_or_licensed_replacement"`）。
- **严禁将内部域名（如 `*.corp.*`）写入客户端下发的 `manifest.json` 或 `CREDITS.md`**：精确 `host` 仅保留在仓库私有的 `ai_sfx_ledger.json` 中，并用 `gsfx.py audit-ledger` 自动门禁校验。
- 正式对外商业发售前，使用公开付费 API（`GEMINI_API_KEY=... python3 gsfx.py generate manifest.json --backend api`）按同一份 `manifest.json` 复测重制并 A/B 替换；同时可搭配人工下载的 **Sonniss GDC** 或买断商用库（如 **BOOM Library**）降低 AI 重制面。

---

## 5. 叙事剧场与防听腻进阶复盘（Google Flow 拟音 + 五层场所声场架构）

在跨项目大型叙事剧场与可重复对话音效库（128 键 / 23 场所 / `10.59 MiB` Web 总包体，100% 原生直连零回退）中，进一步验证并沉淀出以下主题无关工程经验（完整规范见 [docs/VENUE_AUDIO_ARCHITECTURE.md](VENUE_AUDIO_ARCHITECTURE.md)）：

1. **Google Flow `Omni 1.2 Flash` (`360p 10s x1`) 批量产拟音与 30.6 s 立体声环境床**：
   - 单条 `10 s` 原片即可切出 3–4 条同响度变奏（同组 RMS 差 `<= 0.36 dB`），连续稳态环境原片经微变调等功率余弦无缝拼接为 `30.6 s`（`loop_start_s: 0.3`, `loop_end_s: 30.3`、`32 kHz` 立体声 `64 kbps` AAC、`~250 KB/条`、接缝跳变 `0.05–0.82 dB`）。
   - `prompt_lint.py` 新增 `"provider": "flow"` 校验（`FLOW_DURATION_EXCEEDS_10S`）及 `ambience` / `accent` 类别支持。
2. **短干声 PCM WAV vs 长音床 AAC `.m4a` 分流**：
   - `< 0.9 s` 的高频清脆短干声（桌拍、印章、敲门、翻页）保持 16-bit PCM WAV，避免 AAC 解码前导延迟导致手感发软；`>= 0.9 s` 叙事拟音与 `>= 30 s` 环境音床统一用带 `0.14–0.30 s` 循环缓冲的 AAC `.m4a` 控制体积。
3. **两轮熔断器（2-Round Circuit Breaker）**：
   - 对特定带音高的机构铃声/钟声等精细单发键，若 AI 生成连续 2 轮偏题（如混入警笛或旋律），直接触发熔断并换用已核验的 CC0 / CC BY 真录素材（按需加 `2.6 kHz` 柔和低通），避免空烧配额。
4. **五层防听腻场所音频架构（`gsfx.py audit-venue` 门禁）**：
   - **L1 结构化 `venue_id` SSOT**：严禁解析本地化地名字符串，完全按结构化 ID 优先级解析并守卫 1:1 对齐；
   - **L2 场所多轨环境床 + 动态低通 + 季节叠加 + 剧场静默 BGM 档（`bgm: "silence"`）**；
   - **L3 室内外感知的入/出场音桥**（`outdoor: true` 自动抑制室内关门声）；
   - **L4 D 类情境同义槽（`synonym_slots`）+ 语体/实体加权（`×2.2` / `×2.0`）+ 3 场 LRU（`×0.35`）+ 跨幕会话去重**，显式道具同步 `sfx_cues` 优先于泛用槽抽签，单次触发提示音防重放且自动错峰；
   - **L5 E 类低音量偶发环境点缀（`AccentScheduler`，16–60 s 随机间隔 + 声像/响度微抖动 + 冷却 + 跨同场所幕次不断钟）+ 零 RNG 确定性场景文案/音效同步**（纯 SHA-256 `venue_audio.deterministic_hash_pick` 零 `state_hash` 漂移；Python 与 JS 逐比特一致的 `is_deterministic_rainy_week` 保证雨天描写与 `amb_rain` 音床 100% 同步）。
