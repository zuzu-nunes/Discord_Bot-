# Media + AI Server Build Plan — Asus Zephyrus G16

**Host:** Asus Zephyrus G16  
**CPU:** Intel Core Ultra 9 (Meteor Lake-P)  
**GPU:** Intel Arc iGPU (Meteor Lake-P) + NVIDIA AD103M RTX 4090 Laptop  
**OS:** Fedora 44, fresh install, full-disk LUKS encryption, SELinux enforcing  
**Kernel:** 7.0.9-205.fc44.x86_64  

---

## System Layout (verified 2026-05-28)

```
nvme0n1
├─ nvme0n1p1   600M   /boot/efi   (EFI System Partition)
├─ nvme0n1p2     2G   /boot
└─ nvme0n1p3   1.9T   LUKS → Btrfs → / and /home
zram0            8G   [SWAP]
```

LUKS UUID: `78eddfa7-a377-413d-abf1-616b0ca6c55a`  
Boot: UEFI, Secure Boot **enabled**, booting via `shimx64.efi`

---

## Ground Rules

- Ask before any `sudo` command
- SELinux stays enforcing — work with it, never around it
- No random COPRs without flagging first
- Stop and show error on failure — no auto-retry workarounds

---

## Phase 4 — Verification ✅ COMPLETE (2026-05-28)

| Check | Result |
|---|---|
| UEFI | ✓ |
| Secure Boot | ✓ enabled |
| Intel Arc iGPU | ✓ `00:02.0` Meteor Lake-P Arc |
| NVIDIA AD103M 4090 | ✓ `01:00.0` |
| LUKS layout | ✓ clean single-partition LUKS/Btrfs |
| Fedora 44 | ✓ fc44, kernel 7.0.9-205 |
| EFI entries | ⚠ Stale Windows Boot Manager stub (Boot0000, VenHw path, no disk backing) — recommend removal with `efibootmgr --delete-bootnum 0000` before proceeding |

---

## Phase 5 — System Update + NVIDIA Driver (Secure Boot) ✅ COMPLETE (retroactively confirmed 2026-06-01)

### Steps

1. **Clean stale EFI entry**
   ```
   sudo efibootmgr --delete-bootnum 0000
   ```

2. **Full system update**
   ```
   sudo dnf upgrade --refresh -y
   sudo reboot
   ```

3. **RPM Fusion repos**
   ```
   sudo dnf install -y \
     https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm \
     https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$(rpm -E %fedora).noarch.rpm
   ```
   > ⚠ Verify f44 packages are available in RPM Fusion nonfree before proceeding

4. **NVIDIA driver + CUDA headers**
   ```
   sudo dnf install -y akmod-nvidia xorg-x11-drv-nvidia-cuda
   ```
   > akmod will build the kernel module; wait for `akmods` service to complete before rebooting

5. **MOK key generation for Secure Boot**
   ```
   sudo kmodgenca -a
   ```
   This generates a Machine Owner Key and signs the NVIDIA kmod.

6. **Enroll MOK**
   ```
   sudo mokutil --import /etc/pki/akmods/certs/public_key.der
   ```
   Set a one-time enrollment password. On next reboot, MOK Manager (blue screen) will appear — select Enroll MOK → Continue → enter password → reboot.

7. **Verify NVIDIA driver**
   ```
   nvidia-smi
   ```
   Expected: RTX 4090 Laptop GPU listed, driver version shown.

### Retroactive confirmation (2026-06-01)

`nvidia-smi` confirmed: RTX 4090 Laptop GPU, driver 595.71.05. Phases 6 (asusctl/supergfxctl hybrid mode), 8 (CDI toolkit), and 9 (Ollama GPU passthrough) all completed and all depend on a working NVIDIA driver — the driver was clearly installed as part of those phases even though this plan entry was never marked complete.

### Fedora 44 Notes
- fc44 is very fresh; confirm `akmod-nvidia` is available for f44 before installing
- `kmodgenca` is in the `akmods` package — may need `sudo dnf install akmods` first
- MOK enrollment password is single-use; don't lose it between reboot and MOK manager

