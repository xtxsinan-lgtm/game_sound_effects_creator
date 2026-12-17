---
name: game-sound-effects-creator
description: >-
  Theme-agnostic, self-auditing end-to-end production pipeline for 2D/3D game
  sound effects (SFX): combat impacts, siege destruction, UI tactile artifacts,
  faction turn drums, single-shot military signal cues, strategic map feedback,
  and >=30 s seamless ambient/battlefield loops. Combines AI video native-audio
  Foley (Gemini Omni 1.2/1.1 Flash / Veo), curated CC0/royalty-free recordings,
  pre-generation prompt linting, autonomous waveform/bleed/contact-sheet defect
  detection, multi-hit slicing, BS.1770 K-weighted LUFS mastering, fail-closed
  CI QA gates, honest provenance ledgers (`cc0` vs `ai_sfx` vs `licensed`), and
  zero-dependency HTTP 206 Old-vs-New A/B audition benches. Use AUTOMATICALLY
  whenever designing, auditing, generating, slicing, replacing, or gating game
  sound effects.
---

# Game Sound Effects Creator (`gsfx`)

> **Pipeline Repo**: `game_sound_effects_creator`
> **Sync-Before-Use**: Before starting a production SFX wave, pull the latest upstream `game_sound_effects_creator` skill and CLI toolkit (sync via `python3 install.py`).
> **Upstream-Only Iteration**: Never fork or silently patch project-local copies of this skill; land all reusable workflow rules, lints, DSP fixes, and validators upstream in `game_sound_effects_creator` first, then sync downstream.

Reusable production skill distilled from multi-wave combat/strategy SFX banks (`62` keys / `161` clips, **100% blind A/B adoption (22/22 keys)** on `Gemini Omni` physical Foley after retiring song-model cue slicing) and large-scale narrative/theater venue audio banks (`128` cues, `23` venues, 5-layer anti-fatigue scheduling under a `12 MiB` web footprint).

> **Autonomous Self-Audit Contract**: The agent MUST catch and fix every objective defect (`SILENT`, `MISSING_HITS`, `TIMESTAMP_EXCEEDS_DURATION`, `NEAR_CLIP`, `LOW_MID_BODY`, sluggish `onset > 20 ms`, `variant_spread > 1.5 LU`, loop seam clicks `> 2.5 dB`, accidental shouting faces on visual contact sheet, suspected music/voice bleed) **before** handing an audition link to the human reviewer. Reserve human ear time strictly for subjective timbre, authenticity, and emotional fit.
>
> **Honesty & Silent-Preview Guardrail**:
> - Always separate **decoded objective signal measurements** from **subjective ear approval** — never claim an AI-generated sound "sounds great/authentic" purely from metrics.
> - Always mute browsers during automation (`m.muted = true; m.pause()`; `--mute-audio` for headless screenshots). Serve audition benches with **HTTP `206` Byte-Range** + `no-cache` headers so `<audio>` seeking works reliably.

---

## 1. Source & Model Routing Matrix (Pick the Right Tool First)

