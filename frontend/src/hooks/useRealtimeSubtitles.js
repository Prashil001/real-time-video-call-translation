import { useEffect, useRef, useState } from "react";

import { createSubtitleSocket } from "../services/websocketService";

export function useRealtimeSubtitles({
  roomId,
  user,
  displayName,
  targetLanguage,
  localAudioTrack,
}) {
  const [subtitlesBySpeaker, setSubtitlesBySpeaker] = useState({});
  const socketRef = useRef(null);
  const mediaRecorderRef = useRef(null);

  useEffect(() => {
    if (!roomId || !user || !localAudioTrack) {
      return undefined;
    }

    const socket = createSubtitleSocket({
      roomId,
      userId: user.uid,
      displayName,
      targetLanguage,
    });
    socketRef.current = socket;

    socket.onSubtitle = (payload) => {
      setSubtitlesBySpeaker((previous) => ({
        ...previous,
        [payload.speakerId]: {
          translatedText: payload.translatedText,
          originalText: payload.originalText,
          updatedAt: Date.now(),
        },
      }));
    };

    socket.connect();

    const mediaStream = new MediaStream([localAudioTrack]);
    const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus"
      : "audio/webm";

    const recorder = new MediaRecorder(mediaStream, {
      mimeType,
      audioBitsPerSecond: 48_000,
    });
    mediaRecorderRef.current = recorder;

    recorder.ondataavailable = async (event) => {
      if (event.data.size === 0) {
        return;
      }

      const buffer = await event.data.arrayBuffer();
      socket.sendChunk(buffer, mimeType);
    };

    recorder.start(1200);

    return () => {
      recorder.stop();
      socket.disconnect();
      socketRef.current = null;
      mediaRecorderRef.current = null;
    };
  }, [displayName, localAudioTrack, roomId, targetLanguage, user]);

  return {
    subtitlesBySpeaker,
    disconnect: () => socketRef.current?.disconnect(),
  };
}
