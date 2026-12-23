import { useEffect, useMemo, useState } from "react";
import type {
  PlaylistDetail,
  PlaylistPreview,
  SavedPlaylistSummary,
  ScanSummary,
  TrackItem,
} from "./types";

function formatDuration(sec: number): string {
  const total = Math.max(0, Math.round(sec));
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

export function App() {
  const [backendReady, setBackendReady] = useState(false);
  const [backendError, setBackendError] = useState<string | null>(null);

  const [rootPath, setRootPath] = useState<string>(() => {
    return localStorage.getItem("musictrail:lastRootPath") || "";
  });
  const [scanning, setScanning] = useState(false);
  const [scanSummary, setScanSummary] = useState<ScanSummary | null>(null);
  const [tracks, setTracks] = useState<TrackItem[]>([]);
  const [artists, setArtists] = useState<string[]>([]);
  const [selectedArtist, setSelectedArtist] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [playlistName, setPlaylistName] = useState<string>("Night Drive");
  const [targetCount, setTargetCount] = useState<number>(5);
  const [preview, setPreview] = useState<PlaylistPreview | null>(null);

  const [savedPlaylists, setSavedPlaylists] = useState<SavedPlaylistSummary[]>([]);
  const [openedPlaylist, setOpenedPlaylist] = useState<PlaylistDetail | null>(null);

  const [currentTrack, setCurrentTrack] = useState<{
    track_id: string;
    title: string;
    artist: string;
  } | null>(null);

  const [statusMessage, setStatusMessage] = useState<{
    kind: "success" | "warning" | "error";
    text: string;
  } | null>(null);

  // Poll backend readiness on startup
  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        const status = await window.musictrail.getBackendStatus();
        if (!active) return;
        setBackendReady(status.ready);
        setBackendError(status.error);
      } catch (err) {
        if (!active) return;
        setBackendError(err instanceof Error ? err.message : String(err));
      }
    };
    void check();
    const timer = setInterval(() => {
      if (!backendReady) {
        void check();
      }
    }, 600);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [backendReady]);

  const loadLibraryData = async (
    targetRoot: string,
    artistFilter = selectedArtist,
    search = searchQuery
  ) => {
    const [tracksRes, playlistsRes] = await Promise.all([
      window.musictrail.getTracks({
        rootPath: targetRoot,
        artist: artistFilter || undefined,
        search: search || undefined,
      }),
      window.musictrail.getPlaylists(targetRoot),
    ]);
    setTracks(tracksRes.tracks);
    setArtists(tracksRes.artists);
    setSavedPlaylists(playlistsRes.playlists);
  };

  // Automatically reload library on startup if rootPath was persisted
  useEffect(() => {
    if (backendReady && rootPath) {
      void loadLibraryData(rootPath).catch(() => {
        // Library might need initial scan
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backendReady]);

  useEffect(() => {
    if (!backendReady || !rootPath) return;
    void window.musictrail
      .getTracks({
        rootPath,
        artist: selectedArtist || undefined,
        search: searchQuery || undefined,
      })
      .then((res) => {
        setTracks(res.tracks);
        setArtists(res.artists);
      })
      .catch(() => {
        // Ignore if not scanned yet
      });
  }, [backendReady, rootPath, selectedArtist, searchQuery]);

  const handlePickFolder = async () => {
    const chosen = await window.musictrail.pickFolder();
    if (!chosen) return;
    setRootPath(chosen);
    localStorage.setItem("musictrail:lastRootPath", chosen);
    setSelectedIds(new Set());
    setPreview(null);
    setOpenedPlaylist(null);
    await handleScan(chosen);
  };

  const handleScan = async (targetRoot = rootPath) => {
    if (!targetRoot) return;
    setScanning(true);
    setStatusMessage(null);
    try {
      const summary = await window.musictrail.scanLibrary(targetRoot);
      setScanSummary(summary);
      await loadLibraryData(targetRoot, "", "");
      setSelectedArtist("");
      setSearchQuery("");
      setStatusMessage({
        kind: "success",
        text: `Indexed ${summary.tracks_indexed} track(s) in ${summary.duration_ms} ms.`,
      });
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Scan failed.",
      });
    } finally {
      setScanning(false);
    }
  };

  const toggleTrackSelection = (trackId: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(trackId)) {
        next.delete(trackId);
      } else {
        next.add(trackId);
      }
      return next;
    });
  };

  const handleSelectTopFiltered = () => {
    const next = new Set<string>();
    for (const track of tracks.slice(0, Math.max(1, targetCount))) {
      next.add(track.track_id);
    }
    setSelectedIds(next);
  };

  const handlePreviewPlaylist = async () => {
    if (!rootPath) return;
    setStatusMessage(null);
    try {
      const res = await window.musictrail.previewPlaylist({
        rootPath,
        name: playlistName,
        trackIds: Array.from(selectedIds),
        targetCount,
      });
      setPreview(res);
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Preview failed.",
      });
    }
  };

  const handleRejectPreview = () => {
    setPreview(null);
    setStatusMessage({
      kind: "warning",
      text: "Preview rejected. No playlist files were written to disk.",
    });
  };

  const handleApprovePlaylist = async () => {
    if (!rootPath || !preview || preview.tracks.length === 0) return;
    try {
      const res = await window.musictrail.createPlaylist({
        rootPath,
        name: preview.name,
        trackIds: preview.tracks.map((t) => t.track_id),
        approved: true,
      });
      setPreview(null);
      setStatusMessage({
        kind: "success",
        text: `Saved ${res.playlist.rel_path} with ${res.track_count} track(s).`,
      });
      const playlistsRes = await window.musictrail.getPlaylists(rootPath);
      setSavedPlaylists(playlistsRes.playlists);
      const detail = await window.musictrail.getPlaylistEntries({
        rootPath,
        name: res.playlist.name,
      });
      setOpenedPlaylist(detail);
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to save playlist.",
      });
    }
  };

  const handleOpenPlaylist = async (name: string) => {
    if (!rootPath) return;
    try {
      const detail = await window.musictrail.getPlaylistEntries({
        rootPath,
        name,
      });
      setOpenedPlaylist(detail);
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to open playlist.",
      });
    }
  };

  const selectedCount = useMemo(() => selectedIds.size, [selectedIds]);

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <h1>MusicTrail AI</h1>
          <p>{rootPath ? `Library: ${rootPath}` : "No music folder selected"}</p>
        </div>
        <div className="topbar-actions">
          <span
            className={`status-pill ${
              backendReady ? "ready" : backendError ? "error" : ""
            }`}
          >
            {backendReady
              ? "Backend Ready"
              : backendError
              ? `Backend Error: ${backendError}`
              : "Starting Backend..."}
          </span>
          <button onClick={handlePickFolder} disabled={!backendReady || scanning}>
            Select Music Folder
          </button>
          <button
            onClick={() => void handleScan()}
            disabled={!backendReady || !rootPath || scanning}
          >
            {scanning ? "Scanning..." : "Rescan"}
          </button>
        </div>
      </header>

      <main className="main-grid">
        <section className="panel">
          <div className="panel-header">
            <h2>Local Library ({tracks.length} tracks)</h2>
            <span className="muted">{selectedCount} selected</span>
          </div>

          <div className="filters-row">
            <select
              aria-label="Filter by artist"
              value={selectedArtist}
              onChange={(e) => setSelectedArtist(e.target.value)}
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
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <button onClick={handleSelectTopFiltered} disabled={tracks.length === 0}>
              Select First {targetCount}
            </button>
          </div>

          {statusMessage && (
            <div className={`banner ${statusMessage.kind}`}>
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
                          checked={selectedIds.has(track.track_id)}
                          onChange={() => toggleTrackSelection(track.track_id)}
                        />
                      </td>
                      <td>{track.title}</td>
                      <td>{track.artist}</td>
                      <td>{track.album}</td>
                      <td>{track.fmt.toUpperCase()}</td>
                      <td>{formatDuration(track.duration_sec)}</td>
                      <td>
                        <button
                          onClick={() =>
                            setCurrentTrack({
                              track_id: track.track_id,
                              title: track.title,
                              artist: track.artist,
                            })
                          }
                        >
                          Play
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        <aside className="sidebar-stack">
          <section className="panel">
            <div className="panel-header">
              <h2>Playlist Builder</h2>
            </div>
            <div className="card-body">
              <label className="field-row">
                Playlist Name
                <input
                  type="text"
                  value={playlistName}
                  onChange={(e) => setPlaylistName(e.target.value)}
                />
              </label>
              <label className="field-row">
                Target Track Count
                <input
                  type="number"
                  min={1}
                  max={500}
                  value={targetCount}
                  onChange={(e) => setTargetCount(Number(e.target.value) || 1)}
                />
              </label>
              <button
                className="primary"
                disabled={!rootPath || !playlistName.trim()}
                onClick={handlePreviewPlaylist}
              >
                Preview Playlist ({selectedCount} selected)
              </button>

              {preview && (
                <div className="banner">
                  <strong>Preview: {preview.target_rel_path}</strong>
                  <div className="muted">
                    Matched {preview.matched_count} of {preview.requested_count}{" "}
                    requested track(s).
                  </div>

                  {preview.shortfall > 0 && (
                    <div className="banner warning" style={{ margin: "8px 0" }}>
                      Shortfall: {preview.shortfall} fewer track(s) than
                      requested. Options:
                      <ul style={{ margin: "4px 0 0 18px", padding: 0 }}>
                        {preview.options.map((opt) => (
                          <li key={opt}>{opt}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 4,
                      margin: "8px 0",
                    }}
                  >
                    {preview.tracks.map((t, idx) => (
                      <div key={t.track_id} className="muted">
                        {idx + 1}. {t.artist} — {t.title}
                      </div>
                    ))}
                  </div>

                  <div className="button-row">
                    <button
                      className="primary"
                      disabled={preview.tracks.length === 0}
                      onClick={handleApprovePlaylist}
                    >
                      Approve & Write .m3u8
                    </button>
                    <button className="danger" onClick={handleRejectPreview}>
                      Reject
                    </button>
                  </div>
                </div>
              )}
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>Saved Playlists ({savedPlaylists.length})</h2>
            </div>
            <div className="card-body">
              {savedPlaylists.length === 0 ? (
                <span className="muted">No playlists saved under Playlists/.</span>
              ) : (
                savedPlaylists.map((pl) => (
                  <div key={pl.name} className="list-item">
                    <div>
                      <div>{pl.name}</div>
                      <div className="muted">{pl.rel_path}</div>
                    </div>
                    <button onClick={() => void handleOpenPlaylist(pl.name)}>
                      Open
                    </button>
                  </div>
                ))
              )}

              {openedPlaylist && (
                <div className="banner">
                  <strong>
                    {openedPlaylist.name} ({openedPlaylist.valid_entries}/
                    {openedPlaylist.total_entries} valid)
                  </strong>
                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 6,
                      marginTop: 8,
                    }}
                  >
                    {openedPlaylist.entries.map((entry, idx) => (
                      <div key={`${entry.entry_path}-${idx}`} className="list-item">
                        <div>
                          <div>
                            {entry.artist} — {entry.title}
                          </div>
                          <div className="muted">
                            {entry.entry_path}{" "}
                            {entry.exists ? "(OK)" : "(Missing)"}
                          </div>
                        </div>
                        {entry.exists && entry.track_id && (
                          <button
                            onClick={() =>
                              setCurrentTrack({
                                track_id: entry.track_id!,
                                title: entry.title,
                                artist: entry.artist,
                              })
                            }
                          >
                            Play
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </section>
        </aside>
      </main>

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
          src={
            currentTrack
              ? window.musictrail.getTrackAudioUrl(currentTrack.track_id)
              : undefined
          }
        />
      </footer>
    </div>
  );
}
