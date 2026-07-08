"""
Audio Recorder
===============
Captures system audio via WASAPI loopback using PyAudioWPatch.
Records audio in a background thread and provides buffered chunks
for real-time transcription.
"""

import logging
import threading
import time
import wave
import os
from datetime import datetime
from typing import Optional

import numpy as np

try:
    import pyaudiowpatch as pyaudio
    HAS_PYAUDIO = True
except ImportError:
    HAS_PYAUDIO = False

import config

logger = logging.getLogger("recorder")


class AudioRecorder:
    """
    WASAPI loopback audio recorder.

    Records system audio into an in-memory numpy buffer.
    The buffer can be consumed in chunks for real-time transcription.
    """

    def __init__(self):
        if not HAS_PYAUDIO:
            raise ImportError(
                "PyAudioWPatch is required for audio recording. "
                "Install it with: pip install PyAudioWPatch"
            )

        self._pa: Optional[pyaudio.PyAudio] = None
        self._stream = None
        self._recording = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

        # Audio buffer — accumulated samples (float32, mono, 16 kHz)
        self._buffer: np.ndarray = np.array([], dtype=np.float32)

        # Source device info
        self._device_info = None
        self._source_rate: int = 0
        self._source_channels: int = 0

        # For WAV file saving
        self._wav_path: Optional[str] = None
        self._wav_writer: Optional[wave.Wave_write] = None

        # Meeting timestamp for file naming
        self._meeting_start: Optional[datetime] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start_recording(self) -> str:
        """
        Start capturing system audio via WASAPI loopback.
        Returns the path to the transcript file stem (without extension).
        """
        if self._recording:
            logger.warning("Already recording — ignoring start request")
            return self._get_file_stem()

        self._meeting_start = datetime.now()
        file_stem = self._get_file_stem()

        logger.info("Starting audio recording …")

        # Initialize PyAudio and find loopback device
        self._pa = pyaudio.PyAudio()
        self._device_info = self._find_loopback_device()

        if self._device_info is None:
            self._pa.terminate()
            self._pa = None
            raise RuntimeError("No WASAPI loopback device found")

        self._source_rate = int(self._device_info["defaultSampleRate"])
        self._source_channels = int(self._device_info["maxInputChannels"])

        logger.info(
            "Loopback device: %s (%d Hz, %d ch)",
            self._device_info["name"],
            self._source_rate,
            self._source_channels,
        )

        # Optionally save raw audio
        if config.SAVE_RAW_AUDIO:
            self._wav_path = os.path.join(config.AUDIO_DIR, f"{file_stem}.wav")
            self._wav_writer = wave.open(self._wav_path, "wb")
            self._wav_writer.setnchannels(config.AUDIO_CHANNELS)
            self._wav_writer.setsampwidth(2)  # 16-bit
            self._wav_writer.setframerate(config.AUDIO_SAMPLE_RATE)

        # Reset buffer
        with self._lock:
            self._buffer = np.array([], dtype=np.float32)

        # Open the stream
        self._recording = True
        self._stream = self._pa.open(
            format=pyaudio.paFloat32,
            channels=self._source_channels,
            rate=self._source_rate,
            input=True,
            input_device_index=self._device_info["index"],
            frames_per_buffer=1024,
            stream_callback=self._audio_callback,
        )
        self._stream.start_stream()

        logger.info("Recording started — WASAPI loopback → %d Hz mono", config.AUDIO_SAMPLE_RATE)
        return file_stem

    def get_chunk(self) -> Optional[np.ndarray]:
        """
        Return the current audio buffer and clear it.
        Returns None if the buffer is empty or too short.
        """
        with self._lock:
            if len(self._buffer) == 0:
                return None

            chunk = self._buffer.copy()
            self._buffer = np.array([], dtype=np.float32)

        # Check minimum length
        duration = len(chunk) / config.AUDIO_SAMPLE_RATE
        if duration < config.MIN_AUDIO_LENGTH:
            logger.debug("Chunk too short (%.1fs) — skipping", duration)
            # Put it back
            with self._lock:
                self._buffer = np.concatenate([chunk, self._buffer])
            return None

        logger.debug("Returning audio chunk: %.1fs, %d samples", duration, len(chunk))
        return chunk

    def stop_recording(self) -> Optional[np.ndarray]:
        """
        Stop recording and return any remaining audio in the buffer.
        """
        if not self._recording:
            logger.warning("Not recording — ignoring stop request")
            return None

        logger.info("Stopping audio recording …")
        self._recording = False

        # Stop and close stream
        if self._stream is not None:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception as exc:
                logger.warning("Error closing stream: %s", exc)
            self._stream = None

        # Terminate PyAudio
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:
                pass
            self._pa = None

        # Close WAV file
        if self._wav_writer is not None:
            try:
                self._wav_writer.close()
            except Exception:
                pass
            self._wav_writer = None
            logger.info("Raw audio saved to: %s", self._wav_path)

        # Return remaining buffer
        with self._lock:
            remaining = self._buffer.copy() if len(self._buffer) > 0 else None
            self._buffer = np.array([], dtype=np.float32)

        if remaining is not None:
            duration = len(remaining) / config.AUDIO_SAMPLE_RATE
            logger.info("Returning final audio chunk: %.1fs", duration)

        logger.info("Recording stopped")
        return remaining

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _audio_callback(self, in_data, frame_count, time_info, status):
        """PyAudio stream callback — runs in a separate thread."""
        if not self._recording:
            return (None, pyaudio.paComplete)

        try:
            # Convert raw bytes → float32 numpy array
            audio = np.frombuffer(in_data, dtype=np.float32)

            # Reshape to (samples, channels) if multi-channel
            if self._source_channels > 1:
                audio = audio.reshape(-1, self._source_channels)
                # Downmix to mono by averaging channels
                audio = audio.mean(axis=1)

            # Resample to target rate if needed
            if self._source_rate != config.AUDIO_SAMPLE_RATE:
                audio = self._resample(audio, self._source_rate, config.AUDIO_SAMPLE_RATE)

            # Append to buffer
            with self._lock:
                self._buffer = np.concatenate([self._buffer, audio])

            # Optionally write to WAV
            if self._wav_writer is not None:
                # Convert float32 [-1, 1] to int16 for WAV
                pcm = (audio * 32767).astype(np.int16)
                self._wav_writer.writeframes(pcm.tobytes())

        except Exception as exc:
            logger.error("Audio callback error: %s", exc)

        return (None, pyaudio.paContinue)

    def _find_loopback_device(self) -> Optional[dict]:
        """Find the default WASAPI loopback device."""
        try:
            # Get the default WASAPI output device info
            wasapi_info = self._pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_output_idx = wasapi_info["defaultOutputDevice"]

            # Find its loopback counterpart
            for i in range(self._pa.get_device_count()):
                device = self._pa.get_device_info_by_index(i)

                # PyAudioWPatch marks loopback devices with isLoopbackDevice
                if device.get("isLoopbackDevice", False):
                    # Check if this loopback corresponds to the default output
                    # The loopback device name typically contains the output device name
                    default_device = self._pa.get_device_info_by_index(default_output_idx)
                    if default_device["name"] in device["name"]:
                        return device

            # If exact match not found, return the first loopback device
            for i in range(self._pa.get_device_count()):
                device = self._pa.get_device_info_by_index(i)
                if device.get("isLoopbackDevice", False):
                    logger.warning(
                        "Using first available loopback device: %s", device["name"]
                    )
                    return device

        except Exception as exc:
            logger.error("Error finding loopback device: %s", exc)

        return None

    @staticmethod
    def _resample(audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
        """
        Simple linear interpolation resampling.
        Good enough for speech — avoids scipy dependency.
        """
        if src_rate == dst_rate:
            return audio

        duration = len(audio) / src_rate
        target_len = int(duration * dst_rate)
        if target_len == 0:
            return np.array([], dtype=np.float32)

        indices = np.linspace(0, len(audio) - 1, target_len)
        resampled = np.interp(indices, np.arange(len(audio)), audio)
        return resampled.astype(np.float32)

    def _get_file_stem(self) -> str:
        """Generate a file stem based on meeting start time."""
        if self._meeting_start is None:
            self._meeting_start = datetime.now()
        return self._meeting_start.strftime("%Y-%m-%d_%H-%M_Meeting")