---

## Phase 6 — Hybrid Graphics (asusctl/supergfxctl) ✅ COMPLETE (2026-05-31)

*Do not start until NVIDIA driver verified with `nvidia-smi`.*

- Add Asus COPR (flag before adding)
- Install `asusctl`, `supergfxctl`, `power-profiles-daemon`
- Configure hybrid mode (iGPU display, dGPU on-demand)
- Lid-close behavior: set `HandleLidSwitch=ignore` in `/etc/systemd/logind.conf`

---

## Phase 7 — Jellyfin (Podman, Intel QSV) ✅ COMPLETE (2026-05-31)

- Rootful Podman container via Quadlet (`/etc/containers/systemd/jellyfin.container`)
- Intel iGPU (`/dev/dri/renderD129`) passed through for QSV transcoding
- SELinux: `:Z` volume flags, `container_use_devices` boolean enabled
- firewalld: port 8096 open on FedoraWorkstation zone (wlo1)
- Data dirs: `/opt/jellyfin/{config,cache,media}`

---

## Phase 8 — NVIDIA Container Toolkit + CDI ✅ COMPLETE (2026-05-31)

- Install `nvidia-container-toolkit`
- Generate CDI spec: `nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`
- Verify CDI device visible to Podman

---

## Phase 9 — Ollama in Podman (Hermes 3) ✅ COMPLETE (2026-05-31)

- Rootful Podman, Ollama image
- NVIDIA CDI device passthrough
- Bind to `127.0.0.1:11434` only
- Pull and run Hermes 3

---

## Phase 10 — Open WebUI ✅ COMPLETE (2026-05-31)

- Podman container, host network mode to reach Ollama on localhost
- Personal assistant front-end at http://localhost:8080

---

## Phase 11 — Discord Bot (Host Python venv) ✅ COMPLETE (2026-05-31)

- Host-side Python venv (not containerized)
- Economy + TCG bot
- Talks to Ollama at `127.0.0.1:11434`

---

## Phase 12 — Local TTS (Kokoro POC) ✅ COMPLETE (2026-06-01)

### Module path

```
/home/<you>/tts_module/
├── pyproject.toml
├── requirements.txt
├── scripts/
│   └── test_tts.py          # standalone smoke-test, writes test_output.wav
└── tts_module/
    ├── __init__.py
    ├── base.py               # TTSBackend ABC
    ├── config.py             # KokoroConfig (voice map, device, lang_code)
    └── kokoro_backend.py     # KokoroBackend + audio format conversion
```

### Bot venv install command

```bash
pip install -e /home/<you>/tts_module
```

Run from the Discord bot's venv. Pulls in `kokoro==0.9.4`, `misaki[en]`, `soxr==1.1.0`, `numpy`, `torch`. Torch must be installed **before** running this if you want the CPU-only wheel (saves ~1.8 GB):

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -e /home/<you>/tts_module
```

For CUDA (4090) later, swap the torch index URL to `https://download.pytorch.org/whl/cu128` and set `device="cuda"` in `KokoroConfig`.

### TTSBackend interface (`tts_module/base.py`)

```python
class TTSBackend(ABC):
    def synthesize(self, text: str, voice: str) -> bytes:
        # Returns 48 kHz, stereo, signed 16-bit little-endian PCM bytes.
        ...

    def list_voices(self) -> list[str]:
        # Returns available friendly voice names.
        ...
```

`ChatterboxBackend` (future) implements this same interface — the bot cog never touches audio formats.

### Voice map (configurable via `KokoroConfig`)

| Friendly name | Kokoro voice ID |
|---|---|
| narrator | af_heart |
| hype | am_adam |
| assistant | af_sky |
| energetic | am_echo |

### System dependencies flagged

| Package | Status | Notes |
|---|---|---|
| `espeak-ng` | **already installed** (1.52.0-3.fc44) | `misaki[en]` pulls `espeakng-loader` which bundles the shared lib; system package is also present — no action needed |
| `python3.12` | **installed 2026-06-01** | `sudo dnf install python3.12` — required because kokoro `requires-python = ">=3.10,<3.13"` and system Python is 3.14 |