| SFX Category | Best Source | Avoid | Why |
| :--- | :--- | :--- | :--- |
| **Composite heavy physics** (siege rams, gate breach, catapult launch/hit, falling boulders, wagon/cavalry crashes, ladder slams) | **Native-audio video Foley** (`gemini-omni-1.2-flash` 360p 10–15 s; fallback `1.1-flash` 10 s) | Stitching tiny generic CC0 wood/mining pops | Physical video models generate coherent rope creak → transient crack → heavy body boom → debris cascade in one shot; **1 clip yields 3–4 variants**. |
| **Tactile UI artifacts & turn drums** (wood/bamboo clicks, jade/stone taps, wax/jade seal stamps, faction drums) | **Native-audio video Foley** (macro close-up) or **24-bit royalty-free packs** | Naked Web Audio / DSP synthesis | Real DSP turn drums often fall to `-16 to -24 dB` mid-band (invisible on laptop/tablet speakers). Close-miked Omni hits give crisp skin/material attack (`2–4 ms`). |
| **Single-shot military / strategic cues** (retreat gong, war horn, alarm clapper, sword draw + drum, camel bell, chime stone) | **Native-audio video Foley** (film 1 isolated mallet strike / horn blast per take) | **Music/song models (`Lyria`, `Suno`, `Udio`)** | Music models are trained to write grooves/harmonies and inject unwanted bass beats or melodies (`0/4` passed blind A/B). Video Foley films dry isolated physical strikes (`sub=-25 dB, mid=0 dB` pure bronze!). |
| **Ultra-frequent dry micro-hits** (sword clashes, bow/crossbow releases, arrow passbys) | **High-sample-rate CC0 / commercial real recordings** (e.g. *Still North Media* 192 kHz CC0, *Sonniss GDC*, *BOOM Library*) | Re-rolling high-rate hits if already strong | 96–192 kHz close-miked steel/bow recordings have unmatched transient sharpness and **zero commercial AI re-render burden**. |
| **Long ambient winds, venue rooms & battle beds** (`>= 30 s` seamless loops) | **Commercial / Sonniss GDC 30–60 s real field recordings** (1st choice) or **10–15 s Omni `1.2-flash` (Google Flow `360p 10s x1` or AI Studio `15s`) + pitch-varied cosine tiling** (2nd choice) | Short 5–9 s raw loops or reusing 1 storm recording for 3 biomes | `10–15 s` steady source audio tiled with subtle pitch offsets (`0.974–1.026`) + `2.5 s` circular crossfade produces `30.6–36 s` stereo loops (`32 kHz 64 kbps AAC`, `~250 KB/bed`, seam jump `< 0.85 dB`). |
| **Intimate theater Foley & occasional room accents** (D-class prop slots & E-class venue accents) | **Google Flow `Omni 1.2 Flash`** (`360p 10s x1`, native audio enabled) or **AI Studio Omni**; **2-round circuit breaker → verified CC0/CC BY + lowpass** | Infinite AI retries on pitched institutional bells/chimes | One `10 s` Flow clip yields `3–4` crisp prop variants (`sibling RMS spread <= 0.36 dB`). If a provider fails 2 consecutive rounds on a delicate tonal cue, trip the circuit breaker and substitute a verified CC0/CC BY recording. |
| **Full background music (BGM)** | **`Lyria 3.5`** (`game_music_creator`) | Video models | Keep music in the music pipeline and Foley in the Foley pipeline. |

### External Sound Libraries Quick Reference
- **Already strong free CC0**: *Still North Media — Medieval Weapons* (192 kHz/24-bit, OpenGameArt), Kenney *RPG/Impact Audio*, rubberduck *metal/wood/breaking/loops*, BigSoundBank (watch MP3 quality on preview streams).
- **Free commercial royalty-free**: *Sonniss GDC Game Audio Bundles* (`sonniss.com/gameaudiogdc`, permanent commercial use, no attribution; **note**: protected by Cloudflare challenge — never bypass anti-bot gates; ask user to download desired `.zip` parts in their normal browser if needed).
- **Copyleft warning**: *0 A.D.* (`CC BY-SA 3.0`) and *Battle for Wesnoth* (`GPL`) require share-alike — audit carefully before shipping in closed-source commercial games.
- **Commercial buyout**: *BOOM Library* (*Medieval Weapons / Melee / Close Combat*, ~\$139–\$265), *Vadi Sound — Medieval Warfare*, *344 Audio — Medieval Battle*.

---

## 2. Prompt Engineering Rules for Video Native-Audio Foley

