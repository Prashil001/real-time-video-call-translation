import asyncio
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import torch
from transformers import pipeline


logger = logging.getLogger("translation-service")


LANGUAGE_TO_HELSINKI = {
    ("en", "fr"): "Helsinki-NLP/opus-mt-en-fr",
    ("fr", "en"): "Helsinki-NLP/opus-mt-fr-en",
    ("en", "de"): "Helsinki-NLP/opus-mt-en-de",
    ("de", "en"): "Helsinki-NLP/opus-mt-de-en",
    ("en", "es"): "Helsinki-NLP/opus-mt-en-es",
    ("es", "en"): "Helsinki-NLP/opus-mt-es-en",
    ("en", "hi"): "Helsinki-NLP/opus-mt-en-hi",
    ("hi", "en"): "Helsinki-NLP/opus-mt-hi-en",
}


class TranslationService:
    def __init__(self) -> None:
        self.default_model = os.getenv("TRANSLATION_MODEL", "facebook/nllb-200-distilled-600M")
        self.executor = ThreadPoolExecutor(max_workers=int(os.getenv("TRANSLATION_WORKERS", "2")))
        self.device = 0 if torch.cuda.is_available() and os.getenv("TRANSLATION_DEVICE", "auto") != "cpu" else -1
        self._pipelines: dict[str, any] = {}
        self._pipeline_lock = threading.Lock()

    async def load(self) -> None:
        logger.info("Translation models will be loaded lazily on first translation request")

    def _warm_default_models(self) -> None:
        logger.info("Warming translation model cache")
        self._get_pipeline(self.default_model)

    async def translate_text(self, text: str, source_language: str, target_language: str) -> dict[str, str]:
        if not text.strip():
            return {"translated_text": ""}

        if source_language == target_language:
            return {"translated_text": text}

        loop = asyncio.get_running_loop()
        translated = await loop.run_in_executor(
            self.executor,
            self._translate_sync,
            text,
            source_language,
            target_language,
        )
        return {"translated_text": translated}

    def _translate_sync(self, text: str, source_language: str, target_language: str) -> str:
        model_name = LANGUAGE_TO_HELSINKI.get((source_language, target_language), self.default_model)
        translator = self._get_pipeline(model_name)

        if model_name == self.default_model:
            src = self._to_nllb_code(source_language)
            tgt = self._to_nllb_code(target_language)
            output = translator(text, src_lang=src, tgt_lang=tgt, max_length=256)
        else:
            output = translator(text, max_length=256)

        return output[0]["translation_text"].strip()

    def _get_pipeline(self, model_name: str):
        if model_name not in self._pipelines:
            with self._pipeline_lock:
                if model_name not in self._pipelines:
                    logger.info("Loading translation pipeline: %s", model_name)
                    self._pipelines[model_name] = pipeline(
                        task="translation",
                        model=model_name,
                        tokenizer=model_name,
                        device=self.device,
                    )
        return self._pipelines[model_name]

    @staticmethod
    def _to_nllb_code(language: str) -> str:
        mapping = {
            "en": "eng_Latn",
            "fr": "fra_Latn",
            "de": "deu_Latn",
            "es": "spa_Latn",
            "hi": "hin_Deva",
            "mr": "mar_Deva",
            "ta": "tam_Taml",
            "te": "tel_Telu",
            "ml": "mal_Mlym",
        }
        return mapping.get(language, "eng_Latn")
