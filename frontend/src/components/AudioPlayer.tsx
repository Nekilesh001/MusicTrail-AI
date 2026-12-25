import { useEffect, useRef, useState } from "react";
import {
  Pause,
  Play,
  Repeat,
  Repeat1,
  Shuffle,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
} from "lucide-react";
import type { CurrentTrack } from "../types";

function formatClock(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return "0:00";
  const total = Math.floor(sec);
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

export type RepeatMode = "off" | "all" | "one";

interface AudioPlayerProps {
  currentTrack: CurrentTrack | null;
  audioUrl: string | undefined;
  hasPrev: boolean;
  hasNext: boolean;
  shuffle: boolean;
  repeatMode: RepeatMode;
  onPrev: () => void;
  onNext: () => void;
  onEnded: () => void;
  onToggleShuffle: () => void;
  onCycleRepeat: () => void;
}

export function AudioPlayer({
  currentTrack,
  audioUrl,
  hasPrev,
  hasNext,
  shuffle,
  repeatMode,
  onPrev,
  onNext,
  onEnded,
  onToggleShuffle,
  onCycleRepeat,
}: AudioPlayerProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(0.85);
  const [muted, setMuted] = useState(false);
  const [isSeeking, setIsSeeking] = useState(false);

  useEffect(() => {
    setCurrentTime(0);
    setDuration(0);
    setIsPlaying(false);
  }, [currentTrack?.track_id]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.volume = volume;
    audio.muted = muted;
  }, [volume, muted]);

  const togglePlayPause = () => {
    const audio = audioRef.current;
    if (!audio || !currentTrack) return;
    if (audio.paused) {
      void audio.play();
    } else {
      audio.pause();
    }
  };

  const commitSeek = (nextSec: number) => {
    const audio = audioRef.current;
    if (!audio || !currentTrack) return;
    const clamped = Math.max(0, Math.min(nextSec, duration || audio.duration || 0));
    audio.currentTime = clamped;
    setCurrentTime(clamped);
  };

  return (
    <footer className="player-bar" data-testid="audio-player">
      <audio
        ref={audioRef}
        key={currentTrack?.track_id || "none"}
        preload="metadata"
        autoPlay={Boolean(currentTrack)}
        src={audioUrl}
        onLoadedMetadata={(e) => {
          const el = e.currentTarget;
          if (Number.isFinite(el.duration)) setDuration(el.duration);
        }}
        onDurationChange={(e) => {
          const el = e.currentTarget;
          if (Number.isFinite(el.duration)) setDuration(el.duration);
        }}
        onTimeUpdate={(e) => {
          if (!isSeeking) {
            setCurrentTime(e.currentTarget.currentTime);
          }
        }}
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onEnded={() => {
          if (repeatMode === "one" && audioRef.current) {
            audioRef.current.currentTime = 0;
            void audioRef.current.play();
          } else {
            onEnded();
          }
        }}
      />

      <div className="player-meta">
        {currentTrack ? (
          <>
            <strong title={currentTrack.title}>{currentTrack.title}</strong>
            <span className="muted">{currentTrack.artist}</span>
          </>
        ) : (
          <span className="muted">Select a track to play</span>
        )}
      </div>

      <div className="player-center">
        <div className="player-controls">
          <button
            type="button"
            className={`icon-btn ${shuffle ? "active-toggle" : ""}`}
            aria-label="Toggle Shuffle"
            onClick={onToggleShuffle}
          >
            <Shuffle size={15} />
          </button>
          <button
            type="button"
            className="icon-btn"
            aria-label="Previous Track"
            disabled={!currentTrack || !hasPrev}
            onClick={onPrev}
          >
            <SkipBack size={16} />
          </button>
          <button
            type="button"
            className="primary icon-btn"
            aria-label={isPlaying ? "Pause" : "Play"}
            disabled={!currentTrack}
            onClick={togglePlayPause}
            style={{ width: 34, height: 34 }}
          >
            {isPlaying ? <Pause size={16} /> : <Play size={16} />}
          </button>
          <button
            type="button"
            className="icon-btn"
            aria-label="Next Track"
            disabled={!currentTrack || !hasNext}
            onClick={onNext}
          >
            <SkipForward size={16} />
          </button>
          <button
            type="button"
            className={`icon-btn ${repeatMode !== "off" ? "active-toggle" : ""}`}
            aria-label={`Repeat: ${repeatMode}`}
            onClick={onCycleRepeat}
          >
            {repeatMode === "one" ? <Repeat1 size={15} /> : <Repeat size={15} />}
          </button>
        </div>

        <div className="player-seek-row">
          <span className="muted" data-testid="player-elapsed">
            {formatClock(currentTime)}
          </span>
          <input
            type="range"
            aria-label="Seek audio position"
            className="seek-slider"
            min={0}
            max={duration > 0 ? duration : 100}
            step={0.05}
            disabled={!currentTrack || duration <= 0}
            value={duration > 0 ? Math.min(currentTime, duration) : 0}
            onMouseDown={() => setIsSeeking(true)}
            onTouchStart={() => setIsSeeking(true)}
            onChange={(e) => {
              const nextVal = Number(e.target.value);
              setCurrentTime(nextVal);
              commitSeek(nextVal);
            }}
            onMouseUp={() => setIsSeeking(false)}
            onTouchEnd={() => setIsSeeking(false)}
          />
          <span className="muted" data-testid="player-duration">
            {formatClock(duration)}
          </span>
        </div>
      </div>

      <div className="player-volume">
        <button
          type="button"
          className="icon-btn"
          aria-label={muted ? "Unmute" : "Mute"}
          onClick={() => setMuted((m) => !m)}
        >
          {muted || volume === 0 ? <VolumeX size={16} /> : <Volume2 size={16} />}
        </button>
        <input
          type="range"
          aria-label="Volume"
          className="volume-slider"
          min={0}
          max={1}
          step={0.01}
          value={muted ? 0 : volume}
          onChange={(e) => {
            const v = Number(e.target.value);
            setVolume(v);
            if (v > 0 && muted) setMuted(false);
          }}
        />
      </div>
    </footer>
  );
}
