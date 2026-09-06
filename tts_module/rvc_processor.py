"""RVC (Retrieval-based Voice Conversion) post-processing stage.

Inserts between Kokoro synthesis and Discord PCM output.

Audio flow with RVC enabled:
    Kokoro → float32 @ 24 kHz → resample to 16 kHz → RVC pipeline
    → float32 @ 48 kHz → [EQ] → stereo int16 → Discord

Audio flow with RVC disabled (or on failure):
    Kokoro → float32 @ 24 kHz → resample to 48 kHz → stereo int16 → Discord

Environment variables:
    RVC_ENABLED           "true"/"false"  (default: true)
    RVC_MODEL_DIR         path to models dir mounted at /app/models/rvc
    RVC_MODEL_SUBDIR      subdir under RVC_MODEL_DIR for the voice model (default: miku)
    RVC_PITCH_SEMITONES   integer semitones to transpose (default: 6)
    RVC_INDEX_RATE        0.0–1.0 FAISS blend (default: 1.0)
    RVC_PROTECT           0.0–0.5 consonant protection (default: 0.33)
    RVC_F0_METHOD         "rmvpe" or "fcpe" (default: rmvpe)

Model files (under RVC_MODEL_DIR / RVC_MODEL_SUBDIR):
    model.pth             — generator weights
    model.index           — FAISS index for timbre matching
    (shared)
    rmvpe/rmvpe.pt        — RMVPE pitch extractor
    contentvec/           — ContentVec HuBERT dir (config.json + pytorch_model.bin)
"""

import logging
import math
import os
import sys

import numpy as np
import soxr
import torch
from scipy.signal import sosfilt, zpk2sos

logger = logging.getLogger(__name__)

_RVC_PIPELINE_SR = 16_000   # RVC pipeline input rate
_RVC_OUTPUT_SR   = 48_000   # Miku model outputs 48 kHz

# Insert /app on sys.path so "rvc.*" imports resolve when this module is
# imported from inside tts_module (which lives at /app/tts_module/).
_app_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _app_dir not in sys.path:
    sys.path.insert(0, _app_dir)


def _peaking_eq_sos(fc: float, gain_db: float, q: float, sr: int) -> np.ndarray:
    """Biquad peaking EQ filter in second-order-sections form.

    Uses the Audio EQ Cookbook formulas (Robert Bristow-Johnson).
    Returns shape (1, 6) array for scipy.signal.sosfilt.
    """
    A  = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * fc / sr
    alpha = math.sin(w0) / (2 * q)
    b0 =  1 + alpha * A
    b1 = -2 * math.cos(w0)
    b2 =  1 - alpha * A
    a0 =  1 + alpha / A
    a1 = -2 * math.cos(w0)
    a2 =  1 - alpha / A
    return np.array([[b0/a0, b1/a0, b2/a0, 1.0, a1/a0, a2/a0]])


def _highshelf_sos(fc: float, gain_db: float, sr: int) -> np.ndarray:
    """Biquad high-shelf filter (slope=1) in SOS form."""
    A  = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * fc / sr
    cosw = math.cos(w0)
    sinw = math.sin(w0)
    sqA  = math.sqrt(A)
    alpha = sinw / 2 * math.sqrt((A + 1/A) * (1/1.0 - 1) + 2)
    b0 =      A * ((A+1) + (A-1)*cosw + 2*sqA*alpha)
    b1 = -2 * A * ((A-1) + (A+1)*cosw)
    b2 =      A * ((A+1) + (A-1)*cosw - 2*sqA*alpha)
    a0 =           (A+1) - (A-1)*cosw + 2*sqA*alpha
    a1 =  2 *     ((A-1) - (A+1)*cosw)
    a2 =           (A+1) - (A-1)*cosw - 2*sqA*alpha
    return np.array([[b0/a0, b1/a0, b2/a0, 1.0, a1/a0, a2/a0]])


