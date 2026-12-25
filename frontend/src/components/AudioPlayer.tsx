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
import type { CurrentTrack, PlaybackCommand } from "../types";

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
  pendingPlaybackCommand: PlaybackCommand | null;
  hasPrev: boolean;
  hasNext: boolean;
  shuffle: boolean;
  repeatMode: RepeatMode;
  onPrev: () => void;
  onNext: () => void;
  onEnded: () => void;
  onToggleShuffle: () => void;
  onCycleRepeat: () => void;
  onPlaybackAck: (ack: {
    requestId: string;
    status: "playing" | "paused" | "failed";
    track?: CurrentTrack | null;
    error?: string;
  }) => void;
}

export function AudioPlayer({
  currentTrack,
  audioUrl,
  pendingPlaybackCommand,
  hasPrev,
  hasNext,
  shuffle,
  repeatMode,
  onPrev,
  onNext,
  onEnded,
  onToggleShuffle,
  onCycleRepeat,
  onPlaybackAck,
}: AudioPlayerProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const activeReqIdRef = useRef<string | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(0.85);
  const [muted, setMuted] = useState(false);
  const [isSeeking, setIsSeeking] = useState(false);
  const [playbackError, setPlaybackError] = useState<string | null>(null);

  useEffect(() => {
    setCurrentTime(0);
    setDuration(0);
    setIsPlaying(false);
    setPlaybackError(null);
  }, [currentTrack?.track_id]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.volume = volume;
    audio.muted = muted;
  }, [volume, muted]);

  // Execute agent-dispatched playback commands with explicit promise & event verification
  useEffect(() => {
    if (!pendingPlaybackCommand) return;
    const { request_id: reqId, action, track } = pendingPlaybackCommand;
    activeReqIdRef.current = reqId;
    const audio = audioRef.current;

    if (!audio) {
      onPlaybackAck({
        requestId: reqId,
        status: "failed",
        track,
        error: "Audio player element is not mounted.",
      });
      return;
    }

    if (action === "pause") {
      audio.pause();
      setIsPlaying(false);
      onPlaybackAck({ requestId: reqId, status: "paused", track: currentTrack });
      return;
    }

    if (!currentTrack && !audioUrl) {
      onPlaybackAck({
        requestId: reqId,
        status: "failed",
        track,
        error: "No track is loaded to play or resume.",
      });
      return;
    }

    let settled = false;
    const finish = (
      status: "playing" | "failed",
      errMsg?: string
    ) => {
      if (settled || activeReqIdRef.current !== reqId) return;
      settled = true;
      clearTimeout(timer);
      audio.removeEventListener("error", onMediaError);
      if (status === "failed") {
        setPlaybackError(errMsg || "Playback failed.");
      } else {
        setPlaybackError(null);
      }
      onPlaybackAck({
        requestId: reqId,
        status,
        track: currentTrack ?? track,
        error: errMsg,
      });
    };

    const onMediaError = () => {
      const code = audio.error?.code;
      const msg =
        code === 4
          ? "Unsupported or unreadable audio format."
          : "Audio media failed to load.";
      finish("failed", msg);
    };

    const timer = setTimeout(() => {
      if (!audio.paused) {
        finish("playing");
      } else {
        finish("failed", "Timed out waiting for audio playback to start.");
      }
    }, 4000);

    audio.addEventListener("error", onMediaError);

    if (action === "play" && audio.readyState >= 1) {
      audio.currentTime = 0;
    }

    const playPromise = audio.play();
    if (playPromise && typeof playPromise.then === "function") {
      playPromise
        .then(() => {
          if (!audio.paused) {
            finish("playing");
          } else {
            finish("failed", "Audio element remained paused after play().");
          }
        })
        .catch((err: unknown) => {
          const msg =
            err instanceof Error
              ? err.name === "NotAllowedError"
                ? "Autoplay was blocked by the browser. Click Play manually."
                : err.message
              : "Playback was rejected.";
          finish("failed", msg);
        });
    } else if (!audio.paused) {
      finish("playing");
    }

    return () => {
      clearTimeout(timer);
      audio.removeEventListener("error", onMediaError);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingPlaybackCommand?.request_id, audioUrl]);

  const togglePlayPause = () => {
    const audio = audioRef.current;
    if (!audio || !currentTrack) return;
    setPlaybackError(null);
    if (audio.paused) {
      void audio.play().catch((err: unknown) => {
        setPlaybackError(
          err instanceof Error ? err.message : "Failed to start playback."
        );
      });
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
        autoPlay={Boolean(currentTrack) && !pendingPlaybackCommand}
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
        onPlay={() => {
          setIsPlaying(true);
          setPlaybackError(null);
        }}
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
            <span className="muted">
              {playbackError ? (
                <span style={{ color: "#fca5a5" }}>{playbackError}</span>
              ) : (
                currentTrack.artist
              )}
            </span>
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
