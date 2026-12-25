"""
SIP client — registers with the Wildix PBX as your extension and handles
outbound calls with full audio streaming in Python.

Replaces both xbees_automation.py (call control) and audio_router.py
(audio capture/playback). No browser, no BlackHole, no virtual audio device.

Audio path:
  Prospect speaks → RTP μ-law → decode → upsample 8→16 kHz → Whisper STT
  AI responds     → XTTS float32 24kHz → downsample 24→8 kHz → μ-law → RTP

SIP library: pyVoIP (pure Python, no compiled deps)
  pip install pyVoIP

If Wildix requires TLS/SRTP, set SIP_USE_TLS=true in .env and ensure
port 5061 is used. pyVoIP TLS support requires the 'cryptography' package.
"""

import audioop
import logging
import os
import socket
import time
import threading
from typing import Callable, Optional

import numpy as np
from scipy.signal import resample_poly  # type: ignore

import config

logger = logging.getLogger(__name__)

# RTP frame size: 20ms at 8kHz = 160 samples = 160 bytes (μ-law)
FRAME_SAMPLES = int(config.SIP_SAMPLE_RATE * config.AUDIO_CHUNK_MS / 1000)


def _local_ip() -> str:
    if config.SIP_LOCAL_IP:
        return config.SIP_LOCAL_IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