1. **Multi-hit batching saves 70–85% daily quota**: Request **3–6 isolated hits** inside one `10–15 s` `360p` video with explicit timestamps (`at 1.0s, 3.5s, 6.0s, and 8.4s`) and explicit quiet pauses between strikes. Minimum spacing: `>= 1.25 s` for short hits (`impact`/`ui_click`/`release`), `>= 1.5 s` for heavy/drum decays.
2. **Never exceed model/provider max duration**: `gemini-omni-1.1-flash` and **Google Flow `Omni 1.2 Flash` (`360p 10s x1`)** cap at **`10 s`**; AI Studio `gemini-omni-1.2-flash` reaches **`15 s`**. Set `"provider": "flow"` on Flow manifests so `gsfx.py lint` enforces `<= 10 s` (`FLOW_DURATION_EXCEEDS_10S`); keep multi-hit prompts inside `10 s` and tile `10–15 s` steady beds to `>= 30.6 s` offline.
3. **Format split for latency vs web footprint**: Keep crisp short one-shots (`< 0.9 s`, e.g. UI/desk clicks & door knocks) as **16-bit PCM WAV** when zero AAC priming latency matters; encode longer narrative cues and `>= 30 s` stereo ambience beds as **AAC-LC `.m4a`** with `0.14–0.30 s` circular mirror padding (`loop_start_s` / `loop_end_s`).
4. **Unmanned / silent visual framing prevents voice bleed**: If `no_voice=true`, explicitly frame shots as *unmanned mechanical test rig*, *no people visible anywhere*, *showing only a wooden mallet / two fingertips / bare hands*, *saddled horses with no riders*, or *lower legs only (mouths not visible)*. If the model draws shouting faces, it will hallucinate yells into the audio track.
5. **Always use `360p` resolution**: Audio bitrate/quality does not require `720p/1080p`, while `360p` generates faster and transfers smaller MP4s.
6. **Mandatory audio tail clause**:
   > `AUDIO INSTRUCTION: Strictly raw, dry, close-miked unedited real-world physical Foley sound effects ONLY. ... ZERO background music, ZERO orchestral score, ZERO melody, ZERO dialogue, ZERO human voices, ZERO shouts, ZERO grunts, ZERO groans, ZERO screams, ZERO crowd noise.`

---

## 3. Seven-Stage Autonomous Production Workflow (`gsfx.py`)

Toolkit path: `game_sound_effects_creator/gsfx.py` (or `gsfx` if `pip install -e .`).

### Stage 1 — Audit Existing Bank & Build Prioritized Manifest (`P0 → P1 → P2`)
Inspect current `manifest.json` to find:
- Keys still on `"source": "dsp"` (especially UI turn drums / clicks & map feedback).
- Keys stitched from mismatched small packs (e.g. mining picks standing in for catapult boulders, pitched spear swings standing in for slings/trebuchets).
- Sub-bass-only hits (`300 Hz–6 kHz < -9 dB`), sluggish hits (`onset > 20 ms`), shared biome winds, or short loops (`< 30 s`).

### Stage 2 — Pre-Generation Prompt Lint (Hard Gate)
```sh
python3 gsfx.py lint manifest.json --strict --max-dur 15
```
Blocks music models (`lyria`/`suno`/`udio`), missing `ZERO background music` / `ZERO human voices`, missing physical Foley anchors, missing unmanned framing, overly dense hit spacing, and timestamps overflowing `duration`.

