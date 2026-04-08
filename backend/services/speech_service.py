import asyncio
import io
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import av
import numpy as np
from faster_whisper import WhisperModel


logger = logging.getLogger("speech-service")


class SpeechService:
    def __init__(self) -> None:
        self.model_name = os.getenv("WHISPER_MODEL", "small")
        self.device = os.getenv("WHISPER_DEVICE", "cpu")
        self.compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
        self.executor = ThreadPoolExecutor(max_workers=int(os.getenv("WHISPER_WORKERS", "2")))
        self.model: WhisperModel | None = None

    async def load(self) -> None:
        loop = asyncio.get_running_loop()
        self.model = await loop.run_in_executor(self.executor, self._load_model)

    def _load_model(self) -> WhisperModel:
        logger.info(
            "Initializing Whisper model=%s device=%s compute_type=%s",
            self.model_name,
            self.device,
            self.compute_type,
        )
        return WhisperModel(self.model_name, device=self.device, compute_type=self.compute_type)

    async def transcribe_chunk(
        self,
        audio_bytes: bytes,
        mime_type: str,
        source_language: str,
    ) -> dict[str, Any]:
        if self.model is None:
            raise RuntimeError("Speech model is not ready")

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self.executor,
            self._transcribe_sync,
            audio_bytes,
            mime_type,
            source_language,
        )

    async def transcribe_chunks(
        self,
        chunks: list[tuple[bytes, str]],
        source_language: str,
    ) -> dict[str, Any]:
        if self.model is None:
            raise RuntimeError("Speech model is not ready")

        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self.executor,
            self._transcribe_many_sync,
            chunks,
            source_language,
        )

    def _transcribe_sync(
        self,
        audio_bytes: bytes,
        mime_type: str,
        source_language: str,
    ) -> dict[str, Any]:
        waveform = self._decode_audio(audio_bytes, mime_type)
        if waveform.size == 0:
            return {"text": "", "detected_language": source_language, "confidence": 0.0}

        segments, info = self.model.transcribe(
            waveform,
            beam_size=1,
            best_of=1,
            vad_filter=True,
            condition_on_previous_text=False,
            multilingual=True,
            language=None if source_language == "auto" else source_language,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        probability = getattr(info, "language_probability", 0.0)

        return {
            "text": text,
            "detected_language": getattr(info, "language", source_language),
            "confidence": round(float(probability), 3),
        }

    def _transcribe_many_sync(
        self,
        chunks: list[tuple[bytes, str]],
        source_language: str,
    ) -> dict[str, Any]:
        waveforms: list[np.ndarray] = []

        for audio_bytes, mime_type in chunks:
            waveform = self._decode_audio(audio_bytes, mime_type)
            if waveform.size > 0:
                waveforms.append(waveform)

        if not waveforms:
            return {"text": "", "detected_language": source_language, "confidence": 0.0}

        merged = np.concatenate(waveforms)
        return self._run_transcription(merged, source_language)

    def _run_transcription(self, waveform: np.ndarray, source_language: str) -> dict[str, Any]:
        if waveform.size == 0:
            return {"text": "", "detected_language": source_language, "confidence": 0.0}

        segments, info = self.model.transcribe(
            waveform,
            beam_size=1,
            best_of=1,
            vad_filter=True,
            condition_on_previous_text=False,
            multilingual=True,
            language=None if source_language == "auto" else source_language,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        probability = getattr(info, "language_probability", 0.0)

        return {
            "text": text,
            "detected_language": getattr(info, "language", source_language),
            "confidence": round(float(probability), 3),
        }

    def _decode_audio(self, audio_bytes: bytes, mime_type: str) -> np.ndarray:
        input_buffer = io.BytesIO(audio_bytes)
        frames: list[np.ndarray] = []

        try:
            container = av.open(input_buffer, format=self._guess_format(mime_type))
            resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)

            for frame in container.decode(audio=0):
                for resampled in resampler.resample(frame):
                    chunk = resampled.to_ndarray()
                    frames.append(chunk.astype(np.float32) / 32768.0)
        except av.FFmpegError as exc:
            logger.warning("Skipping undecodable audio chunk: %s", exc)
            return np.array([], dtype=np.float32)

        if not frames:
            return np.array([], dtype=np.float32)

        return np.concatenate(frames, axis=1).flatten()

    @staticmethod
    def _guess_format(mime_type: str) -> str | None:
        if "webm" in mime_type:
            return "webm"
        if "ogg" in mime_type:
            return "ogg"
        if "wav" in mime_type:
            return "wav"
        return None
