from dataclasses import dataclass, field


@dataclass
class KokoroConfig:
    # Maps friendly names used by the bot -> Kokoro voice IDs.
    # Add/rename entries here without touching bot or backend code.
    voice_map: dict[str, str] = field(default_factory=lambda: {
        "narrator": "af_heart",
        "hype": "am_adam",
        "assistant": "af_sky",
        "energetic": "am_echo",
    })
    default_voice: str = "narrator"
    # Kokoro language code: 'a' = American English, 'b' = British English.
    lang_code: str = "a"
    # PyTorch device. Switch to 'cuda' to use the 4090.
    device: str = "cpu"
    # HF model repo — pinned so installs are reproducible.
    repo_id: str = "hexgrad/Kokoro-82M"
