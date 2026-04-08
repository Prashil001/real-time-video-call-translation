import asyncio
import base64
import json
import logging
import time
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
    speech_chunks: list[tuple[bytes, str]] = []
    chunk_lock = asyncio.Lock()
    processing_lock = asyncio.Lock()
    flush_task: asyncio.Task | None = None

    async def flush_buffer(force: bool = False) -> None:
        nonlocal speech_chunks

        if speech_service is None or translation_service is None or stream_context is None:
            return

        async with processing_lock:
            async with chunk_lock:
                if not speech_chunks:
                    return

                min_chunks = stream_context["audio_config"]["min_chunks"]
                if not force and len(speech_chunks) < min_chunks:
                    return

                chunks_to_process = list(speech_chunks)
                speech_chunks = []

            try:
                started_at = time.perf_counter()
                stt_task = "translate" if stream_context["target_language"] == "en" else "transcribe"
                transcript = await speech_service.transcribe_chunks(
                    chunks=chunks_to_process,
                    source_language=stream_context["source_language"],
                    task=stt_task,
                )

                if not transcript["text"].strip():
                    return

                if stt_task == "translate":
                    translated_text = transcript["text"]
                else:
                    translated = await translation_service.translate_text(
                        text=transcript["text"],
                        source_language=transcript["detected_language"],
                        target_language=stream_context["target_language"],
                    )
                    translated_text = translated["translated_text"]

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
                }
                await connection_manager.broadcast_to_room(stream_context["room_id"], payload)
                logger.info(
                    "Subtitle emitted room=%s speaker=%s chars=%s processing_ms=%s",
                    stream_context["room_id"],
                    stream_context["user_id"],
                    len(translated_text),
                    processing_ms,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Failed to process audio chunk: %s", exc)
                if websocket.client_state.name == "CONNECTED":
                    await websocket.send_json(
                        {
                            "event": "error",
                            "message": "Audio processing failed",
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
                            "min_chunks": payload.get("minChunks", 2),
                        },
                    }
                    await connection_manager.connect(
                        room_id=stream_context["room_id"],
                        user_id=stream_context["user_id"],
                        websocket=websocket,
                    )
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
                        if len(speech_chunks) > 12:
                            # Keep latency bounded under heavy load.
                            speech_chunks = speech_chunks[-12:]

                    if (
                        len(speech_chunks) >= stream_context["audio_config"]["min_chunks"]
                        and (flush_task is None or flush_task.done())
                    ):
                        flush_task = asyncio.create_task(flush_buffer())

                elif event == "flush":
                    await flush_buffer(force=True)

                elif event == "ping":
                    await websocket.send_json({"event": "pong"})

            elif "bytes" in message and message["bytes"] is not None:
                if stream_context is None:
                    raise RuntimeError("Socket must join a room before streaming")

                async with chunk_lock:
                    speech_chunks.append((message["bytes"], stream_context["audio_config"]["mime_type"]))
                    if len(speech_chunks) > 12:
                        speech_chunks = speech_chunks[-12:]

                if (
                    len(speech_chunks) >= stream_context["audio_config"]["min_chunks"]
                    and (flush_task is None or flush_task.done())
                ):
                    flush_task = asyncio.create_task(flush_buffer())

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
        if flush_task is not None:
            try:
                await flush_task
            except Exception:  # noqa: BLE001
                pass
        if stream_context is not None:
            await flush_buffer(force=True)
            await connection_manager.disconnect(stream_context["room_id"], stream_context["user_id"])
