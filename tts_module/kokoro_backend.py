import numpy as np
import soxr

from kokoro import KPipeline

from .base import TTSBackend
from .config import KokoroConfig

_KOKORO_RATE = 24_000
_DISCORD_RATE = 48_000
_DISCORD_CHANNELS = 2


class KokoroBackend(TTSBackend):
    def __init__(self, config: KokoroConfig | None = None) -> None:
        self._cfg = config or KokoroConfig()
        self._pipeline = KPipeline(
            lang_code=self._cfg.lang_code,
            repo_id=self._cfg.repo_id,
            device=self._cfg.device,
        )

    # ------------------------------------------------------------------
    # TTSBackend interface
    # ------------------------------------------------------------------

    def list_voices(self) -> list[str]:
        return list(self._cfg.voice_map.keys())

    def synthesize(self, text: str, voice: str) -> bytes:
        """Synthesize text → 48 kHz stereo int16 LE bytes (ready for Discord)."""
        return mono_float32_to_discord_pcm(self.synthesize_raw(text, voice), _KOKORO_RATE)

    def synthesize_raw(self, text: str, voice: str) -> np.ndarray:
        """Synthesize text → float32 mono @ _KOKORO_RATE.  No resampling.

        Use this when an RVC post-processing stage will handle the
        format conversion so we avoid double-resampling.
        Returns empty array on failure.
        """
        voice_id = self._cfg.voice_map.get(voice)
        if voice_id is None:
            available = ", ".join(self._cfg.voice_map)
            raise ValueError(f"Unknown voice '{voice}'. Available: {available}")

        chunks: list[np.ndarray] = []
        for result in self._pipeline(text, voice=voice_id):
            if result.audio is not None:
                chunks.append(result.audio.cpu().numpy())

        return np.concatenate(chunks) if chunks else np.array([], dtype=np.float32)


# ------------------------------------------------------------------
# Audio format conversion helpers
# ------------------------------------------------------------------

def mono_float32_to_discord_pcm(audio: np.ndarray, input_sr: int) -> bytes:
    """Resample *audio* (float32 mono) from *input_sr* → 48 kHz stereo int16 LE."""
    if audio.size == 0:
        return b""
    resampled = (
        soxr.resample(audio, input_sr, _DISCORD_RATE, quality="HQ")
        if input_sr != _DISCORD_RATE
        else audio
    )
    stereo = np.stack([resampled, resampled], axis=1)
    pcm_i16 = np.clip(stereo * 32767.0, -32768, 32767).astype(np.int16)
    return pcm_i16.tobytes()


def _to_discord_pcm(audio: np.ndarray) -> bytes:
    """Legacy helper: 24 kHz mono float32 → 48 kHz stereo int16 LE."""
    return mono_float32_to_discord_pcm(audio, _KOKORO_RATE)