def _build_miku_eq(sr: int) -> list[np.ndarray]:
    """Return list of SOS sections for the Miku presence/clarity boost.

    Spectral analysis of reference Miku audio vs our RVC output shows the
    2–6 kHz presence band is ~2–3× too weak.  These three bands correct it:
      +5 dB peak @ 2.5 kHz, Q=0.8  — core presence / vowel clarity
      +4 dB peak @ 4.0 kHz, Q=1.0  — consonant crispness / Miku's 'zing'
      +2 dB shelf @ 6.0 kHz        — air / high-frequency sparkle
    """
    return [
        _peaking_eq_sos(2500, +5.0, 0.8, sr),
        _peaking_eq_sos(4000, +4.0, 1.0, sr),
        _highshelf_sos(6000,  +2.0,      sr),
    ]


def _apply_eq(audio: np.ndarray, sos_list: list[np.ndarray]) -> np.ndarray:
    """Apply a list of SOS biquad sections in series."""
    out = audio.astype(np.float64)
    for sos in sos_list:
        out = sosfilt(sos, out)
    return out.astype(np.float32)


def _patch_rmvpe_path(rmvpe_pt: str) -> None:
    """Monkey-patch rvc.lib.predictors.f0.RMVPE to load from our volume path.

    The vendored f0.py constructs the path as:
        os.path.join("rvc", "models", "predictors", "rmvpe.pt")
    which assumes CWD=/app and a local rvc/models/ tree.  We store RMVPE in
    the volume-mounted /app/models/rvc/rmvpe/, so we patch the class.
    """
    import rvc.lib.predictors.f0 as _f0

    from rvc.lib.predictors.RMVPE import RMVPE0Predictor as _Pred

    class _PatchedRMVPE:
        def __init__(self, device, model_name="rmvpe.pt",
                     sample_rate=16000, hop_size=160):
            self.model = _Pred(rmvpe_pt, device=device)

        def get_f0(self, x, filter_radius=0.03):
            return self.model.infer_from_audio(x, thred=filter_radius)

    _f0.RMVPE = _PatchedRMVPE  # type: ignore[attr-defined]

    # pipeline.py binds RMVPE at import time via `from rvc.lib.predictors.f0 import RMVPE`
    import importlib
    _pipeline = importlib.import_module("rvc.infer.pipeline")
    _pipeline.RMVPE = _PatchedRMVPE  # type: ignore[attr-defined]

    logger.debug("Patched rvc.lib.predictors.f0.RMVPE + rvc.infer.pipeline.RMVPE → %s", rmvpe_pt)


def _patch_fcpe() -> None:
    """Patch rvc.lib.predictors.f0.FCPE to use torchfcpe's bundled model.

    The vendored FCPE class calls spawn_infer_model_from_pt() with a path
    that doesn't exist in our layout.  torchfcpe ships fcpe_c_v001.pt inside
    its own package and exposes spawn_bundled_infer_model() to load it.
    We swap out the class so no external fcpe.pt file is needed.
    """
    import rvc.lib.predictors.f0 as _f0
    from torchfcpe import spawn_bundled_infer_model

    class _PatchedFCPE:
        def __init__(self, device, sample_rate=16000, hop_size=160):
            self.device  = device
            self.hop_size = hop_size
            self.model   = spawn_bundled_infer_model(device=device)

        def get_f0(self, x, p_len=None, filter_radius=0.006):
            import torch
            if p_len is None:
                p_len = x.shape[0] // self.hop_size
            if not torch.is_tensor(x):
                x = torch.from_numpy(x)
            f0 = (
                self.model.infer(
                    x.float().to(self.device).unsqueeze(0),
                    sr=16000,
                    decoder_mode="local_argmax",
                    threshold=filter_radius,
                )
                .squeeze()
                .cpu()
                .numpy()
            )
            return f0

    _f0.FCPE = _PatchedFCPE  # type: ignore[attr-defined]

    # pipeline.py does `from rvc.lib.predictors.f0 import FCPE` at module level,
    # so we must also patch that already-bound name in the pipeline's namespace.
    import importlib
    _pipeline = importlib.import_module("rvc.infer.pipeline")
    _pipeline.FCPE = _PatchedFCPE  # type: ignore[attr-defined]

    logger.debug("Patched rvc.lib.predictors.f0.FCPE + rvc.infer.pipeline.FCPE → torchfcpe bundled model")


