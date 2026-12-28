import { useState } from "react";
import { ChevronDown, ChevronRight, ListPlus, Loader2, Play, Tag } from "lucide-react";
import type { ScanSummary, StatusMessage, TrackItem } from "../types";

const MOOD_OPTIONS = [
  "Happy",
  "Sad",
  "Emotional",
  "Romantic",
  "Relaxing",
  "Energetic",
  "Melancholic",
  "Dreamy",
  "Dark",
  "Peaceful",
  "Nostalgic",
  "Intense",
  "Motivational",
  "Party",
  "Unknown",
];

const ACTIVITY_OPTIONS = [
  "Late Night Drive",
  "Workout",
  "Study",
  "Travel",
  "Sleep",
  "Relaxation",
  "Party",
  "Morning",
  "Focus",
];

function formatDuration(sec: number): string {
  const total = Math.max(0, Math.round(sec));
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

interface TrackTableProps {
  rootPath: string;
  scanning: boolean;
  tracks: TrackItem[];
  artists: string[];
  selectedArtist: string;
  selectedMood?: string;
  selectedActivity?: string;
  searchQuery: string;
  selectedIds: Set<string>;
  currentTrackId?: string;
  scanSummary: ScanSummary | null;
  statusMessage: StatusMessage | null;
  onArtistChange: (artist: string) => void;
  onMoodChange?: (mood: string) => void;
  onActivityChange?: (activity: string) => void;
  onSearchChange: (search: string) => void;
  onToggleTrack: (trackId: string) => void;
  onClearSelection: () => void;
  onOpenPlaylistModal: () => void;
  onPlayTrack: (track: TrackItem) => void;
  onEditTrackMoods?: (track: TrackItem, moods: string[]) => void;
}

export function TrackTable({
  rootPath,
  scanning,
  tracks,
  artists,
  selectedArtist,
  selectedMood = "",
  selectedActivity = "",
  searchQuery,
  selectedIds,
  currentTrackId,
  scanSummary,
  statusMessage,
  onArtistChange,
  onMoodChange,
  onActivityChange,
  onSearchChange,
  onToggleTrack,
  onClearSelection,
  onOpenPlaylistModal,
  onPlayTrack,
  onEditTrackMoods,
}: TrackTableProps) {
  const [reportExpanded, setReportExpanded] = useState(false);
  const [editingTrack, setEditingTrack] = useState<TrackItem | null>(null);
  const [draftMoods, setDraftMoods] = useState<string[]>([]);

  const hasNotices =
    scanSummary &&
    (scanSummary.unsupported_files.length > 0 ||
      scanSummary.corrupt_files.length > 0 ||
      scanSummary.permission_errors.length > 0 ||
      scanSummary.skipped_items.length > 0);

  return (
    <section className="panel">
      <div className="panel-header">
        <h3>Tracks ({tracks.length})</h3>
        <div className="button-row">
          <span className="muted">{selectedIds.size} selected</span>
          {selectedIds.size > 0 && (
            <>
              <button type="button" onClick={onClearSelection}>
                Clear Selection
              </button>
              <button
                type="button"
                className="primary"
                onClick={onOpenPlaylistModal}
              >
                <ListPlus size={15} />
                <span>Create Playlist ({selectedIds.size})</span>
              </button>
            </>
          )}
        </div>
      </div>

      <div className="filters-row">
        <select
          aria-label="Filter by artist"
          value={selectedArtist}
          onChange={(e) => onArtistChange(e.target.value)}
        >
          <option value="">All Artists</option>
          {artists.map((artist) => (
            <option key={artist} value={artist}>
              {artist}
            </option>
          ))}
        </select>
        {onMoodChange && (
          <select
            aria-label="Filter by mood"
            value={selectedMood}
            onChange={(e) => onMoodChange(e.target.value)}
          >
            <option value="">All Moods</option>
            {MOOD_OPTIONS.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        )}
        {onActivityChange && (
          <select
            aria-label="Filter by activity"
            value={selectedActivity}
            onChange={(e) => onActivityChange(e.target.value)}
          >
            <option value="">All Activities</option>
            {ACTIVITY_OPTIONS.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        )}
        <input
          type="text"
          placeholder="Search title, artist, album, or path..."
          value={searchQuery}
          onChange={(e) => onSearchChange(e.target.value)}
        />
      </div>

      {scanning && (
        <div className="banner" role="status" style={{ margin: "10px 16px 0" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Loader2 size={15} className="spin" />
            <span>Scanning music library (read-only)...</span>
          </div>
        </div>
      )}

      {statusMessage && (
        <div
          className={`banner ${statusMessage.kind}`}
          role="status"
          style={{ margin: "10px 16px 0" }}
        >
          {statusMessage.text}
        </div>
      )}

      {scanSummary && (
        <div
          className={`banner ${hasNotices ? "warning" : ""}`}
          style={{ margin: "10px 16px 0" }}
          data-testid="scan-summary"
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 10,
              flexWrap: "wrap",
            }}
          >
            <div>
              <strong>Scan Report:</strong> {scanSummary.total_files_discovered}{" "}
              total file(s) • {scanSummary.audio_files_discovered} audio •{" "}
              {scanSummary.tracks_indexed} indexed •{" "}
              {scanSummary.unsupported_files.length} unsupported •{" "}
              {scanSummary.corrupt_files.length} corrupt •{" "}
              {scanSummary.permission_errors.length} permission error(s) •{" "}
              {scanSummary.skipped_items.length} skipped
            </div>
            {hasNotices && (
              <button
                type="button"
                onClick={() => setReportExpanded((v) => !v)}
                aria-expanded={reportExpanded}
              >
                {reportExpanded ? (
                  <ChevronDown size={14} />
                ) : (
                  <ChevronRight size={14} />
                )}
                <span>{reportExpanded ? "Hide Details" : "View Details"}</span>
              </button>
            )}
          </div>

          {reportExpanded && hasNotices && (
            <div
              style={{
                marginTop: 10,
                display: "flex",
                flexDirection: "column",
                gap: 6,
                maxHeight: 160,
                overflowY: "auto",
              }}
            >
              {scanSummary.unsupported_files.map((f) => (
                <div key={`unsup-${f.rel_path}`} className="muted">
                  Unsupported codec ({f.ext}): <code>{f.rel_path}</code>
                </div>
              ))}
              {scanSummary.corrupt_files.map((f) => (
                <div key={`corrupt-${f.rel_path}`} className="muted">
                  Corrupted audio: <code>{f.rel_path}</code> — {f.error}
                </div>
              ))}
              {scanSummary.permission_errors.map((f) => (
                <div key={`perm-${f.path}`} className="muted">
                  Permission error: <code>{f.path}</code> — {f.reason}
                </div>
              ))}
              {scanSummary.skipped_items.map((f, idx) => (
                <div key={`skip-${f.path}-${idx}`} className="muted">
                  Skipped ({f.reason}): <code>{f.path}</code>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th style={{ width: 42 }}>Pick</th>
              <th>Title</th>
              <th>Artist</th>
              <th>Album</th>
              <th>Format</th>
              <th>Time</th>
              <th style={{ width: 76 }}>Play</th>
            </tr>
          </thead>
          <tbody>
            {tracks.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  {rootPath
                    ? "No matching tracks found."
                    : "Choose a music folder to scan MP3, FLAC, WAV, OGG, and OPUS files."}
                </td>
              </tr>
            ) : (
              tracks.map((track) => (
                <tr
                  key={track.track_id}
                  className={
                    currentTrackId === track.track_id ? "playing-row" : ""
                  }
                >
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`Select ${track.title}`}
                      checked={selectedIds.has(track.track_id)}
                      onChange={() => onToggleTrack(track.track_id)}
                    />
                  </td>
                  <td>
                    <div>{track.title}</div>
                    {track.moods && track.moods.length > 0 && (
                      <div className="mood-chips" style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                        {track.moods.slice(0, 3).map((m) => (
                          <span key={m.mood} className="status-pill" style={{ fontSize: 10, padding: "1px 6px" }}>
                            {m.mood}
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td>{track.artist}</td>
                  <td>{track.album}</td>
                  <td>{track.fmt.toUpperCase()}</td>
                  <td>{formatDuration(track.duration_sec)}</td>
                  <td>
                    <div style={{ display: "flex", gap: 4 }}>
                      <button
                        type="button"
                        aria-label={`Play ${track.title}`}
                        onClick={() => onPlayTrack(track)}
                      >
                        <Play size={13} />
                      </button>
                      {onEditTrackMoods && (
                        <button
                          type="button"
                          aria-label={`Edit moods for ${track.title}`}
                          title="Edit mood tags"
                          onClick={() => {
                            setEditingTrack(track);
                            setDraftMoods((track.moods || []).map((m) => m.mood));
                          }}
                        >
                          <Tag size={13} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {editingTrack && onEditTrackMoods && (
        <div className="modal-backdrop" role="dialog" aria-label="Edit Track Moods">
          <div className="modal-dialog" style={{ maxWidth: 460 }}>
            <div className="modal-header">
              <h3>Edit Moods: {editingTrack.title}</h3>
            </div>
            <div className="modal-body" style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              {MOOD_OPTIONS.filter((m) => m !== "Unknown").map((m) => {
                const active = draftMoods.includes(m);
                return (
                  <button
                    key={m}
                    type="button"
                    className={active ? "primary" : ""}
                    onClick={() =>
                      setDraftMoods((prev) =>
                        prev.includes(m) ? prev.filter((x) => x !== m) : [...prev, m]
                      )
                    }
                  >
                    {m}
                  </button>
                );
              })}
            </div>
            <div className="modal-footer">
              <button type="button" onClick={() => setEditingTrack(null)}>
                Cancel
              </button>
              <button
                type="button"
                className="primary"
                onClick={() => {
                  onEditTrackMoods(editingTrack, draftMoods);
                  setEditingTrack(null);
                }}
              >
                Save Moods
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