### Verified output (CPU, Intel Core Ultra 9)

```
Available voices: ['narrator', 'hype', 'assistant', 'energetic']
Synthesis time : 3.358s
Audio duration : 9.950s
Real-time factor: 0.34x  (faster than real-time)
Output written : /home/<you>/tts_module/test_output.wav
```

Format verified: 48 kHz, stereo, int16 LE — ready for `discord.py` `PCMAudio`.

### Notes

- First run downloads `hexgrad/Kokoro-82M` from HF Hub and `en-core-web-sm` spaCy model (both cached at `~/.cache/`); subsequent runs are instant.
- Two benign PyTorch warnings on import (weight_norm deprecation, LSTM dropout) — upstream kokoro model, not suppressible without patching the model weights.
- HF Hub unauthenticated warning is non-fatal; set `HF_TOKEN` env var to silence it.

---

## Phase 13 — Gated Voice + Assistant POC ✅ SUPERSEDED by Phase 15 (2026-06-03)

Original goal (simple `!speak` TTS POC) was absorbed into the full Voice Professor
implementation.  All objectives met and exceeded — see Phase 15.

---

## Phase 14 — Group Roast Assistant + Per-User Memory ✅ COMPLETE (2026-06-01)

### What shipped

- **`cogs/assistant.py`** — Summon-only roast comedian cog
  - Responds ONLY when explicitly summoned: `!ai <msg>`, `!roast [@user]`, or @mention
  - No passive channel listening — `on_message` checks for bot mention before doing anything
  - Channel-gated via `lb._ensure_allowed_channel` (commands) / `lb._is_allowed_text_channel` (mention, no strike penalty)
  - `!forgetme` — any user can wipe their own memory namespace
- **`utils/assistant_memory.py`** — Mem0 wrapper (data boundary, cog never touches the store directly)
  - Lazily initialises Mem0 on first use — bot starts fine even if `mem0ai` not yet installed
  - Scoped by `str(user_id)` — owner and non-owner are guaranteed separate namespaces
  - Config in one place: `_MEM0_CONFIG` (LLM model, embed model, vector store path all via env vars)
  - Handles both the old list return format and new `{"results": [...]}` format from mem0
- **`utils/llm.py`** — Added `generate_chat(messages, ...)` for multi-turn conversations with system prompt
- **`requirements.txt`** — `mem0ai>=0.1.100`, `chromadb>=0.5.0`

### Persona

Mean/teasing roast comedian, PG-13. Targets behaviour, gameplay, and habits. No protected-class attacks, no slurs. Owner ID injected so the bot can needle them about being the operator — but they get roasted equally.

### Config / env vars

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama endpoint (shared with quest/trivia) |
| `OLLAMA_MODEL` | `qwen2.5:3b` | LLM for generation and Mem0 extraction |
| `OLLAMA_EMBED_MODEL` | `nomic-embed-text` | Ollama model for Mem0 embeddings |
| `ASSISTANT_MEMORY_PATH` | `data/assistant_memory` | ChromaDB persistence directory |

### Install steps (bot venv)

```bash
pip install mem0ai>=0.1.100 chromadb>=0.5.0
ollama pull nomic-embed-text
```

### Pre-flight checklist (verified 2026-06-01)

**Architecture note:** Bot runs as a rootless Podman container (`discord-bot:latest`, Python 3.12-slim, pasta network mode). The "host Python venv" is `/home/<you>/Discord_bot/.venv` (python3.12), used for dev/test only. Prod = container.

