"""Audio-processing helpers for the VoiceProfessor cog (Phase 1).

Pipeline per utterance:
    Discord PCM (48 kHz stereo int16)
      → resample to 16 kHz mono float32   [soxr, in write() thread]
      → Silero VAD on 512-sample chunks   [torch CPU, in write() thread]
      → utterance boundary detection
      → on_utterance callback
      → faster-whisper transcription      [CTranslate2/CUDA, in thread pool]
"""

import logging
import os
import threading
from collections import defaultdict
from typing import Callable

import numpy as np
import soxr
import torch

logger = logging.getLogger(__name__)
# Force INFO visible even when the root logger is set to WARNING.
logger.setLevel(logging.INFO)

# ── Audio format constants ──────────────────────────────────────────────────
_DISCORD_RATE = 48_000
_DISCORD_CH   = 2
_WHISPER_RATE = 16_000
_VAD_CHUNK    = 512      # Silero expects exactly 512 samples at 16 kHz (≈32 ms)

# ── VAD / utterance-boundary tuning ────────────────────────────────────────
_SPEECH_PROB       = float(os.environ.get("PROFESSOR_VAD_THRESHOLD", "0.3"))
_SILENCE_TO_END    = int(os.environ.get("PROFESSOR_SILENCE_CHUNKS", "15"))  # ≈300 ms
_MIN_SPEECH_CHUNKS = int(os.environ.get("PROFESSOR_MIN_SPEECH_CHUNKS", "1"))  # single clear chunk is enough

# ── Whisper config (env overrides) ──────────────────────────────────────────
WHISPER_MODEL_SIZE  = os.environ.get("PROFESSOR_WHISPER_MODEL", "base.en")
WHISPER_MODEL_CACHE = os.environ.get("PROFESSOR_MODEL_CACHE", "/app/models/whisper")


# ── Singleton model loading (thread-safe) ───────────────────────────────────

_vad_model:     object | None = None
_whisper_model: object | None = None
_vad_lock     = threading.Lock()
_whisper_lock = threading.Lock()


def load_vad_model():
    """Return (and lazily load) the Silero VAD model on CPU."""
    global _vad_model
    with _vad_lock:
        if _vad_model is None:
            from silero_vad import load_silero_vad  # type: ignore
            logger.info("Loading Silero VAD model (CPU)…")
            _vad_model = load_silero_vad()
            _vad_model.eval()
            logger.info("Silero VAD ready.")
    return _vad_model


def load_whisper_model():
    """Return (and lazily load) the faster-whisper model."""
    global _whisper_model
    with _whisper_lock:
        if _whisper_model is None:
            from faster_whisper import WhisperModel  # type: ignore
            device  = "cuda" if torch.cuda.is_available() else "cpu"
            compute = "float16" if device == "cuda" else "int8"
            logger.info(
                "Loading faster-whisper '%s' (device=%s compute_type=%s)…",
                WHISPER_MODEL_SIZE, device, compute,
            )
            _whisper_model = WhisperModel(
                WHISPER_MODEL_SIZE,
                device=device,
                compute_type=compute,
                download_root=WHISPER_MODEL_CACHE,
            )
            logger.info("faster-whisper ready (CUDA=%s).", torch.cuda.is_available())
    return _whisper_model


def load_models() -> None:
    """Eagerly load both models. Call from run_in_executor at cog startup."""
    load_vad_model()
    load_whisper_model()


# ── Audio conversion ────────────────────────────────────────────────────────

def discord_pcm_to_whisper(raw: bytes) -> np.ndarray:
    """Convert one 20 ms Discord PCM frame to a 16 kHz mono float32 array.

    Input:  48 kHz, stereo, signed 16-bit little-endian bytes (3840 bytes/frame)
    Output: 16 kHz, mono, float32 (320 samples/frame)
    """
    samples = np.frombuffer(raw, dtype=np.int16)
    stereo  = samples.reshape(-1, _DISCORD_CH)
    mono    = stereo.mean(axis=1).astype(np.float32) / 32_768.0
    return soxr.resample(mono, _DISCORD_RATE, _WHISPER_RATE)


# ── Whisper transcription (runs in thread pool) ─────────────────────────────