### Stage 3 — Resumable Multi-Endpoint Generation
```sh
# macOS authenticated AI Studio background Chrome tabs (auto-opens & auto-closes its own tabs)
python3 gsfx.py generate manifest.json --out out/raw \
  --endpoints "aistudio.google.com/gemini-omni-1.2-flash,aistudio.google.com/gemini-omni-1.1-flash" \
  --workers 2 --retries 1

# Public paid Gemini API (commercial release re-render)
GEMINI_API_KEY="$GEMINI_API_KEY" python3 gsfx.py generate manifest.json --out out/raw \
  --backend api --model gemini-omni-1.2-flash
```
- **Chrome JXA reliability**: binds by main PID (`pgrep -f "MacOS/Google Chrome$"`), scans windows dynamically (never hardcodes `windows[i]`), passes JS via temp file, locks AppleEvents across threads, mutes `<video>/<audio>`, immediately rejects `INVALID_AUDIO_MP4` silent downloads and retries automatically, switches endpoints on `RESOURCE_EXHAUSTED` / `Quota exceeded`, and **fails closed** on SSO redirects or consent dialogs.
- **Zero `ffmpeg` needed on macOS**: `/usr/bin/afconvert` decodes MPEG-4 AAC straight out of `.mp4` natively (`ffmpeg` auto-fallback on Linux/Windows).

### Stage 4 — Autonomous AI Self-Audit (Before Slicing!)
```sh
python3 gsfx.py inspect out/raw --manifest manifest.json --out out/inspect.json
python3 gsfx.py contact-sheet out/raw --out out/contact.jpg --cols 5
```
Inspect `out/contact.jpg` visually (`read_file`) AND handle every automated flag **before** showing the user:

| Auto Flag | Meaning | Autonomous Agent Action |
| :--- | :--- | :--- |
| `SILENT` | Dead audio track (`pk < 0.01`) | Delete file and `--force <id>` re-generate immediately. |
| `NEAR_CLIP(n)` | Sustained clipping (`>= 0.995`) | Soft-inspect or re-roll if distorted. |
| `DURATION_SHORT` | Model clamped clip (e.g. `10 s` instead of `15 s`) | Check whether requested hits survived; re-slice or tighten timestamps. |
| `MISSING_HITS(k/n)` | Fewer isolated strikes than requested (e.g. `seal` got `1/4`) | Re-roll once if quota allows; otherwise pass `--allow-pitch-fill` (`0.96× / 1.045×`) **and disclose clearly** in label & report. |
| `LOW_MID_BODY` | `300 Hz–6 kHz < -12 dB` | Enable continuous `balance_lows` (never abrupt piecewise EQ!) during slicing. |
| `NON_STEADY_LOOP` | Front/mid/back RMS drift `> 6 dB` | Increase `trim_head_s`/`trim_tail_s` to crop fade-in/fade-out, or re-roll. |
| `POSSIBLE_MUSIC_OR_VOICE_BLEED` | High sustained tonality + 3–8 Hz speech-band envelope modulation on dry `no_voice` Foley | Set `allow_tonal: true` only for true bells/horns/chimes; otherwise re-roll or keep amber `⚠` badge visible on audition card. |
| Visual contact sheet shows shouting faces / modern props | Wrong Foley scene generated | Re-roll with stricter unmanned/macro prompt before audition. |

### Stage 5 — Auto-Slice, 36 s Seamless Loop Tiling & BS.1770 Mastering
```sh
python3 gsfx.py slice manifest.json --raw-dir out/raw --out out/new_sfx \
  --baseline-manifest path/to/game/assets/audio/sfx/manifest.json \
  --baseline-dir path/to/game/assets/audio/sfx
```
- Snaps hit heads to `2 ms` before transient (`onset <= 20 ms`); preserves brief `lead_in_s` (`120–180 ms`) for `texture` keys with mechanical build-up (catapult rope creak, cavalry gallop approach).
- Uses **BS.1770-4 K-weighted** `400 ms` momentary LUFS (one-shots) and gated integrated LUFS (loops). Aligns all variants of a key to a common floor (`spread <= 0.2 LU`) and computes exact `manifest.json` `gain` matching old effective LUFS (**apples-to-apples blind A/B, zero "louder sounds better" bias!**).
- Tiles continuous clips into `36 s` stereo loops with alternating micro-pitch (`0.974–1.026`), equal-power cosine crossfades, circular wrap seam, and `0.14 s` AAC encoder-delay mirror padding.
- Note on stereo WAV decoding: ALWAYS use `audio_io.read_wav_float32` (never Python stdlib `wave.open`, which crashes with `wave.Error: unknown format: 65534` on `WAVE_FORMAT_EXTENSIBLE` produced by macOS `afconvert`!).

