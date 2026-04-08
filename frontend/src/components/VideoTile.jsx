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

  return (
    <article className="video-tile">
      <video ref={videoRef} autoPlay playsInline muted={muted} />

      <div className="tile-footer">
        <span className="participant-badge">{label}</span>
      </div>

      <div className="subtitle-overlay">
        <p>{subtitle?.translatedText || "Listening for live translation..."}</p>
        {delayMs !== null ? (
          <small>
            Delay: {delayMs} ms
            {subtitle?.processingMs ? ` | Processing: ${subtitle.processingMs} ms` : ""}
          </small>
        ) : null}
        {subtitle?.originalText ? <span>{subtitle.originalText}</span> : null}
      </div>
    </article>
  );
}
