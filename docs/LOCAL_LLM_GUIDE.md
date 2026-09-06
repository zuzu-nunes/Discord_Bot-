# Local LLM Guide

This guide covers setting up and using the local LLM system for RPG quest generation as an alternative to the Google Gemini API.

## Overview

The bot can generate RPG quests using either:
- **Gemini API** (cloud, requires API key, daily limits, fast)
- **Ollama** (local, free, no limits, slower on CPU)

The toggle is `USE_LOCAL_LLM` in `cogs/rpg.py:34`. Currently defaults to `False` (Gemini).

## Why Local LLM?

- **Zero cost** — no API keys, no token billing, no usage limits
- **Privacy** — quest prompts never leave your machine
- **Reliability** — no dependency on Google's API availability
- **Rate limits** — only a 60-second per-user cooldown instead of daily caps

## Installing Ollama

### Windows (local development)

1. **Download the installer** from [ollama.com/download](https://ollama.com/download)
2. **Run the installer** — standard Windows setup wizard
3. **Verify installation** — open a terminal and run:
   ```bash
   ollama --version
   ```
   You should see a version number like `ollama version 0.x.x`.

4. Ollama runs as a background service automatically after installation. It listens on `http://localhost:11434`.

### Linux

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

### Podman (production)

Ollama runs on the host alongside the bot container. See [PODMAN_GUIDE.md](PODMAN_GUIDE.md) for container details.

## Installing Models

After Ollama is installed and running, you need to pull a model.

### Recommended: qwen2.5:3b

This is the default model configured in `utils/llm.py`. It was chosen for:
- Excellent structured JSON output (designed for it)
- Small footprint (~2 GB download, ~3-4 GB RAM during generation)
- Good instruction-following for a model this size

```bash
# Local install
ollama pull qwen2.5:3b

# Docker install
docker exec ollama ollama pull qwen2.5:3b
```

### Alternative: qwen2.5:7b (better quality)

If quest narratives from the 3B model aren't creative enough, the 7B version produces noticeably better writing at the cost of more resources.

```bash
ollama pull qwen2.5:7b
```

To use it, update `_DEFAULT_MODEL` in `utils/llm.py`:
```python
_DEFAULT_MODEL = "qwen2.5:7b"
```

| Model | Download | RAM (during gen) | RAM (idle) | Speed (CPU) |
|-------|----------|-----------------|------------|-------------|
| qwen2.5:1.5b | ~1 GB | ~2 GB | 0 | 5-15 sec |
| qwen2.5:3b | ~2 GB | ~3-4 GB | 0 | 10-30 sec |
| qwen2.5:7b | ~4.7 GB | ~6-7 GB | 0 | 30-60 sec |

**RAM when idle is 0** because Ollama automatically unloads the model after 5 minutes of inactivity (the bot also sets `keep_alive="0"` to unload immediately after each generation).

### Managing Models

```bash
# List installed models
ollama list

# Remove a model you no longer need
ollama rm qwen2.5:3b

# Pull a specific version/quantization
ollama pull qwen2.5:3b-q4_0

# Check available models at ollama.com/library
```

## Python Client

The `ollama` Python package is already in `requirements.txt`. If your venv doesn't have it:

```bash
pip install ollama
```

This is the client library only — it talks to the Ollama server over HTTP. It does NOT include the model runner itself (that's the Ollama install above).

## Enabling the Local LLM

1. **Verify Ollama is running:**
   ```bash
   ollama list
   ```
   Should show `qwen2.5:3b` (or whichever model you pulled).

2. **Flip the toggle** in `cogs/rpg.py:34`:
   ```python
   USE_LOCAL_LLM = True
   ```

3. **Restart the bot.** Quest generation commands will now use Ollama.

## How It Works

When `USE_LOCAL_LLM = True`:

1. User runs `!generatequest <id> <theme>`
2. Bot builds a prompt describing the quest structure needed
3. `utils/llm.py` sends the prompt to Ollama with `format="json"` (grammar-constrained output)
4. Ollama loads the model (if not already loaded), generates the response (~10-30 seconds)
5. `utils/llm.py` validates the JSON structure (title, nodes, start node, choices)
6. If valid, the quest is saved and the user sees a success embed
7. If invalid or Ollama is unreachable, the user sees a clear error message

### Rate Limiting

| Backend | Server daily limit | Per-user daily limit | Per-user cooldown |
|---------|-------------------|---------------------|-------------------|
| Gemini | Yes (configured) | Yes (3/day) | None |
| Ollama | None | None | 60 seconds |

## Configuration Reference

| Setting | Location | Default | Description |
|---------|----------|---------|-------------|
| `USE_LOCAL_LLM` | `cogs/rpg.py:34` | `False` | Toggle between Ollama and Gemini |
| `_DEFAULT_HOST` | `utils/llm.py` | `http://localhost:11434` | Ollama server URL (overridden by `OLLAMA_HOST` env var in Docker) |
| `_DEFAULT_MODEL` | `utils/llm.py` | `qwen2.5:3b` | Which Ollama model to use |
| `LOCAL_LLM_USER_COOLDOWN` | `cogs/rpg.py` | `60` | Seconds between generations per user |
| `GEMINI_API_KEY` | `.env` | — | Required only when `USE_LOCAL_LLM = False` |

## Troubleshooting

### "Ollama quest generation failed"
- Is Ollama running? Check `ollama list` (local) or `docker compose ps` (Docker)
- Is the model pulled? `ollama list` should show `qwen2.5:3b`
- Is the host correct? Local: `http://localhost:11434`. Docker: `http://ollama:11434` (set via `OLLAMA_HOST` env var)

### Generation is very slow (60+ seconds)
- Expected on CPU for 7B+ models. Try `qwen2.5:3b` or `qwen2.5:1.5b`
- First generation after idle is slower (model loading into memory). The bot now shows phased status embeds: "Loading AI model..." vs "Generating..." so users can see which phase is slow
- Generation calls have a 5-minute timeout — if the model hangs, the command will fail gracefully instead of waiting forever
- Use `!host` to check if the Ollama server is reachable and whether the model is loaded
- Check `docker stats` or Task Manager for CPU/memory bottlenecks

### "Model not found"
```bash
# Pull the model
ollama pull qwen2.5:3b

# Verify
ollama list
```

### JSON validation failures
- The model occasionally produces invalid quest structure. The bot catches this and shows an error. Just retry.
- If it happens frequently, try the 7B model (better at following complex JSON schemas)
- The `format="json"` parameter guarantees valid JSON syntax, but not correct quest schema. The validation in `utils/llm.py` catches schema issues.

### Ollama using too much memory
- The model auto-unloads after each generation (`keep_alive="0"`)
- If it's still using memory, restart: `ollama stop` or `docker compose restart ollama`
- Use a smaller model: `qwen2.5:1.5b` (~2 GB RAM)

## Future Plans

The current setup runs Gemini as the default with Ollama as an opt-in alternative. After real-world testing validates the local LLM quality:
1. Flip `USE_LOCAL_LLM = True` as the new default
2. Eventually remove the Gemini dependency entirely (`google-generativeai` package and `GEMINI_API_KEY`)

This is tracked in the [Master Improvement Plan](agent-progress-plans/MASTER_PLAN.md) under Phase 7 notes.
