import { useEffect, useRef } from "react";

export default function VideoTile({ label, stream, subtitle, muted = false }) {
  const videoRef = useRef(null);

  useEffect(() => {
    if (videoRef.current && stream) {
      videoRef.current.srcObject = stream;
    }
  }, [stream]);

  return (
    <article className="video-tile">
      <video ref={videoRef} autoPlay playsInline muted={muted} />

      <div className="tile-footer">
        <span className="participant-badge">{label}</span>
      </div>

      <div className="subtitle-overlay">
        <p>{subtitle?.translatedText || "Listening for live translation..."}</p>
        {subtitle?.originalText ? <span>{subtitle.originalText}</span> : null}
      </div>
    </article>
  );
}
