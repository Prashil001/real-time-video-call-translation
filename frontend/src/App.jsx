import { useMemo, useState } from "react";

import AuthGate from "./components/AuthGate";
import CallLayout from "./components/CallLayout";
import RoomLobby from "./components/RoomLobby";
import { useAuth } from "./context/AuthContext";
import { useCallRoom } from "./hooks/useCallRoom";
import { useRealtimeSubtitles } from "./hooks/useRealtimeSubtitles";

const DEFAULT_LANGUAGE = "en";

export default function App() {
  const { user, loading } = useAuth();
  const [roomId, setRoomId] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [targetLanguage, setTargetLanguage] = useState(DEFAULT_LANGUAGE);
  const [joinedRoomId, setJoinedRoomId] = useState("");

  const activeProfile = useMemo(
    () => ({
      roomId: joinedRoomId,
      displayName: displayName || user?.displayName || "Guest",
      targetLanguage,
    }),
    [displayName, joinedRoomId, targetLanguage, user?.displayName],
  );

  const call = useCallRoom({
    roomId: activeProfile.roomId,
    user,
    displayName: activeProfile.displayName,
  });

  const subtitles = useRealtimeSubtitles({
    roomId: activeProfile.roomId,
    user,
    displayName: activeProfile.displayName,
    targetLanguage: activeProfile.targetLanguage,
    localAudioTrack: call.localAudioTrack,
  });

  if (loading) {
    return <div className="screen-center">Loading...</div>;
  }

  if (!user) {
    return <AuthGate />;
  }

  if (!joinedRoomId) {
    return (
      <RoomLobby
        roomId={roomId}
        onRoomIdChange={setRoomId}
        displayName={displayName}
        onDisplayNameChange={setDisplayName}
        targetLanguage={targetLanguage}
        onTargetLanguageChange={setTargetLanguage}
        onJoin={() => setJoinedRoomId(roomId.trim())}
      />
    );
  }

  return (
    <CallLayout
      currentUser={user}
      participants={call.participants}
      localStream={call.localStream}
      localSubtitle={subtitles.subtitlesBySpeaker[user.uid]}
      subtitleMap={subtitles.subtitlesBySpeaker}
      roomId={joinedRoomId}
      displayName={activeProfile.displayName}
      targetLanguage={activeProfile.targetLanguage}
      connectionState={call.connectionState}
      errorMessage={call.errorMessage}
      onLeave={() => {
        subtitles.disconnect();
        call.leaveRoom();
        setJoinedRoomId("");
      }}
    />
  );
}
