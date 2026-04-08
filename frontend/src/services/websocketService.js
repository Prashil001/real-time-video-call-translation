function toBase64(arrayBuffer) {
  let binary = "";
  const bytes = new Uint8Array(arrayBuffer);
  const chunkSize = 0x8000;

  for (let index = 0; index < bytes.length; index += chunkSize) {
    const slice = bytes.subarray(index, index + chunkSize);
    binary += String.fromCharCode(...slice);
  }

  return btoa(binary);
}

export function createSubtitleSocket({
  roomId,
  userId,
  displayName,
  sourceLanguage,
  targetLanguage,
}) {
  const wsUrl = import.meta.env.VITE_BACKEND_WS_URL;
  const socket = new WebSocket(wsUrl);

  const api = {
    onSubtitle: () => {},
    onError: () => {},
    connect() {
      socket.onopen = () => {
        socket.send(
          JSON.stringify({
            event: "join",
            roomId,
            userId,
            displayName,
            targetLanguage,
            sourceLanguage: sourceLanguage || "auto",
            mimeType: "audio/wav",
            minChunks: 1,
            maxPendingChunks: 3,
            maxBatchChunks: 2,
            maxForceChunks: 2,
          }),
        );
      };

      socket.onmessage = (event) => {
        const payload = JSON.parse(event.data);
        if (payload.event === "subtitle") {
          api.onSubtitle(payload);
          return;
        }

        if (payload.event === "error") {
          api.onError(payload);
        }
      };

      socket.onerror = (error) => {
        console.error("Subtitle socket error", error);
      };
    },
    sendChunk(arrayBuffer, mimeType) {
      if (socket.readyState !== WebSocket.OPEN) {
        return;
      }

      socket.send(
        JSON.stringify({
          event: "audio_chunk",
          mimeType,
          data: toBase64(arrayBuffer),
        }),
      );
    },
    disconnect() {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ event: "flush" }));
      }
      socket.close();
    },
  };

  return api;
}