### Stage 6 — Fail-Closed Objective QA Gate & Interactive A/B Audition
```sh
python3 gsfx.py qa out/new_sfx/manifest.json --specs manifest.json \
  --old-manifest out/old_sfx/manifest.json --slice-report out/new_sfx/slice_report.json \
  --json-out out/metrics.json --md-out out/metrics.md --table

python3 gsfx.py audition --dir out/new_sfx --old-dir out/old_sfx \
  --metrics out/metrics.json --slice-report out/new_sfx/slice_report.json \
  --title "SFX Wave A/B Audition" --out out/audition.html

python3 gsfx.py serve 8795 --root .
```
Verify **100% of referenced `.m4a` URLs return HTTP `206`**, capture one **silent** headless screenshot to confirm clean layout & zero JS errors, and hand the URL + Markdown objective table to the user. Wait for explicit approval (`复制结果`) before touching production assets.

### Stage 7 — Honest 1:1 Installation, Overwrite Protection & Provenance Ledger
- Copy approved variants **1:1 into existing filenames** (zero orphan audio files, unchanged release bundle count). When choosing a subset of equally-approved candidates, pick the sharpest `onset_ms` + cleanest `mid_share_db`.
- **Never tag AI audio as `"cc0"`**: define a single SSOT `SHIPPED_REAL_SOURCES = ("cc0", "ai_sfx", "licensed")`. Tag AI Foley honestly as `"source": "ai_sfx"`.
- **Protect `"ai_sfx"` against bulk rebuilds**: CC0/DSP batch scripts MUST skip existing `"ai_sfx"` / `"licensed"` keys unless the user passes an explicit `--key <k>` override.
- **Record exact provenance & guard privacy**: store `sha256` / `sha256_16`, `source_kind: "ai_sfx"` (or `"ai_audio_sfx"`), `provider`, `host`, `model`, exact verbatim `prompt`, `slice_window_s` timestamps, post-processing string, and decision ref in the project's private media prompt ledger (`ai_sfx_ledger.json`, supporting cue-grouped `cues` or flat `assets` schemas). **Never expose internal preview hostnames (e.g. `*.corp.*`) in client-shipped `manifest.json` or `CREDITS.md`**. Verify with:
  ```sh
  python3 gsfx.py audit-ledger ai_sfx_ledger.json --manifest manifest.json --base-dir assets/audio/sfx --credits CREDITS.md
  ```
- **Bank-level anti-fatigue, true-peak & budget gate (`gsfx.py audit-bank`)**: Run `python3 gsfx.py audit-bank manifest.json --max-disk-mb 25 --max-ram-mb 80` before release to verify 4× oversampled True Peak `<= -1.0 dBTP`, zero DC offset clicks (`<= 0.015`), zero near-clone round-robin variants (supports both `sounds`/`files` and `cues`/`variants` manifests), and automatic **Steam 2026 two-tier AI disclosure** tagging (`ai_sfx` keys require Steamworks player-facing AI disclosure; pure CC0/licensed banks do not).
- **Pre-release commercial compliance**: if any clip came from a dogfood/preview host or Flow preview rather than a paid public API, mark `needs_commercial_rerender: true` (or `commercial_release_status: "requires_public_paid_api_or_licensed_replacement"`) and schedule a public paid API re-render (`--backend api`) before commercial launch.
- Land edits in an isolated `git worktree`, run the repo's full gate before pushing, sync the primary mirror, stop the temp preview port, close temp Chrome tabs, and remove the worktree.

---

## 4. Five-Layer Anti-Fatigue Venue Audio Architecture (Theater / Dialogue / Strategy)

