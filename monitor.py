"""
Meeting Agent — Main Monitor
==============================
Entry point and orchestration loop.

State machine:
    IDLE  →  polls Teams every POLL_INTERVAL seconds
    MEETING_STARTED  →  initializes recorder + transcript file
    RECORDING  →  periodically transcribes chunks
    MEETING_ENDED  →  finalizes transcript, resets to IDLE

Usage:
    python monitor.py            # Run in foreground
    pythonw monitor.py           # Run without console window
"""

import logging
import logging.handlers
import os
import signal
import sys
import time
from datetime import datetime
from typing import Optional

import config
from teams_detector import TeamsDetector, MeetingState
from recorder import AudioRecorder
from transcriber import Transcriber, format_segments

logger = logging.getLogger("monitor")


class MeetingMonitor:
    """Main orchestrator for meeting detection, recording, and transcription."""

    def __init__(self):
        self._detector = TeamsDetector()
        self._recorder = AudioRecorder()
        self._transcriber = Transcriber()

        self._running = False
        self._in_meeting = False
        self._meeting_start: Optional[datetime] = None
        self._transcript_path: Optional[str] = None
        self._time_offset: float = 0.0  # Cumulative time offset for timestamps
        self._last_transcribe_time: float = 0.0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self):
        """Start the monitor loop. Blocks until shutdown signal received."""
        self._setup_directories()
        self._setup_logging()
        self._setup_signals()

        logger.info("=" * 60)
        logger.info("Meeting Agent started")
        logger.info("Poll interval: %ds", config.POLL_INTERVAL)
        logger.info("Transcribe interval: %ds", config.TRANSCRIBE_INTERVAL)
        logger.info("Whisper model: %s (%s)", config.WHISPER_MODEL, config.WHISPER_DEVICE)
        logger.info("Transcripts: %s", config.TRANSCRIPT_DIR)
        logger.info("=" * 60)

        self._running = True

        try:
            while self._running:
                self._tick()
                time.sleep(config.POLL_INTERVAL)
        except KeyboardInterrupt:
            logger.info("Keyboard interrupt received")
        finally:
            self._shutdown()

    # ------------------------------------------------------------------
    # Main Loop
    # ------------------------------------------------------------------

    def _tick(self):
        """Single iteration of the monitor loop."""
        state = self._detector.check_meeting_status()

        if state == MeetingState.IN_MEETING:
            if not self._in_meeting:
                self._on_meeting_start()
            else:
                self._on_meeting_continue()
        else:
            if self._in_meeting:
                self._on_meeting_end()

    def _on_meeting_start(self):
        """Called when a meeting is first detected."""
        self._in_meeting = True
        self._meeting_start = datetime.now()
        self._time_offset = 0.0
        self._last_transcribe_time = time.time()

        logger.info(">>> Meeting detected -- starting recording")

        # Start audio recording
        try:
            file_stem = self._recorder.start_recording()
        except Exception as exc:
            logger.error("Failed to start recording: %s", exc)
            self._in_meeting = False
            return

        # Create transcript file
        self._transcript_path = os.path.join(
            config.TRANSCRIPT_DIR, f"{file_stem}.txt"
        )

        # Write transcript header
        header = (
            f"Meeting Transcript\n"
            f"{'=' * 40}\n"
            f"Date: {self._meeting_start.strftime('%Y-%m-%d')}\n"
            f"Started: {self._meeting_start.strftime('%H:%M:%S')}\n"
            f"{'=' * 40}\n\n"
        )
        self._write_to_transcript(header, mode="w")

        logger.info("Transcript file: %s", self._transcript_path)

    def _on_meeting_continue(self):
        """Called on each tick while a meeting is active."""
        now = time.time()
        elapsed = now - self._last_transcribe_time

        if elapsed >= config.TRANSCRIBE_INTERVAL:
            self._transcribe_current_chunk()
            self._last_transcribe_time = now

    def _on_meeting_end(self):
        """Called when a meeting ends."""
        logger.info("<<< Meeting ended -- finalizing transcript")

        # Transcribe remaining audio
        try:
            remaining = self._recorder.stop_recording()
            if remaining is not None and len(remaining) > 0:
                segments = self._transcriber.transcribe_chunk(remaining)
                if segments:
                    text = format_segments(segments, self._time_offset)
                    self._write_to_transcript(text + "\n")
        except Exception as exc:
            logger.error("Error during final transcription: %s", exc)

        # Write transcript footer
        meeting_end = datetime.now()
        duration = meeting_end - self._meeting_start if self._meeting_start else None
        duration_str = str(duration).split(".")[0] if duration else "unknown"

        footer = (
            f"\n{'=' * 40}\n"
            f"Ended: {meeting_end.strftime('%H:%M:%S')}\n"
            f"Duration: {duration_str}\n"
            f"{'=' * 40}\n"
        )
        self._write_to_transcript(footer)

        logger.info(
            "Meeting ended — duration: %s, transcript: %s",
            duration_str,
            self._transcript_path,
        )

        # Reset state
        self._in_meeting = False
        self._meeting_start = None
        self._transcript_path = None
        self._time_offset = 0.0

    # ------------------------------------------------------------------
    # Transcription
    # ------------------------------------------------------------------

    def _transcribe_current_chunk(self):
        """Get the current audio chunk and transcribe it."""
        try:
            chunk = self._recorder.get_chunk()
            if chunk is None:
                logger.debug("No audio chunk available")
                return

            duration = len(chunk) / config.AUDIO_SAMPLE_RATE

            segments = self._transcriber.transcribe_chunk(chunk)
            if segments:
                text = format_segments(segments, self._time_offset)
                self._write_to_transcript(text + "\n")
                logger.debug("Appended %d segments to transcript", len(segments))

            # Advance time offset
            self._time_offset += duration

        except Exception as exc:
            logger.error("Transcription error: %s", exc)

    # ------------------------------------------------------------------
    # File I/O
    # ------------------------------------------------------------------

    def _write_to_transcript(self, text: str, mode: str = "a"):
        """Append (or write) text to the transcript file."""
        if self._transcript_path is None:
            return
        try:
            with open(self._transcript_path, mode, encoding="utf-8") as f:
                f.write(text)
        except Exception as exc:
            logger.error("Failed to write transcript: %s", exc)

    # ------------------------------------------------------------------
    # Setup & Teardown
    # ------------------------------------------------------------------

    def _setup_directories(self):
        """Create output directories if they don't exist."""
        for d in [config.AUDIO_DIR, config.TRANSCRIPT_DIR, config.LOG_DIR]:
            os.makedirs(d, exist_ok=True)

    def _setup_logging(self):
        """Configure rotating file-based logging + console output."""
        root = logging.getLogger()
        root.setLevel(logging.DEBUG)

        # File handler — rotating
        file_handler = logging.handlers.RotatingFileHandler(
            config.LOG_FILE,
            maxBytes=config.LOG_MAX_BYTES,
            backupCount=config.LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(
            logging.Formatter(config.LOG_FORMAT, datefmt=config.LOG_DATE_FORMAT)
        )
        root.addHandler(file_handler)

        # Console handler — INFO and above
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(
            logging.Formatter(config.LOG_FORMAT, datefmt=config.LOG_DATE_FORMAT)
        )
        root.addHandler(console_handler)

    def _setup_signals(self):
        """Register signal handlers for graceful shutdown."""
        signal.signal(signal.SIGINT, self._handle_signal)
        signal.signal(signal.SIGTERM, self._handle_signal)

    def _handle_signal(self, signum, frame):
        """Handle shutdown signals gracefully."""
        logger.info("Received signal %d — shutting down …", signum)
        self._running = False

    def _shutdown(self):
        """Clean up on exit."""
        if self._in_meeting:
            logger.info("Shutting down while in meeting — finalizing …")
            self._on_meeting_end()

        logger.info("Meeting Agent stopped")


# ======================================================================
# Entry Point
# ======================================================================

def main():
    monitor = MeetingMonitor()
    monitor.run()


if __name__ == "__main__":
    main()
