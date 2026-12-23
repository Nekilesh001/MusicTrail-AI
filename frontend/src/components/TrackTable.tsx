import type { ScanSummary, StatusMessage, TrackItem } from "../types";

function formatDuration(sec: number): string {
  const total = Math.max(0, Math.round(sec));
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

interface TrackTableProps {
  rootPath: string;
  tracks: TrackItem[];
  artists: string[];
  selectedArtist: string;
  searchQuery: string;
  selectedIds: Set<string>;
  targetCount: number;
  scanSummary: ScanSummary | null;
  statusMessage: StatusMessage | null;
  onArtistChange: (artist: string) => void;
  onSearchChange: (search: string) => void;
  onSelectTopFiltered: () => void;
  onToggleTrack: (trackId: string) => void;
  onPlayTrack: (track: TrackItem) => void;
}

export function TrackTable({
  rootPath,
  tracks,
  artists,
  selectedArtist,
  searchQuery,
  selectedIds,
  targetCount,
  scanSummary,
  statusMessage,
  onArtistChange,
  onSearchChange,
  onSelectTopFiltered,
  onToggleTrack,
  onPlayTrack,
}: TrackTableProps) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Local Library ({tracks.length} tracks)</h2>
        <span className="muted">{selectedIds.size} selected</span>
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
        <input
          type="text"
          placeholder="Search title, artist, album, or path..."
          value={searchQuery}
          onChange={(e) => onSearchChange(e.target.value)}
        />
        <button onClick={onSelectTopFiltered} disabled={tracks.length === 0}>
          Select First {targetCount}
        </button>
      </div>

      {statusMessage && (
        <div className={`banner ${statusMessage.kind}`} role="status">
          {statusMessage.text}
        </div>
      )}

      {scanSummary &&
        (scanSummary.unsupported_files.length > 0 ||
          scanSummary.corrupt_files.length > 0 ||
          scanSummary.skipped_items.length > 0) && (
          <div className="banner warning">
            Scan notices: {scanSummary.unsupported_files.length} unsupported
            format(s), {scanSummary.corrupt_files.length} corrupt file(s),{" "}
            {scanSummary.skipped_items.length} skipped item(s).
            {scanSummary.unsupported_files.length > 0 && (
              <div className="muted">
                Unsupported:{" "}
                {scanSummary.unsupported_files
                  .slice(0, 5)
                  .map((f) => `${f.rel_path} (${f.ext})`)
                  .join(", ")}
              </div>
            )}
          </div>
        )}

      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th style={{ width: 36 }}>Pick</th>
              <th>Title</th>
              <th>Artist</th>
              <th>Album</th>
              <th>Fmt</th>
              <th>Time</th>
              <th style={{ width: 70 }}>Play</th>
            </tr>
          </thead>
          <tbody>
            {tracks.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  {rootPath
                    ? "No matching tracks found."
                    : "Choose a music folder to scan MP3, FLAC, and WAV files."}
                </td>
              </tr>
            ) : (
              tracks.map((track) => (
                <tr key={track.track_id}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`Select ${track.title}`}
                      checked={selectedIds.has(track.track_id)}
                      onChange={() => onToggleTrack(track.track_id)}
                    />
                  </td>
                  <td>{track.title}</td>
                  <td>{track.artist}</td>
                  <td>{track.album}</td>
                  <td>{track.fmt.toUpperCase()}</td>
                  <td>{formatDuration(track.duration_sec)}</td>
                  <td>
                    <button onClick={() => onPlayTrack(track)}>Play</button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
