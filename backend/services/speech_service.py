import asyncio
import io
import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import av
import ctranslate2
import numpy as np
from faster_whisper import WhisperModel


logger = logging.getLogger("speech-service")


class SpeechService:
    def __init__(self) -> None:
        self.model_name = os.getenv("WHISPER_MODEL", "small")
        self.device = self._resolve_device(os.getenv("WHISPER_DEVICE", "auto"))
        default_compute_type = "int8_float16" if self.device == "cuda" else "int8"
        self.compute_type = os.getenv("WHISPER_COMPUTE_TYPE", default_compute_type)
        default_workers = "1" if self.device == "cuda" else "2"
        self.executor = ThreadPoolExecutor(max_workers=int(os.getenv("WHISPER_WORKERS", default_workers)))
        self.vad_filter = os.getenv("WHISPER_VAD_FILTER", "false").lower() == "true"
        self.model: WhisperModel | None = None
        self._model_lock = threading.Lock()

    async def load(self) -> None:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self.executor, self._ensure_model_loaded)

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
        task: str = "transcribe",
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self.executor, self._ensure_model_loaded)
        return await loop.run_in_executor(
            self.executor,
            self._transcribe_sync,
            audio_bytes,
            mime_type,
            source_language,
            task,
        )

    async def transcribe_chunks(
        self,
        chunks: list[tuple[bytes, str]],
        source_language: str,
        task: str = "transcribe",
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self.executor, self._ensure_model_loaded)
        return await loop.run_in_executor(
            self.executor,
            self._transcribe_many_sync,
            chunks,
            source_language,
            task,
        )

    def _ensure_model_loaded(self) -> None:
        if self.model is not None:
            return
        with self._model_lock:
            if self.model is None:
                self.model = self._load_model()

    def _transcribe_sync(
        self,
        audio_bytes: bytes,
        mime_type: str,
        source_language: str,
        task: str,
    ) -> dict[str, Any]:
        waveform = self._decode_audio(audio_bytes, mime_type)
        if waveform.size == 0:
            return {"text": "", "detected_language": source_language, "confidence": 0.0}

        return self._run_transcription(waveform, source_language, task)

    def _transcribe_many_sync(
        self,
        chunks: list[tuple[bytes, str]],
        source_language: str,
        task: str,
    ) -> dict[str, Any]:
        waveforms: list[np.ndarray] = []

        for audio_bytes, mime_type in chunks:
            waveform = self._decode_audio(audio_bytes, mime_type)
            if waveform.size > 0:
                waveforms.append(waveform)

        if not waveforms:
            return {"text": "", "detected_language": source_language, "confidence": 0.0}

        merged = np.concatenate(waveforms)
        return self._run_transcription(merged, source_language, task)

    def _run_transcription(self, waveform: np.ndarray, source_language: str, task: str) -> dict[str, Any]:
        if waveform.size == 0:
            return {"text": "", "detected_language": source_language, "confidence": 0.0}

        segments, info = self.model.transcribe(
            waveform,
            task=task,
            beam_size=1,
            best_of=1,
            patience=1.0,
            vad_filter=self.vad_filter,
            compression_ratio_threshold=2.0,
            log_prob_threshold=-1.0,
            no_speech_threshold=0.55,
            hallucination_silence_threshold=0.25,
            condition_on_previous_text=False,
            without_timestamps=True,
            multilingual=False,
            language=None if source_language == "auto" else source_language,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        probability = getattr(info, "language_probability", 0.0)
        detected_language = source_language if source_language != "auto" else getattr(info, "language", source_language)

        if self._looks_like_wrong_script(text, detected_language):
            logger.info("Discarding transcript with mismatched script for source_language=%s text=%r", detected_language, text)
            text = ""

        return {
            "text": text,
            "detected_language": detected_language,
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

    @staticmethod
    def _looks_like_wrong_script(text: str, source_language: str) -> bool:
        if not text:
            return False

        if source_language not in {"hi", "mr"}:
            return False

        devanagari = len(re.findall(r"[\u0900-\u097F]", text))
        latin = len(re.findall(r"[A-Za-z]", text))
        cjk = len(re.findall(r"[\u3040-\u30FF\u3400-\u4DBF\u4E00-\u9FFF]", text))

        return cjk >= 3 and cjk > (devanagari + latin)

    @staticmethod
    def _resolve_device(requested_device: str) -> str:
        if requested_device and requested_device != "auto":
            return requested_device

        try:
            if ctranslate2.get_cuda_device_count() > 0:
                return "cuda"
        except Exception:  # noqa: BLE001
            logger.warning("Could not query CUDA devices for Whisper; falling back to CPU")

        return "cpu"