| Item | Status | Notes |
|---|---|---|
| Ollama responding | ✅ UP | `curl 127.0.0.1:11434` → "Ollama is running" |
| `hermes3:8b` pulled | ✅ pulled | Available but not what `OLLAMA_MODEL` resolves to (see below) |
| `qwen3:4b` pulled | ✅ pulled | **This is what `OLLAMA_MODEL` resolves to** in the container env |
| `qwen2.5:3b` pulled | ✅ pulled | Fallback default in code |
| `nomic-embed-text` pulled | ✅ pulled **2026-06-01** | Required for Mem0 embeddings |
| NVIDIA RTX 4090 | ✅ UP | driver 595.71.05, 16376 MiB VRAM |
| Discord bot container | ✅ UP | Running since 2026-05-31 |
| Jellyfin container | ✅ UP (healthy) | Rootful, `systemd-jellyfin`, port 8096, 23 h uptime |
| Open WebUI container | ✅ UP | Rootful, `open-webui`, port 8080, 22 h uptime |
| `mem0ai` in container | ❌ **NOT INSTALLED** | Container image predates requirements.txt update — **rebuild required** |
| `chromadb` in container | ❌ **NOT INSTALLED** | Same — rebuild required |
| `ASSISTANT_MEMORY_PATH` | ✅ correct | Defaults to `data/assistant_memory` → `/app/data/assistant_memory` → `/home/<you>/Discord_bot/data/assistant_memory` (Btrfs, mounted volume) |
| `OLLAMA_EMBED_MODEL` | ✅ not set (good) | Defaults to `nomic-embed-text` in code |
| PyNaCl | ✅ in container | Voice encryption ready |
| libopus | ✅ in container | `ctypes.util.find_library('opus')` → `libopus.so.0`, loads cleanly |
| FFmpeg | ✅ in container | Installed via Dockerfile |
| Test suite | ✅ 1062 passed | After fixing `EXPECTED_EXTENSIONS` in `tests/test_main.py` |

**⚠ OLLAMA_MODEL mismatch:** `hermes3:8b` is pulled but `OLLAMA_MODEL=qwen3:4b` in the container env. The assistant and memory layer use `qwen3:4b`. If you want hermes3 for the assistant, set `OLLAMA_MODEL=hermes3:8b` in `.env` before the next rebuild.

### Needs your action before first DEBUG_MODE run

1. **Container rebuild** — installs mem0ai and chromadb:
   ```bash
   cd /home/<you>/Discord_bot
   podman build -t discord-bot:latest .
   podman stop discord-bot && podman rm discord-bot
   podman run -d --name discord-bot \
     -v /home/<you>/Discord_bot/data:/app/data \
     --env-file /home/<you>/Discord_bot/.env \
     -e OLLAMA_HOST=http://host.containers.internal:11434 \
     -e OLLAMA_MODEL=qwen3:4b \
     discord-bot:latest
   ```

2. **Owner display name** (optional, cosmetic) — set `BOT_OWNER_NAME=YourName` in `.env`. The operator *ID* is already wired from `ECONOMY_GODS` (`constants.py:155`) — no code change needed.

3. **Test guild channel** — two paths:
   - **Permanent** (constants.py, requires rebuild): add your test channel ID to `DEFAULT_ALLOWED_TEXT_CHANNEL_IDS` at `utils/constants.py:122`
   - **Runtime, no rebuild** (recommended for testing): once bot is running in your test guild, use `!!config addchannel <channel_id>` (debug prefix). This writes to `data/config.json` (mounted volume) and survives restarts.

4. **`sudo podman ps`** — approve this to confirm Jellyfin and Open WebUI containers are up.

---

## Phase 15 — Voice Professor (full pipeline) ✅ COMPLETE (2026-06-03)

Full wake-word voice assistant built on top of the Phase 12 Kokoro TTS module.
Implemented in four incremental phases, all shipped in one session.

### Architecture

```
Discord voice (48 kHz stereo Opus)
        │  discord-ext-voice-recv  (decodes Opus → PCM per speaker)
        ▼
   Silero VAD  ── gates audio, emits utterance when speaker pauses
        ▼
  faster-whisper (CUDA, RTX 4090)  ── PCM → text
        ▼
   Wake-phrase check ("professor spanks", fuzzy SequenceMatcher)
   + conversation-window state machine (30 s silence → passive)
   + barge-in: user speech cancels current LLM stream + stops TTS
        ▼
   Ollama (hermes3:8b, streaming)  ── sentence-by-sentence tokens
        ▼
   Sentence boundary detector  ── enqueues each sentence as it completes
        ▼
   Kokoro TTS (CUDA, af_sky voice)  ── text → 48 kHz stereo int16 PCM
        ▼
   discord.PCMAudio playback → voice channel
```