def transcribe(audio: np.ndarray) -> tuple[str, list[dict]]:
    """Transcribe a 16 kHz mono float32 audio array.  Blocking — call from executor.

    Returns (kept_text, dropped) where dropped is a list of
    {"text": str, "reason": str} dicts for structured logging.
    """
    model = load_whisper_model()
    segments, _ = model.transcribe(
        audio,
        language="en",
        beam_size=5,
        vad_filter=False,              # we already ran our own VAD gate
        condition_on_previous_text=False,  # prevent hallucinations from bleeding across segments
    )
    # Common Whisper hallucinations on near-silent audio — block regardless of nsp.
    _HALLUCINATION_PHRASES = {
        "thanks for watching", "thank you for watching",
        "please subscribe", "like and subscribe", "subscribe to my channel",
        "see you in the next video", "see you next time",
    }

    seg_list = list(segments)
    kept: list = []
    dropped_log: list[str] = []
    dropped_structured: list[dict] = []
    for seg in seg_list:
        text_lower = seg.text.strip().lower()
        is_hallucination = any(phrase in text_lower for phrase in _HALLUCINATION_PHRASES)
        if seg.no_speech_prob >= 0.6:
            reason = f"nsp={seg.no_speech_prob:.2f}"
            dropped_log.append(f"{seg.text!r}({reason})")
            dropped_structured.append({"text": seg.text.strip(), "reason": reason})
        elif is_hallucination:
            dropped_log.append(f"{seg.text!r}(hallucination-denylist)")
            dropped_structured.append({"text": seg.text.strip(), "reason": "hallucination-denylist"})
        else:
            kept.append(seg)
    if dropped_log:
        logger.warning("[PROF-DIAG] Whisper dropped: %s", ", ".join(dropped_log))
    for seg in kept:
        if seg.text.strip():
            logger.warning("[PROF-DIAG] Whisper kept: %r nsp=%.2f", seg.text, seg.no_speech_prob)
    return " ".join(seg.text for seg in kept).strip(), dropped_structured


# ── Per-speaker VAD state machine ───────────────────────────────────────────

class _SpeakerState:
    __slots__ = (
        "speaking", "silence_chunks", "speech_chunks",
        "audio_chunks", "vad_buffer", "vad_h", "vad_c",
    )

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.speaking:       bool              = False
        self.silence_chunks: int               = 0
        self.speech_chunks:  int               = 0
        self.audio_chunks:   list[np.ndarray]  = []
        self.vad_buffer:     np.ndarray        = np.empty(0, dtype=np.float32)
        # Per-speaker Silero VAD LSTM hidden state — prevents one speaker's
        # audio from contaminating another speaker's temporal context.
        self.vad_h: object = None
        self.vad_c: object = None


class PerSpeakerBuffer:
    """Thread-safe, per-speaker VAD + utterance detector.

    Call push_frame() from the voice_recv receive thread (≈50 Hz per speaker).
    on_utterance(user_id, display_name, audio_16k_mono_f32) fires from that
    same thread when a complete utterance is detected.  Callers must dispatch
    heavy work (Whisper) to a thread pool from the callback.
    """

    def __init__(
        self,
        on_utterance: Callable[[int, str, np.ndarray], None],
    ) -> None:
        self._on_utterance = on_utterance
        self._states: dict[int, _SpeakerState] = defaultdict(_SpeakerState)
        self._lock = threading.Lock()

    def push_frame(
        self,
        user_id: int,
        display_name: str,
        pcm_bytes: bytes,
    ) -> None:
        """Process one 20 ms Discord PCM frame for a speaker.

        Resamples, runs VAD, and fires on_utterance when a complete
        utterance boundary is detected.  Called from voice_recv thread.
        """
        resampled = discord_pcm_to_whisper(pcm_bytes)
        vad       = load_vad_model()
        emit: np.ndarray | None = None

        with self._lock:
            state = self._states[user_id]
            state.audio_chunks.append(resampled)
            state.vad_buffer = np.concatenate([state.vad_buffer, resampled])

            # Restore this speaker's LSTM hidden state so speakers don't
            # contaminate each other's temporal context.
            try:
                if state.vad_h is not None:
                    vad._h = state.vad_h
                    vad._c = state.vad_c
                else:
                    vad.reset_states()
            except Exception:
                pass

            # Run VAD on as many complete 512-sample chunks as we have buffered.
            is_speech = False
            while len(state.vad_buffer) >= _VAD_CHUNK:
                chunk = state.vad_buffer[:_VAD_CHUNK]
                state.vad_buffer = state.vad_buffer[_VAD_CHUNK:]
                try:
                    prob = vad(torch.from_numpy(chunk), _WHISPER_RATE).item()
                    logger.warning("[PROF-DIAG] VAD prob=%.3f user=%s speaking=%s speech_chunks=%d", prob, display_name, state.speaking, state.speech_chunks)
                    if prob >= _SPEECH_PROB:
                        is_speech = True
                except Exception:
                    logger.warning("[PROF-DIAG] VAD inference error", exc_info=True)

            # Save this speaker's LSTM state back.
            try:
                import torch as _torch
                state.vad_h = vad._h.clone().detach()
                state.vad_c = vad._c.clone().detach()
            except Exception:
                pass

            if is_speech:
                state.speaking       = True
                state.silence_chunks = 0
                state.speech_chunks += 1
            elif state.speaking:
                state.silence_chunks += 1

            if (
                state.speaking
                and state.silence_chunks >= _SILENCE_TO_END
                and state.speech_chunks  >= _MIN_SPEECH_CHUNKS
            ):
                emit = np.concatenate(state.audio_chunks)
                state.reset()
            # else: cap unbounded growth — drop oldest audio if no speech detected
            elif not state.speaking and len(state.audio_chunks) > 250:
                # ~5 s of non-speech: clear to avoid memory growth from muted mics
                state.audio_chunks = []
                state.vad_buffer   = np.empty(0, dtype=np.float32)

        if emit is not None:
            self._on_utterance(user_id, display_name, emit)
