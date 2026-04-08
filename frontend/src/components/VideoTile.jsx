import { useEffect, useState, useRef } from "react";

export default function VideoTile({ label, stream, subtitle, muted = false }) {
  const videoRef = useRef(null);
  const [nowMs, setNowMs] = useState(Date.now());

  useEffect(() => {
    if (videoRef.current && stream) {
      videoRef.current.srcObject = stream;
    }
  }, [stream]);

  useEffect(() => {
    const id = window.setInterval(() => {
      setNowMs(Date.now());
    }, 250);

    return () => window.clearInterval(id);
  }, []);

  const delayMs = subtitle?.emittedAtMs ? Math.max(0, nowMs - subtitle.emittedAtMs) : null;
  const sourceLanguage = subtitle?.sourceLanguage?.toUpperCase?.() || "SRC";
  const targetLanguage = subtitle?.targetLanguage?.toUpperCase?.() || "TGT";

  return (
    <article className="video-tile">
      <video ref={videoRef} autoPlay playsInline muted={muted} />

      <div className="tile-footer">
        <span className="participant-badge">{label}</span>
      </div>

      <div className="subtitle-overlay">
        <p>{subtitle?.translatedText || subtitle?.originalText || "Listening for live translation..."}</p>
        {subtitle?.originalText ? (
          <span>
            STT ({sourceLanguage}): {subtitle.originalText}
          </span>
        ) : null}
        {subtitle?.translatedText ? (
          <span>
            Translation ({targetLanguage}): {subtitle.translatedText}
          </span>
        ) : null}
        {delayMs !== null ? (
          <small>
            Delay: {delayMs} ms
            {subtitle?.processingMs ? ` | Processing: ${subtitle.processingMs} ms` : ""}
          </small>
        ) : null}
        {subtitle?.translationError ? <small>{subtitle.translationError}</small> : null}
      </div>
    </article>
  );
}