### Files created / modified

| File | Change |
|---|---|
| `cogs/voice_professor.py` | New cog — all four phases |
| `utils/prof_audio.py` | New — STT helpers: resample, Silero VAD state machine, faster-whisper wrapper |
| `main.py` | Added `"cogs.voice_professor"` to `load_extensions()` |
| `requirements.txt` | Added STT deps (discord-ext-voice-recv, faster-whisper, silero-vad, numpy, soxr) + TTS deps (kokoro, misaki[en]) |
| `Containerfile` | CUDA torch pre-install step; added libgomp1, libsndfile1, libespeak-ng1 |
| `tests/test_main.py` | Added `"cogs.voice_professor"` to `EXPECTED_EXTENSIONS` |
| `models/whisper/` | Created — host-side volume mount for faster-whisper model cache |
| `models/kokoro/` | Created — host-side volume mount for HuggingFace / Kokoro model cache |

### What each phase shipped

**Phase 1** — join/leave + GPU STT transcription to logs
- `!professor join` / `!professor leave` (prefix-only; slash limit full)
- `discord-ext-voice-recv` sink → Silero VAD → faster-whisper on CUDA
- Transcriptions logged at WARNING level with `[PROFESSOR STT]` prefix

**Phase 2** — wake phrase + conversation window + Hermes text reply
- Three-stage fuzzy wake-phrase detection (exact → token-set → sliding n-gram SequenceMatcher ≥ 0.75)
- Conversation window: active 30 s, resets on each utterance, posts dismissal on expiry
- LLM reply (batch) posted as dark-red embed in the text channel

**Phase 3** — Kokoro TTS playback
- `KokoroBackend(device="cuda")` synthesises replies into 48 kHz stereo int16 PCM
- `discord.PCMAudio` plays it into the voice channel via a background `asyncio.Queue` worker
- Markdown stripped before TTS; sequential playback via single-worker tts_executor
- Graceful fallback: if tts_module not mounted, cog runs in Phase 2 text-only mode

**Phase 4** — sentence-streaming + barge-in
- Ollama `stream=True`: tokens fed to `_flush_sentences()` as they arrive; each complete sentence pushed to TTS queue immediately (Kokoro starts sentence 1 while Hermes generates sentence 2)
- Sentence boundary regex handles abbreviations (Dr., Mr.) and decimals (3.14)
- Barge-in: any user utterance while bot is speaking or streaming cancels `_llm_task` (releases asyncio.Lock cleanly), drains queue, calls `vc.stop()`, discards in-flight synthesis via `_barge_in_active` flag

### Container rebuild command

```bash
cd /home/<you>/Discord_bot
podman build -t discord-bot:latest .
podman rm -f discord-bot

podman run -d --name discord-bot \
  --device nvidia.com/gpu=all \
  -p 127.0.0.1:8765:8765 \
  -v /home/<you>/Discord_bot/data:/app/data:Z \
  -v /home/<you>/Discord_bot/models:/app/models:Z \
  -v /home/<you>/tts_module/tts_module:/app/tts_module:Z \
  -v /home/<you>/Discord_bot/activity/dist:/app/activity/dist:Z \
  --env-file /home/<you>/Discord_bot/.env \
  -e OLLAMA_HOST=http://host.containers.internal:11434 \
  -e HF_HOME=/app/models/kokoro \
  -e ACTIVITY_STATIC_DIR=/app/activity/dist \
  discord-bot:latest
```

