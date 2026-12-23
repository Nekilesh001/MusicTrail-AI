import type { CurrentTrack } from "../types";

interface AudioPlayerProps {
  currentTrack: CurrentTrack | null;
  audioUrl: string | undefined;
}

export function AudioPlayer({ currentTrack, audioUrl }: AudioPlayerProps) {
  return (
    <footer className="player-bar">
      <div>
        {currentTrack ? (
          <>
            <strong>{currentTrack.title}</strong>{" "}
            <span className="muted">by {currentTrack.artist}</span>
          </>
        ) : (
          <span className="muted">Select a track to play</span>
        )}
      </div>
      <audio
        key={currentTrack?.track_id || "none"}
        controls
        autoPlay={Boolean(currentTrack)}
        src={audioUrl}
      />
    </footer>
  );
}
