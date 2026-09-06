from abc import ABC, abstractmethod


class TTSBackend(ABC):
    @abstractmethod
    def synthesize(self, text: str, voice: str) -> bytes:
        """Synthesize text to Discord-ready PCM.

        Returns 48 kHz stereo signed 16-bit little-endian PCM bytes.
        """
        ...

    @abstractmethod
    def list_voices(self) -> list[str]:
        """Return available friendly voice names."""
        ...
