import { useEffect, useRef, useState } from "react";

import {
  cleanupParticipant,
  createOrJoinRoom,
  listenForParticipants,
  listenForSignals,
  sendSignal,
} from "../services/signalingService";

const RTC_CONFIGURATION = {
  iceServers: [
    { urls: "stun:stun.l.google.com:19302" },
    { urls: "stun:stun1.l.google.com:19302" },
  ],
};

export function useCallRoom({ roomId, user, displayName }) {
  const [participants, setParticipants] = useState([]);
  const [localStream, setLocalStream] = useState(null);
  const [connectionState, setConnectionState] = useState("idle");
  const [errorMessage, setErrorMessage] = useState("");
  const [isMicEnabled, setIsMicEnabled] = useState(true);
  const [isCameraEnabled, setIsCameraEnabled] = useState(true);
  const peerConnectionsRef = useRef(new Map());
  const remoteStreamsRef = useRef(new Map());
  const subscriptionsRef = useRef([]);

  useEffect(() => {
    if (!roomId || !user) {
      return undefined;
    }

    let active = true;

    async function setupRoom() {
      setConnectionState("connecting");
      setErrorMessage("");

      if (!window.isSecureContext && window.location.hostname !== "localhost") {
        throw new Error(
          "Camera and microphone need HTTPS on this device. Open the app over HTTPS or test on localhost.",
        );
      }

      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("This browser does not support camera and microphone access.");
      }

      const stream = await navigator.mediaDevices.getUserMedia({
        video: true,
        audio: {
          channelCount: 1,
          autoGainControl: true,
          echoCancellation: true,
          noiseSuppression: true,
        },
      });

      if (!active) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }

      setLocalStream(stream);
      setIsMicEnabled(stream.getAudioTracks().every((track) => track.enabled));
      setIsCameraEnabled(stream.getVideoTracks().every((track) => track.enabled));
      await createOrJoinRoom({ roomId, userId: user.uid, displayName });

      const unsubscribeParticipants = listenForParticipants(roomId, user.uid, async (remoteUser) => {
        if (!active || remoteUser.id === user.uid) {
          return;
        }

        const shouldInitiate = user.uid.localeCompare(remoteUser.id) < 0;
        await ensurePeerConnection({
          remoteUserId: remoteUser.id,
          remoteDisplayName: remoteUser.displayName,
          localUserId: user.uid,
          localStream: stream,
          roomId,
          shouldInitiate,
        });
      });

      const unsubscribeSignals = listenForSignals(roomId, user.uid, async (signal) => {
        await handleSignal({
          signal,
          roomId,
          localUserId: user.uid,
          localStream: stream,
        });
      });

      subscriptionsRef.current = [unsubscribeParticipants, unsubscribeSignals];
      setConnectionState("connected");
    }

    setupRoom().catch((error) => {
      console.error("Failed to setup room", error);
      setConnectionState("error");
      setErrorMessage(error?.message || "Unknown room setup error");
    });

    return () => {
      active = false;
      subscriptionsRef.current.forEach((unsubscribe) => unsubscribe?.());
      subscriptionsRef.current = [];
      teardownConnections();
      cleanupParticipant(roomId, user.uid).catch(console.error);
    };
  }, [displayName, roomId, user]);

  async function ensurePeerConnection({
    remoteUserId,
    remoteDisplayName,
    localUserId,
    localStream: stream,
    roomId: activeRoomId,
    shouldInitiate,
  }) {
    if (peerConnectionsRef.current.has(remoteUserId)) {
      return peerConnectionsRef.current.get(remoteUserId);
    }

    const peerConnection = new RTCPeerConnection(RTC_CONFIGURATION);
    peerConnectionsRef.current.set(remoteUserId, peerConnection);

    stream.getTracks().forEach((track) => {
      peerConnection.addTrack(track, stream);
    });

    peerConnection.onicecandidate = async (event) => {
      if (!event.candidate) {
        return;
      }

      await sendSignal(activeRoomId, {
        type: "candidate",
        from: localUserId,
        to: remoteUserId,
        candidate: event.candidate.toJSON(),
      });
    };

    peerConnection.onconnectionstatechange = () => {
      setConnectionState(peerConnection.connectionState);
    };

    peerConnection.ontrack = (event) => {
      const [streamFromTrack] = event.streams;
      remoteStreamsRef.current.set(remoteUserId, streamFromTrack);
      setParticipants((previous) => {
        const next = previous.filter((participant) => participant.id !== remoteUserId);
        next.push({
          id: remoteUserId,
          displayName: remoteDisplayName,
          stream: streamFromTrack,
        });
        return next;
      });
    };

    if (shouldInitiate) {
      const offer = await peerConnection.createOffer();
      await peerConnection.setLocalDescription(offer);
      await sendSignal(activeRoomId, {
        type: "offer",
        from: localUserId,
        to: remoteUserId,
        sdp: offer.sdp,
      });
    }

    return peerConnection;
  }

  async function handleSignal({ signal, roomId: activeRoomId, localUserId, localStream: stream }) {
    const peerConnection =
      peerConnectionsRef.current.get(signal.from) ||
      (await ensurePeerConnection({
        remoteUserId: signal.from,
        remoteDisplayName: signal.fromName || signal.from,
        localUserId,
        localStream: stream,
        roomId: activeRoomId,
        shouldInitiate: false,
      }));

    if (signal.type === "offer") {
      await peerConnection.setRemoteDescription(
        new RTCSessionDescription({ type: "offer", sdp: signal.sdp }),
      );
      const answer = await peerConnection.createAnswer();
      await peerConnection.setLocalDescription(answer);
      await sendSignal(activeRoomId, {
        type: "answer",
        from: localUserId,
        to: signal.from,
        sdp: answer.sdp,
      });
    }

    if (signal.type === "answer") {
      await peerConnection.setRemoteDescription(
        new RTCSessionDescription({ type: "answer", sdp: signal.sdp }),
      );
    }

    if (signal.type === "candidate" && signal.candidate) {
      await peerConnection.addIceCandidate(new RTCIceCandidate(signal.candidate));
    }
  }

  function teardownConnections() {
    peerConnectionsRef.current.forEach((connection) => connection.close());
    peerConnectionsRef.current.clear();
    remoteStreamsRef.current.clear();
    setParticipants([]);
    setLocalStream((previous) => {
      previous?.getTracks().forEach((track) => track.stop());
      return null;
    });
    setIsMicEnabled(true);
    setIsCameraEnabled(true);
    setConnectionState("idle");
    setErrorMessage("");
  }

  function toggleMicrophone() {
    setLocalStream((previous) => {
      if (!previous) {
        return previous;
      }

      const nextEnabled = !previous.getAudioTracks().every((track) => track.enabled);
      previous.getAudioTracks().forEach((track) => {
        track.enabled = nextEnabled;
      });
      setIsMicEnabled(nextEnabled);
      return previous;
    });
  }

  function toggleCamera() {
    setLocalStream((previous) => {
      if (!previous) {
        return previous;
      }

      const nextEnabled = !previous.getVideoTracks().every((track) => track.enabled);
      previous.getVideoTracks().forEach((track) => {
        track.enabled = nextEnabled;
      });
      setIsCameraEnabled(nextEnabled);
      return previous;
    });
  }

  return {
    participants,
    localStream,
    localAudioTrack: localStream?.getAudioTracks()?.[0] || null,
    connectionState,
    errorMessage,
    isMicEnabled,
    isCameraEnabled,
    toggleMicrophone,
    toggleCamera,
    leaveRoom: teardownConnections,
  };
}