**Key additions vs Phase 14 run command:**
- `--device nvidia.com/gpu=all` — CDI GPU passthrough for Whisper + Kokoro CUDA
- `-p 127.0.0.1:8765:8765` — exposes Activity API port to host (needed for Cloudflare tunnel)
- `-v .../models:/app/models:Z` — persists Whisper + Kokoro model caches across rebuilds
- `-v .../tts_module/tts_module:/app/tts_module:Z` — mounts the Kokoro package
- `-v .../activity/dist:/app/activity/dist:Z` — mounts built Activity client (rebuild with `npm run build` after client changes)
- `-e HF_HOME=/app/models/kokoro` — HuggingFace cache lands on the host volume
- `-e ACTIVITY_STATIC_DIR=/app/activity/dist` — tells bot to serve the Activity client

### Activity client rebuild

After any changes to `activity/src/`:

```bash
cd /home/<you>/Discord_bot/activity && npm run build
```

No container restart needed — the `dist/` volume mount picks up changes immediately.

### Cloudflare tunnel (required for in-Discord Activity)

Quick tunnel (ephemeral — hostname changes each run, update URL Mapping in Dev Portal):
```bash
cloudflared tunnel --url http://localhost:8765
```

Named tunnel (stable hostname — see §D of docs/DISCORD_ACTIVITY_PLAN.md for setup).

**Dev Portal checklist after each tunnel restart (quick tunnel only):**
- Activities → URL Mappings → update TARGET to new hostname
- Activities → Settings → Activity URL override must be EMPTY (if set, app owner gets launched in browser instead of Discord iframe)

### Env vars

| Variable | Default | Purpose |
|---|---|---|
| `PROFESSOR_WAKE_PHRASE` | `professor spanks` | Activation phrase (case-insensitive, fuzzy-matched) |
| `PROFESSOR_CONVO_WINDOW_SECONDS` | `30` | Silence timeout before returning to passive |
| `PROFESSOR_MAX_HISTORY` | `10` | Rolling turns kept per session |
| `PROFESSOR_VOICE_MODEL` | inherits `OLLAMA_MODEL` | Override LLM model for voice only |
| `PROFESSOR_TTS_VOICE` | `assistant` | Kokoro voice (narrator / hype / assistant / energetic) |
| `PROFESSOR_TTS_DEVICE` | `cuda` | `cuda` or `cpu` for Kokoro synthesis |
| `PROFESSOR_WHISPER_MODEL` | `base.en` | faster-whisper model size (tiny.en → large-v3) |
| `PROFESSOR_MODEL_CACHE` | `/app/models/whisper` | faster-whisper download directory |
| `PROFESSOR_SYSTEM_PROMPT` | built-in persona | Full system prompt override |
| `PROFESSOR_VAD_THRESHOLD` | `0.5` | Silero VAD speech probability cutoff |
| `PROFESSOR_SILENCE_CHUNKS` | `15` | Consecutive non-speech chunks (×20 ms) to end utterance |
| `HF_HOME` | (unset) | Set to `/app/models/kokoro` in run command for persistent cache |

### First-run model downloads

On the first `!professor join` the following download automatically and cache to the host volume:
- `base.en` Whisper model → `models/whisper/` (~145 MB)
- `hexgrad/Kokoro-82M` → `models/kokoro/` (~330 MB via HuggingFace Hub)

Subsequent runs are instant (already cached). To upgrade Whisper accuracy at the cost of latency, set `PROFESSOR_WHISPER_MODEL=small.en` (242 MB) or `large-v3` (1.5 GB).

### Usage

```
!professor               — show status (TTS loaded, wake phrase, model)
!professor join          — join your current VC and start listening
!professor leave         — stop listening and disconnect
```

Say **"professor spanks"** (or a close STT approximation) to activate. The bot replies via TTS and posts a text embed. Each response resets the 30 s silence timer. Speak while the bot is talking to barge in — it stops immediately and answers you.

### Admin gate

All commands check `lb._is_admin_user(ctx.author.id)`. Non-admins get a 🔒 reaction and no response.

---

## Security Posture

- SELinux: enforcing at all times
- firewalld: LAN-only for Jellyfin; Ollama not exposed externally
- Secure Boot: MOK-signed NVIDIA kmod
- LUKS: full-disk encryption on NVMe
- Rootful Podman with `:Z` SELinux volume labels
