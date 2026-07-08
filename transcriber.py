"""
Transcriber
============
Real-time speech-to-text using Faster-Whisper.
Handles both live audio chunks (numpy arrays) and saved WAV files.
"""

import logging
import io
import os
from typing import List, Optional, Tuple

import numpy as np

import config

logger = logging.getLogger("transcriber")


class Transcriber:
    """
    Wraps Faster-Whisper for real-time transcription.
    The model is loaded lazily on first use to avoid startup delay
    if no meeting occurs.
    """

    def __init__(self):
        self._model = None
        self._model_loaded = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def ensure_model_loaded(self):
        """Load the Whisper model if not already loaded."""
        if self._model_loaded:
            return

        logger.info(
            "Loading Faster-Whisper model '%s' (device=%s, compute=%s) …",
            config.WHISPER_MODEL,
            config.WHISPER_DEVICE,
            config.WHISPER_COMPUTE_TYPE,
        )

        try:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                config.WHISPER_MODEL,
                device=config.WHISPER_DEVICE,
                compute_type=config.WHISPER_COMPUTE_TYPE,
            )
            self._model_loaded = True
            logger.info("Whisper model loaded successfully")

        except Exception as exc:
            logger.error("Failed to load Whisper model: %s", exc)
            raise

    def transcribe_chunk(self, audio_data: np.ndarray) -> List[dict]:
        """
        Transcribe a numpy audio array (float32, mono, 16 kHz).

        Returns a list of segment dicts:
            [{"start": 0.0, "end": 2.5, "text": "Hello world"}, ...]
        """
        self.ensure_model_loaded()

        duration = len(audio_data) / config.AUDIO_SAMPLE_RATE
        if duration < config.MIN_AUDIO_LENGTH:
            logger.debug("Audio chunk too short (%.1fs) — skipping", duration)
            return []

        logger.debug("Transcribing %.1fs audio chunk …", duration)

        try:
            segments, info = self._model.transcribe(
                audio_data,
                language=config.WHISPER_LANGUAGE,
                vad_filter=True,
                vad_parameters=dict(
                    min_silence_duration_ms=500,
                    speech_pad_ms=200,
                ),
                beam_size=5,
                best_of=5,
                without_timestamps=False,
            )

            results = []
            for segment in segments:
                text = segment.text.strip()
                if text:
                    results.append({
                        "start": segment.start,
                        "end": segment.end,
                        "text": text,
                    })

            word_count = sum(len(s["text"].split()) for s in results)
            logger.info(
                "Transcribed %.1fs chunk: %d segments, %d words",
                duration,
                len(results),
                word_count,
            )
            return results

        except Exception as exc:
            logger.error("Transcription failed: %s", exc)
            return []

    def transcribe_file(self, filepath: str) -> List[dict]:
        """
        Transcribe a saved WAV file.

        Returns a list of segment dicts.
        """
        self.ensure_model_loaded()

        if not os.path.exists(filepath):
            logger.error("Audio file not found: %s", filepath)
            return []

        logger.info("Transcribing file: %s", filepath)

        try:
            segments, info = self._model.transcribe(
                filepath,
                language=config.WHISPER_LANGUAGE,
                vad_filter=True,
                vad_parameters=dict(
                    min_silence_duration_ms=500,
                    speech_pad_ms=200,
                ),
                beam_size=5,
                best_of=5,
                without_timestamps=False,
            )

            results = []
            for segment in segments:
                text = segment.text.strip()
                if text:
                    results.append({
                        "start": segment.start,
                        "end": segment.end,
                        "text": text,
                    })

            logger.info("File transcription complete: %d segments", len(results))
            return results

        except Exception as exc:
            logger.error("File transcription failed: %s", exc)
            return []


def format_timestamp(seconds: float) -> str:
    """Convert seconds to HH:MM:SS format."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_segments(segments: List[dict], time_offset: float = 0.0) -> str:
    """
    Format transcript segments into readable text with timestamps.

    Example output:
        [00:00] Hello everyone, welcome to the meeting.
        [00:05] Today we'll be discussing the project timeline.
    """
    lines = []
    for seg in segments:
        ts = format_timestamp(seg["start"] + time_offset)
        lines.append(f"[{ts}] {seg['text']}")
    return "\n".join(lines)

def merge_with_speakers(
    transcript_segments: List[dict],
    speaker_segments: List[dict]
) -> List[dict]:
    """
    Merge Whisper transcript segments with pyannote speaker segments.
    Each transcript segment gets assigned the speaker with the most overlap.
    """
    results = []
    for seg in transcript_segments:
        best_speaker = "Unknown"
        best_overlap = 0.0
        
        for spk in speaker_segments:
            overlap_start = max(seg["start"], spk["start"])
            overlap_end = min(seg["end"], spk["end"])
            overlap = max(0.0, overlap_end - overlap_start)
            
            if overlap > best_overlap:
                best_overlap = overlap
                best_speaker = spk["speaker"]
        
        results.append({**seg, "speaker": best_speaker})
    
    return results