class SIPPhone:
    """Manages SIP registration and outbound call creation."""

    def __init__(self):
        from pyVoIP.VoIP import VoIPPhone, InvalidStateError  # type: ignore
        self._phone = VoIPPhone(
            server=config.SIP_SERVER,
            port=config.SIP_PORT,
            username=config.SIP_USERNAME,
            password=config.SIP_PASSWORD,
            myIP=_local_ip(),
            sipPort=config.SIP_PORT + 1000,      # local SIP port (separate from server)
            rtpPortLow=config.SIP_RTP_PORT_LOW,
            rtpPortHigh=config.SIP_RTP_PORT_HIGH,
        )
        self._registered = False

    def start(self):
        self._phone.start()
        time.sleep(1)   # give registration a moment
        self._registered = True
        logger.info("SIP registered as extension %s on %s",
                    config.SIP_USERNAME, config.SIP_SERVER)

    def stop(self):
        if self._registered:
            t = threading.Thread(target=self._phone.stop, daemon=True)
            t.start()
            t.join(5)
            if t.is_alive():
                logger.warning("SIP stop() did not complete in 5s — forcing exit")
            self._registered = False

    def call(self, number: str, timeout: int = 30) -> "SIPCall":
        """Dial number and return a SIPCall handle. Raises RuntimeError if PBX doesn't respond within timeout."""
        if not self._registered:
            raise RuntimeError("SIP not registered — call start() first")
        logger.info("Sending INVITE to PBX for %s...", number)
        result = [None]
        error  = [None]

        def _dial():
            try:
                result[0] = self._phone.call(number)
            except Exception as e:
                error[0] = e

        t = threading.Thread(target=_dial, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            raise RuntimeError(f"PBX did not respond to INVITE for {number} within {timeout}s — check number format or outbound routing")
        if error[0]:
            raise RuntimeError(f"Call setup failed: {error[0]}")
        logger.info("Dialling %s — waiting for answer...", number)
        return SIPCall(result[0])


class SIPCall:
    """
    Wraps a pyVoIP call with convenience methods for the AI audio pipeline.

    Audio conventions used throughout this class:
      - All numpy arrays are float32, mono
      - Input (from prospect): resampled to WHISPER_SAMPLE_RATE (16kHz)
      - Output (to prospect): accepted at XTTS_SAMPLE_RATE (24kHz), resampled to 8kHz
    """

    def __init__(self, raw_call):
        from pyVoIP.VoIP import CallState  # type: ignore
        self._call = raw_call
        self._CallState = CallState

    @property
    def state(self):
        return self._call.state

    def wait_for_answer(self, timeout: int = None) -> bool:
        """Block until answered or timeout. Returns True if answered."""
        timeout = timeout or config.MAX_RING_SECONDS
        deadline = time.time() + timeout
        while time.time() < deadline:
            s = self._call.state
            if s == self._CallState.ANSWERED:
                logger.info("Call answered")
                return True
            if s in (self._CallState.ENDED, self._CallState.DENIED):
                logger.info("Call not answered (state: %s)", s)
                return False
            time.sleep(0.1)
        logger.info("No answer after %ds", timeout)
        self.hangup()
        return False

    def is_active(self) -> bool:
        return self._call.state == self._CallState.ANSWERED

    def hangup(self):
        try:
            self._call.hangup()
        except Exception as e:
            logger.debug("Hangup error (may already be ended): %s", e)

    # ── Audio I/O ─────────────────────────────────────────────────────────────

    def read_audio_frame(self) -> Optional[np.ndarray]:
        """
        Read one 20ms RTP frame from the prospect.
        Returns float32 numpy array at WHISPER_SAMPLE_RATE (16kHz), or None.
        """
        try:
            raw = self._call.readAudio(FRAME_SAMPLES)
            if not raw:
                return None
            return _ulaw_to_float16k(raw)
        except Exception as e:
            logger.debug("readAudio error: %s", e)
            return None

    def write_audio(self, audio_24k: np.ndarray):
        """
        Send float32 audio (from XTTS at 24kHz) to the prospect.
        Internally downsamples to 8kHz and μ-law encodes for RTP.
        """
        ulaw_bytes = _float24k_to_ulaw(audio_24k)
        # Send in 20ms frames
        offset = 0
        while offset < len(ulaw_bytes):
            frame = ulaw_bytes[offset: offset + FRAME_SAMPLES]
            if len(frame) < FRAME_SAMPLES:
                frame = frame + b"\x7f" * (FRAME_SAMPLES - len(frame))  # pad silence
            try:
                self._call.writeAudio(frame)
            except Exception as e:
                logger.debug("writeAudio error: %s", e)
                break
            offset += FRAME_SAMPLES
            time.sleep(config.AUDIO_CHUNK_MS / 1000)  # pace to real-time

    def collect_until_silence(self) -> Optional[np.ndarray]:
        """
        Accumulate audio frames until VAD_SILENCE_THRESHOLD seconds of silence.
        Returns the full utterance as float32 at 16kHz, or None if call ended.
        """
        buffer: list[np.ndarray] = []
        silence_start: Optional[float] = None
        speech_started = False
        energy_threshold = 0.004   # RMS threshold

        deadline = time.time() + config.MAX_CALL_DURATION_SECONDS

        while self.is_active() and time.time() < deadline:
            frame = self.read_audio_frame()
            if frame is None:
                time.sleep(0.01)
                continue

            rms = float(np.sqrt(np.mean(frame ** 2)))
            is_speech = rms > energy_threshold

            if is_speech:
                speech_started = True
                silence_start = None
                buffer.append(frame)
            elif speech_started:
                buffer.append(frame)  # include trailing silence in segment
                if silence_start is None:
                    silence_start = time.time()
                elif time.time() - silence_start >= config.VAD_SILENCE_THRESHOLD:
                    break   # prospect has finished speaking

        if not buffer:
            return None
        return np.concatenate(buffer)


# ── Audio format conversion helpers ──────────────────────────────────────────

def _ulaw_to_float16k(ulaw_bytes: bytes) -> np.ndarray:
    """μ-law 8kHz bytes → float32 numpy array at 16kHz."""
    pcm16 = audioop.ulaw2lin(ulaw_bytes, 2)                          # μ-law → 16-bit PCM
    arr8k = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
    arr16k = resample_poly(arr8k, up=2, down=1)                      # 8k → 16k
    return arr16k.astype(np.float32)


def _float24k_to_ulaw(audio: np.ndarray) -> bytes:
    """float32 numpy at 24kHz → μ-law bytes at 8kHz."""
    arr8k = resample_poly(audio, up=1, down=3)                       # 24k → 8k
    arr8k = np.clip(arr8k, -1.0, 1.0)
    pcm16 = (arr8k * 32767).astype(np.int16).tobytes()
    return audioop.lin2ulaw(pcm16, 2)                                # 16-bit PCM → μ-law


# ── Dry-run stubs ─────────────────────────────────────────────────────────────

class DryRunPhone:
    def start(self):
        logger.info("[DRY RUN] SIP phone started (no real registration)")

    def stop(self):
        pass

    def call(self, number: str) -> "DryRunCall":
        logger.info("[DRY RUN] Would call: %s", number)
        print(f"\n{'='*55}")
        print(f"[DRY RUN] Simulated call to: {number}")
        print(f"{'='*55}\n")
        return DryRunCall()


class DryRunCall:
    def wait_for_answer(self, timeout=None) -> bool:
        return True

    def is_active(self) -> bool:
        return True

    def hangup(self):
        pass

    def write_audio(self, audio: np.ndarray):
        pass   # audio played via voice_engine in dry-run mode

    def collect_until_silence(self) -> Optional[np.ndarray]:
        return None   # DryRunCallAgent overrides this
