import { useEffect, useRef, useState } from "react";

import { createSubtitleSocket } from "../services/websocketService";

const CHUNK_DURATION_MS = 800;
const MIN_FLUSH_DURATION_MS = 180;
const SPEECH_RMS_THRESHOLD = 0.012;
const SPEECH_HANGOVER_MS = 320;

function mergeSamples(buffers, targetLength) {
  const merged = new Float32Array(targetLength);
  let offset = 0;

  while (offset < targetLength && buffers.length > 0) {
    const current = buffers[0];
    const remaining = targetLength - offset;

    if (current.length <= remaining) {
      merged.set(current, offset);
      offset += current.length;
      buffers.shift();
      continue;
    }

    merged.set(current.subarray(0, remaining), offset);
    buffers[0] = current.subarray(remaining);
    offset += remaining;
  }

  return merged;
}

function encodeWav(samples, sampleRate) {
  const bytesPerSample = 2;
  const dataSize = samples.length * bytesPerSample;
  const buffer = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buffer);

  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * bytesPerSample, true);
  view.setUint16(32, bytesPerSample, true);
  view.setUint16(34, 16, true);
  writeAscii(view, 36, "data");
  view.setUint32(40, dataSize, true);

  for (let index = 0; index < samples.length; index += 1) {
    const sample = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(44 + index * bytesPerSample, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
  }

  return buffer;
}

function writeAscii(view, offset, value) {
  for (let index = 0; index < value.length; index += 1) {
    view.setUint8(offset + index, value.charCodeAt(index));
  }
}

function calculateRms(samples) {
  let sum = 0;

  for (let index = 0; index < samples.length; index += 1) {
    const sample = samples[index];
    sum += sample * sample;
  }

  return Math.sqrt(sum / samples.length);
}

export function useRealtimeSubtitles({
  roomId,
  user,
  displayName,
  sourceLanguage,
  targetLanguage,
  localAudioTrack,
}) {
  const [subtitlesBySpeaker, setSubtitlesBySpeaker] = useState({});
  const [errorMessage, setErrorMessage] = useState("");
  const socketRef = useRef(null);
  const audioPipelineRef = useRef(null);

  useEffect(() => {
    if (!roomId || !user || !localAudioTrack) {
      return undefined;
    }

    const socket = createSubtitleSocket({
      roomId,
      userId: user.uid,
      displayName,
      sourceLanguage,
      targetLanguage,
    });
    socketRef.current = socket;

    socket.onSubtitle = (payload) => {
      setErrorMessage("");
      setSubtitlesBySpeaker((previous) => ({
        ...previous,
        [payload.speakerId]: {
          translatedText: payload.translatedText,
          originalText: payload.originalText,
          sourceLanguage: payload.sourceLanguage,
          targetLanguage: payload.targetLanguage,
          emittedAtMs: payload.emittedAtMs || null,
          processingMs: payload.processingMs || null,
          translationError: payload.translationError || "",
          updatedAt: Date.now(),
        },
      }));
    };
    socket.onError = (payload) => {
      setErrorMessage(payload.message || "Subtitle connection failed");
    };

    socket.connect();

    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (!AudioContextClass) {
      console.error("This browser does not support Web Audio capture for subtitles.");
      return () => {
        socket.disconnect();
        socketRef.current = null;
      };
    }

    const mediaStream = new MediaStream([localAudioTrack]);
    const audioContext = new AudioContextClass();
    const sourceNode = audioContext.createMediaStreamSource(mediaStream);
    const processorNode = audioContext.createScriptProcessor(4096, 1, 1);
    const muteNode = audioContext.createGain();

    muteNode.gain.value = 0;

    const samplesPerChunk = Math.max(
      1,
      Math.floor((audioContext.sampleRate * CHUNK_DURATION_MS) / 1000),
    );
    const minSamplesToFlush = Math.max(
      1,
      Math.floor((audioContext.sampleRate * MIN_FLUSH_DURATION_MS) / 1000),
    );

    const sampleBuffer = [];
    let bufferedSampleCount = 0;
    let activeSpeechUntilMs = 0;

    const sendBufferedAudio = (force = false) => {
      if (bufferedSampleCount < samplesPerChunk && (!force || bufferedSampleCount < minSamplesToFlush)) {
        return;
      }

      const targetLength = force ? bufferedSampleCount : samplesPerChunk;
      const pcmSamples = mergeSamples(sampleBuffer, targetLength);
      bufferedSampleCount -= targetLength;
      socket.sendChunk(encodeWav(pcmSamples, audioContext.sampleRate), "audio/wav");
    };

    processorNode.onaudioprocess = (event) => {
      const input = event.inputBuffer.getChannelData(0);
      const chunk = new Float32Array(input.length);
      chunk.set(input);
      const now = performance.now();
      const rms = calculateRms(chunk);
      const isSpeech = rms >= SPEECH_RMS_THRESHOLD;

      if (isSpeech) {
        activeSpeechUntilMs = now + SPEECH_HANGOVER_MS;
      }

      if (isSpeech || now <= activeSpeechUntilMs) {
        sampleBuffer.push(chunk);
        bufferedSampleCount += chunk.length;
      } else if (bufferedSampleCount > 0) {
        sendBufferedAudio(true);
      }

      while (bufferedSampleCount >= samplesPerChunk) {
        sendBufferedAudio();
      }
    };

    sourceNode.connect(processorNode);
    processorNode.connect(muteNode);
    muteNode.connect(audioContext.destination);
    void audioContext.resume().catch((error) => {
      console.error("Failed to start subtitle audio context", error);
    });

    audioPipelineRef.current = {
      audioContext,
      sourceNode,
      processorNode,
      muteNode,
      sendBufferedAudio,
    };

    return () => {
      audioPipelineRef.current?.sendBufferedAudio(true);
      audioPipelineRef.current?.processorNode.disconnect();
      audioPipelineRef.current?.sourceNode.disconnect();
      audioPipelineRef.current?.muteNode.disconnect();
      void audioPipelineRef.current?.audioContext.close();
      socket.disconnect();
      socketRef.current = null;
      audioPipelineRef.current = null;
    };
  }, [displayName, localAudioTrack, roomId, sourceLanguage, targetLanguage, user]);

  return {
    subtitlesBySpeaker,
    errorMessage,
    disconnect: () => socketRef.current?.disconnect(),
  };
}
