"""
Meeting Agent Configuration
============================
Central configuration for all tunable parameters.
Edit this file to customize behavior.
"""

import os

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR = os.path.join(BASE_DIR, "audio")
TRANSCRIPT_DIR = os.path.join(BASE_DIR, "transcripts")
LOG_DIR = os.path.join(BASE_DIR, "logs")

# ---------------------------------------------------------------------------
# Polling & Timing
# ---------------------------------------------------------------------------
# How often (seconds) to check Teams for an active meeting
POLL_INTERVAL = 3

# How often (seconds) to pull an audio chunk and transcribe it
TRANSCRIBE_INTERVAL = 30

# ---------------------------------------------------------------------------
# Teams Detection
# ---------------------------------------------------------------------------
# Process names to look for (New Teams vs Classic)
TEAMS_PROCESS_NAMES = ["ms-teams.exe", "Teams.exe"]

# Window title patterns (regex) — used for connecting via pywinauto
TEAMS_WINDOW_PATTERNS = [
    ".*Microsoft Teams.*",
    ".*Teams.*",
]

# Meeting control button names to search for.
# The detector considers a meeting active if ANY of the "primary" controls
# are found.  Keep this list up-to-date if Teams renames buttons.
MEETING_PRIMARY_CONTROLS = ["Leave", "Hang up"]
MEETING_SECONDARY_CONTROLS = ["Mute", "Unmute", "Camera", "Share", "More actions"]

# Status text that indicates a meeting (fallback strategy)
MEETING_STATUS_TEXTS = ["In a call", "In a meeting", "Presenting"]

# ---------------------------------------------------------------------------
# Audio Recording
# ---------------------------------------------------------------------------
# Whisper expects 16 kHz mono audio
AUDIO_SAMPLE_RATE = 16000
AUDIO_CHANNELS = 1

# Save raw WAV files alongside transcripts (useful for debugging)
SAVE_RAW_AUDIO = False

# ---------------------------------------------------------------------------
# Transcription (Faster-Whisper)
# ---------------------------------------------------------------------------
WHISPER_MODEL = "base"           # tiny | base | small | medium | large-v3
WHISPER_DEVICE = "cpu"           # cpu | cuda
WHISPER_COMPUTE_TYPE = "int8"    # int8 (CPU) | float16 (GPU) | int8_float16

# Language hint — set to None for auto-detect
WHISPER_LANGUAGE = "en"

# Minimum audio length (seconds) to bother transcribing
MIN_AUDIO_LENGTH = 1.0

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_FILE = os.path.join(LOG_DIR, "meeting_agent.log")
LOG_MAX_BYTES = 10 * 1024 * 1024   # 10 MB
LOG_BACKUP_COUNT = 5
LOG_FORMAT = "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
