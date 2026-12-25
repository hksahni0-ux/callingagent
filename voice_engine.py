"""
Voice engine — supports two TTS backends, switched via TTS_ENGINE in .env:

  piper  → Piper TTS  (testing — instant CPU, no voice clone)
  f5tts  → F5-TTS     (production — voice clone from 10s sample, natural output)

STT is always faster-whisper (same on both).
"""

import logging
import os
import subprocess
import tempfile
import threading
from pathlib import Path

import numpy as np

import config

logger = logging.getLogger(__name__)

_f5tts_model = None
_piper_model = None
_whisper_model = None
_tts_lock = threading.Lock()

PIPER_SAMPLE_RATE = 22050   # Piper native output rate


# ── TTS loader ────────────────────────────────────────────────────────────────

def load_tts() -> bool:
    if config.TTS_ENGINE == "piper":
        return _load_piper()
    return _load_f5tts()


def _load_piper() -> bool:
    global _piper_model
    if _piper_model is not None:
        return True
    try:
        from piper.voice import PiperVoice  # type: ignore
        import urllib.request, json

        voices_url = "https://huggingface.co/rhasspy/piper-voices/resolve/main/voices.json"
        model_dir = Path(config.BASE_DIR) / "piper_models"
        model_dir.mkdir(exist_ok=True)

        voice_name = config.PIPER_VOICE
        onnx_path  = model_dir / f"{voice_name}.onnx"
        json_path  = model_dir / f"{voice_name}.onnx.json"

        if not onnx_path.exists():
            logger.info("Downloading Piper voice: %s (~60 MB)...", voice_name)
            base = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
            # voice_name = en_GB-alan-medium → parts: lang=en_GB, name=alan, quality=medium
            parts = voice_name.split("-")            # ['en_GB', 'alan', 'medium']
            lang_code = parts[0]                     # en_GB
            lang_family = lang_code.split("_")[0]   # en
            voice_name_part = parts[1]               # alan
            quality = parts[2] if len(parts) > 2 else "medium"
            path = f"{lang_family}/{lang_code}/{voice_name_part}/{quality}"
            urllib.request.urlretrieve(f"{base}/{path}/{voice_name}.onnx",      onnx_path)
            urllib.request.urlretrieve(f"{base}/{path}/{voice_name}.onnx.json", json_path)

        _piper_model = PiperVoice.load(str(onnx_path), config_path=str(json_path))
        logger.info("Piper TTS ready (%s)", voice_name)
        return True
    except Exception as e:
        logger.error("Piper load failed: %s", e)
        return False


def _load_f5tts() -> bool:
    global _f5tts_model
    if _f5tts_model is not None:
        return True
    if not Path(config.VOICE_SAMPLE_PATH).exists():
        logger.error("voice_sample.wav not found — required for F5-TTS voice cloning")
        return False
    try:
        from f5_tts.api import F5TTS  # type: ignore
        logger.info("Loading F5-TTS model (first run ~1.5 GB download)...")
        _f5tts_model = F5TTS()
        logger.info("F5-TTS ready")
        return True
    except Exception as e:
        logger.error("F5-TTS load failed: %s", e)
        return False


# ── TTS synthesis ─────────────────────────────────────────────────────────────

_ORDINALS = {
    "1st":"first","2nd":"second","3rd":"third","4th":"fourth","5th":"fifth",
    "6th":"sixth","7th":"seventh","8th":"eighth","9th":"ninth","10th":"tenth",
    "11th":"eleventh","12th":"twelfth","13th":"thirteenth","14th":"fourteenth",
    "15th":"fifteenth","16th":"sixteenth","17th":"seventeenth","18th":"eighteenth",
    "19th":"nineteenth","20th":"twentieth","21st":"twenty-first","22nd":"twenty-second",
    "23rd":"twenty-third","24th":"twenty-fourth","25th":"twenty-fifth",
    "26th":"twenty-sixth","27th":"twenty-seventh","28th":"twenty-eighth",
    "29th":"twenty-ninth","30th":"thirtieth","31st":"thirty-first",
}

