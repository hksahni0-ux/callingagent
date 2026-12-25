#!/bin/bash
# Run this when moving the project off your Mac.
# Removes everything installed locally — the server will reinstall what it needs.

echo "=== Cleaning up local Mac installation ==="

# Project-specific pip packages installed for testing
pip3 uninstall -y \
  numpy scipy pyVoIP faster-whisper groq piper-tts \
  f5-tts torch torchaudio \
  ctranslate2 huggingface-hub tokenizers \
  onnxruntime av sympy mpmath \
  typer rich click shellingham \
  hf-xet fsspec filelock pyyaml packaging \
  tqdm coloredlogs humanfriendly \
  pathvalidate annotated-doc flatbuffers \
  markdown-it-py mdurl pygments \
  2>/dev/null && echo "✓ Uninstalled pip packages"

# Virtual environment (if one was created)
rm -rf venv .venv && echo "✓ Removed venv"

# Piper voice models (~60 MB, inside project folder)
rm -rf piper_models && echo "✓ Removed piper_models"

# Whisper model cache (~150-500 MB, stored in home directory)
rm -rf ~/.cache/huggingface/hub/models--Systran* && echo "✓ Removed Whisper cache"

echo ""
echo "Done. Project folder is clean — safe to delete or archive."
echo "The Manchester server will download what it needs during setup_server.sh"
