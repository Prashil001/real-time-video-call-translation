import VideoTile from "./VideoTile";

export default function CallLayout({
  currentUser,
  participants,
  localStream,
  localSubtitle,
  subtitleMap,
  roomId,
  displayName,
  sourceLanguage,
  targetLanguage,
  connectionState,
  errorMessage,
  isMicEnabled,
  isCameraEnabled,
  onToggleMicrophone,
  onToggleCamera,
  onLeave,
}) {
  return (
    <main className="call-shell">
      <header className="call-header">
        <div>
          <p className="eyebrow">Room</p>
          <h1>{roomId}</h1>
        </div>

        <div className="call-meta">
          <span>{displayName}</span>
          <span>Speech: {sourceLanguage.toUpperCase()}</span>
          <span>Subtitles: {targetLanguage.toUpperCase()}</span>
          <span>Status: {connectionState}</span>
          <button type="button" className="secondary-button" onClick={onToggleMicrophone}>
            {isMicEnabled ? "Mic On" : "Mic Off"}
          </button>
          <button type="button" className="secondary-button" onClick={onToggleCamera}>
            {isCameraEnabled ? "Camera On" : "Camera Off"}
          </button>
          <button type="button" className="secondary-button" onClick={onLeave}>
            Leave
          </button>
        </div>
      </header>

      {errorMessage ? <div className="error-banner">{errorMessage}</div> : null}

      <section className="video-grid">
        <VideoTile
          key={currentUser.uid}
          label={`${displayName} (You)`}
          stream={localStream}
          subtitle={localSubtitle}
          muted
        />

        {participants.map((participant) => (
          <VideoTile
            key={participant.id}
            label={participant.displayName || participant.id}
            stream={participant.stream}
            subtitle={subtitleMap[participant.id]}
          />
        ))}
      </section>
    </main>
  );
}