For narrative theaters, councils, and repeatable dialogue scenes, structure audio around `venues.json` + `story_audio.json` instead of ad-hoc per-screen sound triggers (full spec: [docs/VENUE_AUDIO_ARCHITECTURE.md](../../docs/VENUE_AUDIO_ARCHITECTURE.md)):

1. **Layer 1 — Structured `venue_id` SSOT**: Resolve `venue_id` strictly from structured IDs (`explicit venue_id` → `event/node` → `chapter/route` → `entity_overrides` → `role_venues` → `default_venue`). Never parse localized display strings.
2. **Layer 2 — Multi-Layer Ambience + Dynamic Lowpass + Silent BGM**: Pair each venue's `30 s+` stereo base bed with conditional seasonal/situational overlays (`winter_rain`, `summer_night`, `unrest_high`) using smooth per-layer `BiquadFilterNode` lowpass transitions, plus restrained `bgm: "silence"` mode (suspending BGM watchdogs) and per-scene `bgm_gain_mult`.
3. **Layer 3 — Outdoor-Aware Entry/Exit Bridges**: Route entry/exit cues by scene mode & outcome (`manual`, `passive`, `crisis`, `breakdown`) and automatically suppress indoor door cues when `outdoor: true`.
4. **Layer 4 — D-Class Situational Foley & Synonym Slots (`StoryCueScheduler`)**: Group room actions into synonym slots (`hospitality`, `seating`, `documents`, `doors_enter`, `doors_exit`, `pacing` — 3–7 cues each). Prioritize explicit prop-synced `sfx_cues` over generic slot rolls; weight picks by `archetype_weights` (`×2.2`), `entity_overrides.cue_bias` (`×2.0`), and a **3-scene LRU** (`×0.35`); deduplicate per dialogue session; fire one-shot event chimes (e.g. `intel_revealed`) at most once per session.
5. **Layer 5 — E-Class Venue Accents (`AccentScheduler`) & Zero-RNG Staging Parity**: Scatter quiet (`-14..-17 dB`) spatialized accents (`pan ±0.18`, `gain ±1.5 dB`, `cooldown_s >= 28`, `only_rain`/`only_crisis`) every `16–60 s` while preserving continuous timers across same-venue stage steps (`venue_id|isCrisis|isRainy` with `isRainy` derived from active rain ambience). Select prop-synced staging variants via pure SHA-256 (`venue_audio.deterministic_hash_pick`, zero PRNG/state-hash mutation) and share the exact 32-bit Knuth seasonal rain hash (`venue_audio.is_deterministic_rainy_week`) across Python and JS.

Validate the full 5-layer venue graph in CI:
```sh
python3 gsfx.py audit-venue venues.json --manifest manifest.json --story-audio story_audio.json --require-native
```

---

## 5. Reference Checklist (Before Sending Audition Link to User)
- [ ] All prompts passed `gsfx.py lint --strict` (zero music models for SFX, zero timestamp overflow).
- [ ] Every temp Chrome tab closed; media stayed muted throughout.
- [ ] `gsfx.py inspect` run on 100% of raw files; `SILENT` clips re-rolled; `MISSING_HITS` / bleed flags resolved or surfaced as amber `⚠` badges.
- [ ] Visual `contact.jpg` inspected via `read_file` (no unexpected shouting crowds / wrong props).
- [ ] `gsfx.py qa` passed on all hard gates (`onset <= 20 ms`, `mid >= -9 dB` for `impact`/`heavy`, `spread <= 1.5 LU`, `loop >= 30 s`, `seam <= 2.5 dB`).
- [ ] Old vs New effective LUFS matched within `<= 0.3 LU`.
- [ ] Served via HTTP `206` Byte-Range `no-cache` server on a non-primary port; 100% `.m4a` URLs checked `206`; silent screenshot inspected with zero JS errors.
- [ ] Zero tracked production files modified until user approves.