def _normalize(text: str) -> str:
    import re
    # Ordinals: 26th → twenty-sixth
    for num, word in _ORDINALS.items():
        text = re.sub(rf'\b{num}\b', word, text, flags=re.IGNORECASE)
    # AI → Artificial Intelligence (belt-and-suspenders in case it appears outside the script)
    text = re.sub(r'\bA\.?I\.?\b', 'Artificial Intelligence', text)
    return text


def synthesize(text: str) -> np.ndarray:
    """
    Convert text to speech.
    Returns float32 numpy array at config.XTTS_SAMPLE_RATE (24kHz) — sip_client
    expects this rate and resamples to 8kHz internally.
    """
    text = _normalize(text)
    with _tts_lock:
        if config.TTS_ENGINE == "piper":
            return _synthesize_piper(text)
        return _synthesize_f5tts(text)


def _synthesize_piper(text: str) -> np.ndarray:
    if _piper_model is None:
        raise RuntimeError("Piper not loaded — call load_tts() first")

    import io, wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(PIPER_SAMPLE_RATE)
        _piper_model.synthesize(text, wf)

    buf.seek(0)
    raw = np.frombuffer(buf.read(), dtype=np.int16).astype(np.float32) / 32768.0

    # Resample from Piper's 22050 Hz to XTTS_SAMPLE_RATE (24000 Hz)
    # so sip_client.py gets a consistent rate regardless of TTS engine
    if PIPER_SAMPLE_RATE != config.XTTS_SAMPLE_RATE:
        from scipy.signal import resample_poly  # type: ignore
        import math
        g = math.gcd(config.XTTS_SAMPLE_RATE, PIPER_SAMPLE_RATE)
        raw = resample_poly(raw, up=config.XTTS_SAMPLE_RATE // g,
                            down=PIPER_SAMPLE_RATE // g).astype(np.float32)
    return raw


def _synthesize_f5tts(text: str) -> np.ndarray:
    if _f5tts_model is None:
        raise RuntimeError("F5-TTS not loaded — call load_tts() first")

    wav, sr, _ = _f5tts_model.infer(
        ref_file=config.VOICE_SAMPLE_PATH,
        ref_text="",   # F5-TTS auto-transcribes the reference clip
        gen_text=text,
        speed=0.92,    # slightly slower — more natural on calls
    )
    data = np.array(wav, dtype=np.float32)
    if data.ndim > 1:
        data = data[:, 0]
    if sr != config.XTTS_SAMPLE_RATE:
        from scipy.signal import resample_poly  # type: ignore
        import math
        g = math.gcd(config.XTTS_SAMPLE_RATE, sr)
        data = resample_poly(data, up=config.XTTS_SAMPLE_RATE // g,
                             down=sr // g).astype(np.float32)
    return data


# ── STT ───────────────────────────────────────────────────────────────────────

def load_stt():
    global _whisper_model
    if _whisper_model is not None:
        return
    from faster_whisper import WhisperModel  # type: ignore
    logger.info("Loading Whisper %s...", config.STT_MODEL)
    _whisper_model = WhisperModel(config.STT_MODEL, device="cpu", compute_type="int8")
    logger.info("Whisper ready")


def transcribe(audio_16k: np.ndarray) -> str:
    if _whisper_model is None:
        load_stt()
    import scipy.io.wavfile as wav  # type: ignore
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        tmp = f.name
    try:
        pcm = (np.clip(audio_16k, -1.0, 1.0) * 32767).astype(np.int16)
        wav.write(tmp, config.WHISPER_SAMPLE_RATE, pcm)
        segments, _ = _whisper_model.transcribe(tmp, language=config.STT_LANGUAGE, beam_size=1)
        return " ".join(s.text for s in segments).strip()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ── Local playback (--test-voice only) ───────────────────────────────────────

def speak_local(text: str):
    try:
        import sounddevice as sd  # type: ignore
        import scipy.io.wavfile as wav  # type: ignore
        audio = synthesize(text)
        sd.play(audio, samplerate=config.XTTS_SAMPLE_RATE)
        sd.wait()
    except Exception:
        subprocess.run(["say", text], check=False)
