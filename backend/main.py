import asyncio
import base64
import json
import logging
import time
from collections import deque
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from services.speech_service import SpeechService
from services.translation_service import TranslationService
from websocket_manager import RoomConnectionManager


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("realtime-translator")

speech_service: SpeechService | None = None
translation_service: TranslationService | None = None
connection_manager = RoomConnectionManager()


@asynccontextmanager
async def lifespan(_: FastAPI):
    global speech_service, translation_service

    logger.info("Loading ML services...")
    speech_service = SpeechService()
    translation_service = TranslationService()
    await asyncio.gather(
        speech_service.load(),
        translation_service.load(),
    )
    logger.info("ML services loaded successfully")

    yield

    logger.info("Shutting down services...")
    await connection_manager.shutdown()


app = FastAPI(
    title="Realtime Video Translation Backend",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.websocket("/ws/stream")
async def stream_audio(websocket: WebSocket):
    await websocket.accept()

    stream_context: dict[str, Any] | None = None
    speech_chunks: deque[tuple[bytes, str]] = deque()
    chunk_lock = asyncio.Lock()
    flush_signal = asyncio.Event()
    flush_requested = False
    shutdown_requested = False
    processor_task: asyncio.Task | None = None

    async def process_pending_audio() -> None:
        nonlocal flush_requested

        while True:
            await flush_signal.wait()
            flush_signal.clear()

            while True:
                if speech_service is None or translation_service is None or stream_context is None:
                    return

                async with chunk_lock:
                    if not speech_chunks:
                        flush_requested = False
                        if shutdown_requested:
                            return
                        break

                    min_chunks = stream_context["audio_config"]["min_chunks"]
                    should_force = flush_requested or shutdown_requested
                    if not should_force and len(speech_chunks) < min_chunks:
                        break

                    take_limit = (
                        stream_context["audio_config"]["max_force_chunks"]
                        if should_force
                        else stream_context["audio_config"]["max_batch_chunks"]
                    )
                    if len(speech_chunks) > take_limit:
                        dropped = len(speech_chunks) - take_limit
                        while len(speech_chunks) > take_limit:
                            speech_chunks.popleft()
                        logger.info(
                            "Dropping stale subtitle backlog room=%s dropped_chunks=%s",
                            stream_context["room_id"],
                            dropped,
                        )

                    chunks_to_process = [speech_chunks.popleft() for _ in range(min(take_limit, len(speech_chunks)))]
                    flush_requested = False

                try:
                    started_at = time.perf_counter()
                    transcript = await speech_service.transcribe_chunks(
                        chunks=chunks_to_process,
                        source_language=stream_context["source_language"],
                        task="transcribe",
                    )

                    if not transcript["text"].strip():
                        if shutdown_requested and not speech_chunks:
                            return
                        continue

                    translated_text = ""
                    translation_error: str | None = None
                    try:
                        translation = await translation_service.translate_text(
                            text=transcript["text"],
                            source_language=transcript["detected_language"],
                            target_language=stream_context["target_language"],
                        )
                        translated_text = translation["translated_text"]
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("Translation failed: %s", exc)
                        translation_error = "Translation unavailable. Showing recognized speech only."

                    processing_ms = int((time.perf_counter() - started_at) * 1000)
                    payload = {
                        "event": "subtitle",
                        "roomId": stream_context["room_id"],
                        "speakerId": stream_context["user_id"],
                        "speakerName": stream_context["display_name"],
                        "sourceLanguage": transcript["detected_language"],
                        "targetLanguage": stream_context["target_language"],
                        "originalText": transcript["text"],
                        "translatedText": translated_text,
                        "confidence": transcript["confidence"],
                        "emittedAtMs": int(time.time() * 1000),
                        "processingMs": processing_ms,
                        "translationError": translation_error,
                    }
                    await connection_manager.broadcast_to_room(stream_context["room_id"], payload)
                    logger.info(
                        "Subtitle emitted room=%s speaker=%s chars=%s processing_ms=%s",
                        stream_context["room_id"],
                        stream_context["user_id"],
                        len(translated_text or transcript["text"]),
                        processing_ms,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Failed to process audio chunk: %s", exc)
                    if websocket.client_state.name == "CONNECTED":
                        await websocket.send_json(
                            {
                                "event": "error",
                                "message": "Speech processing failed",
                            }
                        )

    try:
        while True:
            message = await websocket.receive()

            if "text" in message and message["text"] is not None:
                payload = json.loads(message["text"])
                event = payload.get("event")

                if event == "join":
                    stream_context = {
                        "room_id": payload["roomId"],
                        "user_id": payload["userId"],
                        "display_name": payload.get("displayName", "Anonymous"),
                        "source_language": payload.get("sourceLanguage", "auto"),
                        "target_language": payload.get("targetLanguage", "en"),
                        "audio_config": {
                            "mime_type": payload.get("mimeType", "audio/webm"),
                            "min_chunks": payload.get("minChunks", 1),
                            "max_pending_chunks": payload.get("maxPendingChunks", 3),
                            "max_batch_chunks": payload.get("maxBatchChunks", 2),
                            "max_force_chunks": payload.get("maxForceChunks", 2),
                        },
                    }
                    await connection_manager.connect(
                        room_id=stream_context["room_id"],
                        user_id=stream_context["user_id"],
                        websocket=websocket,
                    )
                    if processor_task is None:
                        processor_task = asyncio.create_task(process_pending_audio())
                    await websocket.send_json(
                        {
                            "event": "joined",
                            "roomId": stream_context["room_id"],
                            "userId": stream_context["user_id"],
                        }
                    )

                elif event == "audio_chunk":
                    if stream_context is None:
                        raise RuntimeError("Socket must join a room before streaming")

                    encoded = payload.get("data")
                    if not encoded:
                        continue

                    mime_type = payload.get(
                        "mimeType",
                        stream_context["audio_config"]["mime_type"],
                    )
                    async with chunk_lock:
                        speech_chunks.append((base64.b64decode(encoded), mime_type))
                        max_pending_chunks = stream_context["audio_config"]["max_pending_chunks"]
                        while len(speech_chunks) > max_pending_chunks:
                            speech_chunks.popleft()
                    flush_signal.set()

                elif event == "flush":
                    flush_requested = True
                    flush_signal.set()

                elif event == "ping":
                    await websocket.send_json({"event": "pong"})

            elif "bytes" in message and message["bytes"] is not None:
                if stream_context is None:
                    raise RuntimeError("Socket must join a room before streaming")

                async with chunk_lock:
                    speech_chunks.append((message["bytes"], stream_context["audio_config"]["mime_type"]))
                    max_pending_chunks = stream_context["audio_config"]["max_pending_chunks"]
                    while len(speech_chunks) > max_pending_chunks:
                        speech_chunks.popleft()
                flush_signal.set()

    except WebSocketDisconnect:
        logger.info("WebSocket disconnected")
    except RuntimeError as exc:
        if 'disconnect message has been received' in str(exc):
            logger.info("WebSocket disconnected")
        else:
            logger.exception("WebSocket stream crashed: %s", exc)
    except Exception as exc:  # noqa: BLE001
        logger.exception("WebSocket stream crashed: %s", exc)
        try:
            await websocket.send_json({"event": "error", "message": str(exc)})
        except Exception:  # noqa: BLE001
            pass
    finally:
        shutdown_requested = True
        flush_requested = True
        flush_signal.set()
        if processor_task is not None:
            try:
                await processor_task
            except Exception:  # noqa: BLE001
                pass
        if stream_context is not None:
            await connection_manager.disconnect(stream_context["room_id"], stream_context["user_id"])
