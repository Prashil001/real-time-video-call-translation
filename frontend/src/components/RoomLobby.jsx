const LANGUAGES = [
  { code: "en", label: "English" },
  { code: "fr", label: "French" },
  { code: "de", label: "German" },
  { code: "es", label: "Spanish" },
  { code: "hi", label: "Hindi" },
  { code: "mr", label: "Marathi" },
  { code: "ta", label: "Tamil" },
];

const SOURCE_LANGUAGES = [
  { code: "hi", label: "Hindi" },
  { code: "mr", label: "Marathi" },
  { code: "auto", label: "Auto detect" },
];

export default function RoomLobby({
  roomId,
  onRoomIdChange,
  displayName,
  onDisplayNameChange,
  sourceLanguage,
  onSourceLanguageChange,
  targetLanguage,
  onTargetLanguageChange,
  onJoin,
}) {
  const isJoinDisabled = !roomId.trim();

  return (
    <main className="lobby-shell">
      <section className="hero-panel">
        <p className="eyebrow">Real-time Subtitle Translation</p>
        <h1>Production-minded multilingual calling for the web.</h1>
        <p className="hero-copy">
          WebRTC handles the live room. FastAPI handles low-latency speech recognition and translation.
          Firebase handles identity and signaling.
        </p>
      </section>

      <section className="form-panel">
        <div className="panel-header">
          <h2>Join a room</h2>
          <p>Use the same room code on each client to create a shared call.</p>
        </div>

        <label>
          Room ID
          <input
            value={roomId}
            onChange={(event) => onRoomIdChange(event.target.value)}
            placeholder="team-sync-101"
          />
        </label>

        <label>
          Display name
          <input
            value={displayName}
            onChange={(event) => onDisplayNameChange(event.target.value)}
            placeholder="Aarav"
          />
        </label>

        <label>
          Speech language
          <select
            value={sourceLanguage}
            onChange={(event) => onSourceLanguageChange(event.target.value)}
          >
            {SOURCE_LANGUAGES.map((language) => (
              <option key={language.code} value={language.code}>
                {language.label}
              </option>
            ))}
          </select>
        </label>

        <label>
          Subtitle language
          <select
            value={targetLanguage}
            onChange={(event) => onTargetLanguageChange(event.target.value)}
          >
            {LANGUAGES.map((language) => (
              <option key={language.code} value={language.code}>
                {language.label}
              </option>
            ))}
          </select>
        </label>

        <button type="button" className="primary-button" disabled={isJoinDisabled} onClick={onJoin}>
          Enter Room
        </button>
      </section>
    </main>
  );
}
