#!/bin/bash
# Server setup for Ubuntu 22.04 / 24.04 (also works on Debian 12).
# Run as a regular user with sudo access — not as root.
set -e

echo "=== B2B Growth Expo Calling Agent — Server Setup ==="
echo "    Target: Ubuntu 22.04+ / Debian 12"
echo ""

# ── 1. System packages ────────────────────────────────────────────────────────
echo ">>> Installing system packages..."
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends \
    python3.11 python3.11-venv python3.11-dev \
    ffmpeg \
    git curl wget \
    build-essential \
    libssl-dev libffi-dev \
    ufw

# Open RTP port range in firewall (for SIP audio)
echo ">>> Opening RTP ports 10000-20000/udp in firewall..."
sudo ufw allow 10000:20000/udp comment "SIP RTP audio" 2>/dev/null || true
sudo ufw allow 5061/udp comment "SIP" 2>/dev/null || true

# ── 2. Ollama ─────────────────────────────────────────────────────────────────
if ! command -v ollama &>/dev/null; then
    echo ">>> Installing Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh
else
    echo "✓ Ollama already installed"
fi

# Start Ollama as a background service
sudo systemctl enable ollama 2>/dev/null || true
sudo systemctl start ollama  2>/dev/null || true
sleep 3

echo ">>> Pulling Llama 3.1 8B model (~4.7 GB one-time download)..."
ollama pull llama3.1:8b

# If the server has a GPU, also pull the larger model for better quality:
# ollama pull llama3.1:70b

# ── 3. Python virtual environment ─────────────────────────────────────────────
echo ">>> Creating Python virtual environment..."
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip --quiet

# ── 4. PyTorch (CPU or CUDA) ──────────────────────────────────────────────────
echo ""
echo "Does this server have an Nvidia GPU? (y/n)"
read -r HAS_GPU

if [ "$HAS_GPU" = "y" ] || [ "$HAS_GPU" = "Y" ]; then
    echo ">>> Installing PyTorch with CUDA support..."
    pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121 --quiet
else
    echo ">>> Installing PyTorch (CPU only)..."
    pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu --quiet
fi

# ── 5. Python packages ────────────────────────────────────────────────────────
echo ">>> Installing Python packages..."
pip install -r requirements.txt --quiet

# ── 6. Pre-download Whisper model ─────────────────────────────────────────────
echo ">>> Pre-downloading Whisper base model..."
python3 -c "
from faster_whisper import WhisperModel
WhisperModel('base', device='cpu', compute_type='int8')
print('Whisper ready')
" 2>/dev/null || echo "Whisper model will download on first run"

# ── 7. XTTS v2 model pre-download ─────────────────────────────────────────────
echo ">>> Pre-downloading XTTS v2 model (~1.8 GB)..."
python3 -c "
from TTS.api import TTS
TTS('tts_models/multilingual/multi-dataset/xtts_v2')
print('XTTS v2 ready')
" 2>/dev/null || echo "XTTS model will download on first run"

# ── 8. Environment file ───────────────────────────────────────────────────────
if [ ! -f ".env" ]; then
    cp .env.example .env
    echo ""
    echo "╔══════════════════════════════════════════════════════════════════╗"
    echo "║  .env created — edit it now:                                     ║"
    echo "║  1. SIP_SERVER   → your Wildix PBX hostname                     ║"
    echo "║  2. SIP_USERNAME → your extension number (e.g. 101)             ║"
    echo "║  3. SIP_PASSWORD → SIP extension password (from Wildix admin)   ║"
    echo "║  4. SIP_LOCAL_IP → this server's public/LAN IP                  ║"
    echo "║  5. GOOGLE_SHEET_ID → from your Google Sheet URL                ║"
    echo "║  6. CALLER_NAME  → your name                                    ║"
    echo "║  7. UPCOMING_SHOWS → show dates and cities                      ║"
    echo "╚══════════════════════════════════════════════════════════════════╝"
    echo ""
    echo "Edit: nano .env"
fi

# ── 9. Systemd service (optional auto-start) ──────────────────────────────────
echo ""
echo "Create a systemd service to auto-start on server boot? (y/n)"
read -r MAKE_SERVICE

if [ "$MAKE_SERVICE" = "y" ] || [ "$MAKE_SERVICE" = "Y" ]; then
    INSTALL_DIR=$(pwd)
    VENV_PYTHON="$INSTALL_DIR/.venv/bin/python"
    SERVICE_USER=$(whoami)

    sudo tee /etc/systemd/system/callingagent.service > /dev/null <<EOF
[Unit]
Description=B2B Growth Expo AI Calling Agent
After=network.target ollama.service

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$INSTALL_DIR
ExecStart=$VENV_PYTHON main.py
Restart=on-failure
RestartSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

    sudo systemctl daemon-reload
    sudo systemctl enable callingagent
    echo "✓ Service installed. Start with: sudo systemctl start callingagent"
    echo "  View logs with: journalctl -u callingagent -f"
fi

# ── Done ──────────────────────────────────────────────────────────────────────
echo ""
echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. Place your voice recording: cp /path/to/recording.wav voice_sample.wav"
echo "     (Record 3-5 minutes of yourself speaking naturally)"
echo ""
echo "  2. Place Google credentials: cp /path/to/creds.json google_credentials.json"
echo ""
echo "  3. Edit .env with your SIP + Sheets details"
echo ""
echo "  4. Test everything (no real calls):"
echo "     source .venv/bin/activate && python main.py --dry-run"
echo ""
echo "  5. Check SIP connectivity:"
echo "     source .venv/bin/activate && python main.py --test-sip"
echo ""
echo "  6. Go live:"
echo "     source .venv/bin/activate && python main.py"
