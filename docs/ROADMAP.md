# Roadmap / Future Work

Items here are designed but not implemented. Do not implement without explicit sign-off.

---

## Dynamic Voice Switching

**Goal**: Let users (and optionally the AI itself) switch the bot's voice on the fly, without a restart.

### Voice Registry

A mapping of voice names to their TTS + RVC configuration:

```python
VOICE_REGISTRY = {
    "miku":    {"kokoro_voice": "af_sky",   "rvc_model": "miku.pth"},
    "default": {"kokoro_voice": "af",       "rvc_model": None},
    # add more entries here
}
```

- Each entry has a `kokoro_voice` (Kokoro speaker ID) and an optional `rvc_model` (path or `None` to skip RVC).
- Registry lives in a config file or environment variable, not hardcoded, so it can be extended without code changes.
- Current default voice is Miku (`rvc_model=miku.pth`).

### Command Design

Prefix-only (slash limit is full). Proposed: `!voice <name>`

- Scoped per-guild; a per-user override is a stretch goal.
- Admin-only or open to all users — decide before implementing.
- Invalid name → list available voices in the error response.
- Persists across restarts via `data/voice_state.json` (follows the existing JSON-file pattern).

```
!voice miku       # switch to Miku (Kokoro af_sky + RVC)
!voice default    # switch to bare Kokoro, no RVC
!voice list       # show available voices and which is active
```

### Hot-Swap Considerations

**RVC model load time**: RVC models take 1–4 seconds to load on first use (VRAM copy + weight init). Options:
1. **Lazy load on first use** (current behavior) — simplest, causes a one-time latency spike on switch.
2. **Pre-load all registered models at startup** — eliminates switch latency but increases idle VRAM by ~300–500 MB per model; only practical if registry is small (2–3 models).
3. **LRU cache with a max of 2 loaded models** — balanced option; keeps current + previous model hot.

Recommendation: start with lazy load (option 1), add LRU cache if voice switching becomes frequent.

**VRAM cost**: Each RVC model is ~300–500 MB. With 16 GB total and ~6–7 GB used by LLM + TTS + Whisper at peak, there is headroom for 2–3 RVC models resident simultaneously.

**Mid-playback behavior**: Two options:
- **Finish current utterance, switch for next** — cleanest UX; voice change takes effect at sentence boundary.
- **Interrupt immediately** — jarring but fast. Not recommended.

Recommended: finish-current-utterance. The voice cog should check the active voice at the start of each TTS call, not mid-generation.

### AI-Initiated Voice Switching (Stretch Goal)

The assistant could switch its own voice in response to context — e.g., use a different persona voice when the `!roast` command is active vs. `!ask`. Design notes:

- Add an optional `voice_override: str | None` return value to `_build_reply`, or a side-channel `asyncio.Event`.
- The voice cog subscribes to voice-change events from the assistant cog.
- Risk: persona-driven voice changes can feel gimmicky. Only implement if there's a clear use case beyond "roast mode sounds different."
- Gate behind a `VOICE_AI_SWITCHING=true` env flag so it's off by default.

### Implementation Order

1. Voice registry + JSON persistence
2. `!voice` prefix command (read/write registry)
3. Wire active voice into TTS call path
4. Hot-swap: lazy load first, LRU cache as a follow-up PR
5. (Optional) AI-initiated switching
