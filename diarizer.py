"""
Diarizer — speaker identification using pyannote.audio
Requires: pip install pyannote.audio
And a HuggingFace token with access to pyannote/speaker-diarization-3.1
"""
import logging
from typing import List, Optional
import numpy as np

logger = logging.getLogger("diarizer")

class Diarizer:
    def __init__(self, hf_token: str):
        from pyannote.audio import Pipeline
        self._pipeline = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-3.1",
            use_auth_token=hf_token
        )
        # Move to GPU if available
        try:
            import torch
            if torch.cuda.is_available():
                self._pipeline = self._pipeline.to(torch.device("cuda"))
        except ImportError:
            pass

    def diarize(self, audio: np.ndarray, sample_rate: int = 16000) -> List[dict]:
        """
        Returns speaker segments: [{"start": 0.0, "end": 2.5, "speaker": "SPEAKER_00"}, ...]
        """
        import torch
        waveform = torch.tensor(audio).unsqueeze(0)  # (1, samples)
        diarization = self._pipeline({"waveform": waveform, "sample_rate": sample_rate})
        
        segments = []
        for turn, _, speaker in diarization.itertracks(yield_label=True):
            segments.append({
                "start": turn.start,
                "end": turn.end,
                "speaker": speaker
            })
        return segments