class RVCProcessor:
    """Wraps RVC v2 inference using vendored Applio algorithm code.

    Call convert(audio, src_sr) to convert Kokoro output to Miku timbre.
    The result is float32 mono at _RVC_OUTPUT_SR (48 kHz).
    """

    def __init__(
        self,
        model_dir: str,
        model_subdir: str = "miku",
        pitch_semitones: int = 6,
        index_rate: float = 1.0,
        protect: float = 0.33,
        f0_method: str = "rmvpe",
        device: str | None = None,
    ) -> None:
        self.device        = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.pitch_semitones = pitch_semitones
        self.index_rate    = index_rate
        self.protect       = protect
        self.f0_method     = f0_method

        self._pth_path = os.path.join(model_dir, model_subdir, "model.pth")
        self._idx_path = os.path.join(model_dir, model_subdir, "model.index")
        self._rmvpe_pt = os.path.join(model_dir, "rmvpe", "rmvpe.pt")
        self._cv_dir   = os.path.join(model_dir, "contentvec")

        logger.info(
            "RVCProcessor: model=%s device=%s pitch=%+d index_rate=%.2f f0=%s",
            model_subdir, self.device, pitch_semitones, index_rate, f0_method,
        )

        _patch_rmvpe_path(self._rmvpe_pt)
        if f0_method == "fcpe":
            _patch_fcpe()
        self._load_models()

    def _load_models(self) -> None:
        from rvc.lib.utils import HubertModelWithFinalProj
        from rvc.lib.algorithm.synthesizers import Synthesizer
        from rvc.configs.config import Config
        from rvc.infer.pipeline import Pipeline

        # ── Generator (RVC v2 voice model) ──────────────────────────────
        logger.info("Loading RVC generator: %s", self._pth_path)
        cpt = torch.load(self._pth_path, map_location="cpu", weights_only=True)
        self._tgt_sr  = cpt["config"][-1]
        self._version = cpt.get("version", "v1")
        self._use_f0  = bool(cpt.get("f0", 1))
        vocoder       = cpt.get("vocoder", "HiFi-GAN")
        cpt["config"][-3] = cpt["weight"]["emb_g.weight"].shape[0]
        text_enc_dim  = 768 if self._version == "v2" else 256

        net_g = Synthesizer(
            *cpt["config"],
            use_f0=self._use_f0,
            text_enc_hidden_dim=text_enc_dim,
            vocoder=vocoder,
        )
        del net_g.enc_q
        net_g.load_state_dict(cpt["weight"], strict=False)
        self._net_g = net_g.to(self.device).float().eval()
        logger.info(
            "Generator ready: sr=%d version=%s f0=%s device=%s",
            self._tgt_sr, self._version, self._use_f0, self.device,
        )

        # ── ContentVec embedder (HuBERT variant) ────────────────────────
        logger.info("Loading ContentVec: %s", self._cv_dir)
        self._hubert = HubertModelWithFinalProj.from_pretrained(self._cv_dir)
        self._hubert = self._hubert.to(self.device).float().eval()
        logger.info("ContentVec ready.")

        # ── Pipeline instance ────────────────────────────────────────────
        # Config reads rvc/configs/*.json relative to cwd=/app; those files
        # are baked into the image via COPY . .
        config = Config()
        self._vc = Pipeline(self._tgt_sr, config)
        logger.info("RVC pipeline ready (tgt_sr=%d).", self._tgt_sr)

    # ──────────────────────────────────────────────────────────────────────────

    def convert(self, audio: np.ndarray, src_sr: int) -> np.ndarray:
        """Convert *audio* to Miku timbre.

        audio   — float32 mono, any sample rate
        src_sr  — sample rate of *audio*
        Returns float32 mono at self._tgt_sr (48 000 Hz).
        """
        audio = np.asarray(audio, dtype=np.float32)
        if audio.size == 0:
            return audio

        # 1. Resample to 16 kHz (RVC pipeline input)
        if src_sr != _RVC_PIPELINE_SR:
            audio_16k = soxr.resample(audio, src_sr, _RVC_PIPELINE_SR, quality="HQ")
        else:
            audio_16k = audio.copy()

        # 2. Normalise to ≤0.95
        peak = np.abs(audio_16k).max()
        if peak > 0.95:
            audio_16k *= 0.95 / peak

        # 3. RVC inference
        audio_out = self._vc.pipeline(
            model=self._hubert,
            net_g=self._net_g,
            sid=0,
            audio=audio_16k,
            pitch=self.pitch_semitones,
            f0_method=self.f0_method,
            file_index=self._idx_path if os.path.exists(self._idx_path) else "",
            index_rate=self.index_rate,
            pitch_guidance=self._use_f0,
            volume_envelope=1.0,
            version=self._version,
            protect=self.protect,
            f0_autotune=False,
            f0_autotune_strength=1.0,
            proposed_pitch=False,
            proposed_pitch_threshold=155.0,
        )

        # 4. Post-process EQ — boost presence/clarity to match Miku reference spectrum
        audio_out = _apply_eq(audio_out.astype(np.float32), _build_miku_eq(self._tgt_sr))

        # 5. Re-normalise after EQ (boosts can push above 1.0)
        peak = np.abs(audio_out).max()
        if peak > 0.95:
            audio_out = audio_out * (0.95 / peak)

        return audio_out


