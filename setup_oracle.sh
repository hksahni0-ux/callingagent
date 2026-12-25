#!/bin/bash
# Lightweight setup for Oracle Cloud Always Free ARM VM (Ubuntu 22.04).
# No GPU, no Ollama, no XTTS — testing profile only.
set -e

echo "=== B2B Calling Agent — Oracle Free Tier Setup ==="

# ── System packages ───────────────────────────────────────────────────────────
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends \
    python3.11 python3.11-venv python3.11-dev \
    ffmpeg git curl wget build-essential \
    ufw espeak-ng                           # espeak-ng needed by piper-tts

# Open RTP ports for SIP audio
sudo ufw allow 10000:20000/udp comment "SIP RTP" 2>/dev/null || true
sudo ufw allow 5061/udp comment "SIP" 2>/dev/null || true

# ── Python environment ────────────────────────────────────────────────────────
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip --quiet

# ── PyTorch (CPU-only, ARM-compatible) ────────────────────────────────────────
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu --quiet

# ── Python packages ───────────────────────────────────────────────────────────
# Install testing-only subset (skip TTS/ollama — not needed for Oracle test)
pip install \
    python-dotenv pytz scipy numpy \
    gspread google-auth google-auth-oauthlib \
    pyVoIP \
    faster-whisper \
    groq \
    piper-tts \
    --quiet

# ── Pre-download models ───────────────────────────────────────────────────────
echo "Pre-downloading Whisper base model (~150 MB)..."
python3 -c "
from faster_whisper import WhisperModel
WhisperModel('base', device='cpu', compute_type='int8')
print('Whisper ready')
"

echo "Piper voice model downloads automatically on first run (~60 MB)"

# ── .env ──────────────────────────────────────────────────────────────────────
if [ ! -f ".env" ]; then
    cp .env.example .env
    echo ""
    echo "╔══════════════════════════════════════════════════════════════════╗"
    echo "║  Edit .env before running:                                       ║"
    echo "║  1. GROQ_API_KEY   — free at console.groq.com (2 min signup)    ║"
    echo "║  2. SIP_SERVER     — your Wildix PBX hostname                   ║"
    echo "║  3. SIP_USERNAME   — your extension number                      ║"
    echo "║  4. SIP_PASSWORD   — SIP extension password                     ║"
    echo "║  5. SIP_LOCAL_IP   — this Oracle VM's public IP                 ║"
    echo "║  6. GOOGLE_SHEET_ID — from your Google Sheet URL                ║"
    echo "╚══════════════════════════════════════════════════════════════════╝"
    echo ""
    echo "  nano .env"
fi

echo ""
echo "=== Oracle setup complete ==="
echo ""
echo "Test steps:"
echo "  source .venv/bin/activate"
echo "  python main.py --test-sip          # confirm SIP connects to Wildix"
echo "  python main.py --dry-run           # full conversation test"
echo "  python main.py --status            # check UK time + contacts"
echo "  python main.py --max-calls 3       # live test, 3 calls only"
