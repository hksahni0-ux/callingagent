import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent

# ── SIP / Wildix (xbees) ─────────────────────────────────────────────────────
# Get these from your xbees/Wildix admin (or Settings → SIP in xbees app)
SIP_SERVER   = os.getenv("SIP_SERVER", "")       # e.g. yourcompany.wildixin.com
SIP_PORT     = int(os.getenv("SIP_PORT", "5060"))
SIP_USERNAME = os.getenv("SIP_USERNAME", "")     # your extension number e.g. 101
SIP_PASSWORD = os.getenv("SIP_PASSWORD", "")     # SIP extension password
SIP_LOCAL_IP = os.getenv("SIP_LOCAL_IP", "")     # server's LAN IP (auto-detected if blank)
SIP_RTP_PORT_LOW  = int(os.getenv("SIP_RTP_PORT_LOW",  "10000"))
SIP_RTP_PORT_HIGH = int(os.getenv("SIP_RTP_PORT_HIGH", "20000"))

# ── Google Sheets ────────────────────────────────────────────────────────────
GOOGLE_CREDENTIALS_FILE = os.getenv(
    "GOOGLE_CREDENTIALS_FILE",
    str(BASE_DIR / "google_credentials.json")
)
GOOGLE_SHEET_ID      = os.getenv("GOOGLE_SHEET_ID", "")
CONTACTS_WORKSHEET   = os.getenv("CONTACTS_WORKSHEET", "Contacts")
LOG_WORKSHEET        = os.getenv("LOG_WORKSHEET", "Call Log")

# ── Engine selection (switch here to move between test and production) ────────
# LLM_PROVIDER : "groq"   → Groq API (free, fast, no local model needed)
#                "ollama" → local Ollama (production, no internet dependency)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "groq")

# TTS_ENGINE   : "piper"  → Piper TTS (instant CPU, no voice clone — for testing)
#                "f5tts"  → F5-TTS    (voice clone from 10s sample — for production)
TTS_ENGINE = os.getenv("TTS_ENGINE", "piper")

# ── Groq API (testing) ────────────────────────────────────────────────────────
GROQ_API_KEY   = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL     = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")  # free tier

# ── Ollama (production) ───────────────────────────────────────────────────────
OLLAMA_HOST  = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")

# ── Piper TTS (testing) ───────────────────────────────────────────────────────
PIPER_VOICE  = os.getenv("PIPER_VOICE", "en_GB-alan-medium")  # British English

# ── F5-TTS (production) ───────────────────────────────────────────────────────
VOICE_SAMPLE_PATH = str(BASE_DIR / "voice_sample.wav")  # 10-15s clean recording

# ── STT (same on both) ────────────────────────────────────────────────────────
STT_MODEL    = "base"
STT_LANGUAGE = "en"

# ── Audio pipeline ────────────────────────────────────────────────────────────
SIP_SAMPLE_RATE    = 8000    # SIP/RTP standard (G.711)
WHISPER_SAMPLE_RATE = 16000  # faster-whisper expects 16kHz
XTTS_SAMPLE_RATE   = 24000   # F5-TTS / Piper resampled output rate
VAD_SILENCE_THRESHOLD = 1.8  # seconds of silence → AI turn
AUDIO_CHUNK_MS     = 20      # RTP packet size in ms (standard = 20ms)

# ── Calling schedule ──────────────────────────────────────────────────────────
CALLING_HOURS_START    = int(os.getenv("CALLING_HOURS_START", "9"))
CALLING_HOURS_END      = int(os.getenv("CALLING_HOURS_END", "17"))
CALLING_DAYS           = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
SECONDS_BETWEEN_CALLS  = int(os.getenv("SECONDS_BETWEEN_CALLS", "30"))
MAX_RING_SECONDS       = int(os.getenv("MAX_RING_SECONDS", "25"))
MAX_CALL_DURATION_SECONDS = int(os.getenv("MAX_CALL_DURATION_SECONDS", "300"))

# ── Company context ───────────────────────────────────────────────────────────
COMPANY_NAME   = "B2B Growth Expo"
COMPANY_URL    = "b2bgrowthexpo.com"
CALLER_NAME    = os.getenv("CALLER_NAME", "")
UPCOMING_SHOWS = os.getenv("UPCOMING_SHOWS", "")

# ── Google Sheets column map (0-indexed, matches speakers-2 sheet) ────────────
COL = {
    "assigned_to":   0,   # A
    "lead_date":     1,   # B
    "lead_source":   2,   # C
    "first_name":    3,   # D
    "last_name":     4,   # E
    "company":       5,   # F
    "phone":         6,   # G  Mobile
    "email":         7,   # H
    "show":          8,   # I  Show name
    "reply_status":  9,   # J
    "next_followup": 10,  # K
    "status":        11,  # L
    "notes":         12,  # M  Comments
    "call_attempt":  13,  # N
    "interest":      19,  # T  Interested In?
}

# Filter: only call contacts assigned to this show
TARGET_SHOW = "Birmingham Business Growth Expo"

CALL_STATUSES = {
    "PENDING":          "Pending",
    "CALLED":           "Called",
    "INTERESTED":       "Interested",
    "NOT_INTERESTED":   "Not Interested",
    "CALLBACK":         "Callback",
    "HUMAN_CALLBACK":   "Human Callback",   # team member to call back
    "HUMAN_EMAIL":      "Human Email",      # team member to email
    "DNC":              "Do Not Call",
    "NO_ANSWER":        "No Answer",
    "VOICEMAIL":        "Voicemail",
}