def load_rvc_processor() -> RVCProcessor | None:
    """Instantiate RVCProcessor from environment variables.

    Returns None when RVC_ENABLED=false or required files are missing.
    Never raises — failures are logged.
    """
    enabled = os.getenv("RVC_ENABLED", "true").lower() not in ("false", "0", "no")
    if not enabled:
        logger.info("RVC_ENABLED=false — skipping RVC load.")
        return None

    model_dir    = os.getenv("RVC_MODEL_DIR", "/app/models/rvc")
    model_subdir = os.getenv("RVC_MODEL_SUBDIR", "miku")
    required = [
        os.path.join(model_dir, model_subdir, "model.pth"),
        os.path.join(model_dir, "rmvpe", "rmvpe.pt"),
        os.path.join(model_dir, "contentvec", "pytorch_model.bin"),
        os.path.join(model_dir, "contentvec", "config.json"),
    ]
    missing = [p for p in required if not os.path.exists(p)]
    if missing:
        logger.warning("RVC model files missing — RVC disabled:\n  %s",
                       "\n  ".join(missing))
        return None

    pitch      = int(os.getenv("RVC_PITCH_SEMITONES", "6"))
    i_rate     = float(os.getenv("RVC_INDEX_RATE", "1.0"))
    protect    = float(os.getenv("RVC_PROTECT", "0.33"))
    f0_method  = os.getenv("RVC_F0_METHOD", "rmvpe").lower()
    device     = os.getenv("PROFESSOR_TTS_DEVICE", None)   # reuse TTS device setting

    if f0_method not in ("rmvpe", "fcpe", "crepe", "crepe-tiny"):
        logger.warning("Unknown RVC_F0_METHOD=%r — falling back to rmvpe", f0_method)
        f0_method = "rmvpe"

    try:
        return RVCProcessor(
            model_dir=model_dir,
            model_subdir=model_subdir,
            pitch_semitones=pitch,
            index_rate=i_rate,
            protect=protect,
            f0_method=f0_method,
            device=device,
        )
    except Exception:
        logger.exception("RVC load failed — falling back to plain TTS.")
        return None
