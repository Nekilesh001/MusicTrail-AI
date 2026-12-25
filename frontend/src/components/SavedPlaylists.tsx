import { FolderOpen, Play } from "lucide-react";
import type { PlaylistDetail, SavedPlaylistSummary } from "../types";

interface SavedPlaylistsProps {
  rootPath: string;
  playlists: SavedPlaylistSummary[];
  openedPlaylist: PlaylistDetail | null;
  onOpenPlaylist: (name: string) => void;
  onOpenFolder: () => void;
  onPlayEntry: (entry: {
    track_id: string;
    title: string;
    artist: string;
  }) => void;
}

export function SavedPlaylists({
  rootPath,
  playlists,
  openedPlaylist,
  onOpenPlaylist,
  onOpenFolder,
  onPlayEntry,
}: SavedPlaylistsProps) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h3>Saved Playlists ({playlists.length})</h3>
        {rootPath && playlists.length > 0 && (
          <button type="button" onClick={onOpenFolder}>
            <FolderOpen size={14} />
            <span>Open Folder</span>
          </button>
        )}
      </div>
      <div className="card-body">
        {playlists.length === 0 ? (
          <span className="muted">
            No playlists saved under <code>Playlists/</code> yet.
          </span>
        ) : (
          playlists.map((pl) => (
            <div key={pl.name} className="list-item">
              <div>
                <div style={{ fontWeight: 500 }}>{pl.name}</div>
                <div className="muted">{pl.rel_path}</div>
              </div>
              <button type="button" onClick={() => onOpenPlaylist(pl.name)}>
                Open
              </button>
            </div>
          ))
        )}

        {openedPlaylist && (
          <div className="banner" data-testid="opened-playlist">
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
                      {entry.entry_path} {entry.exists ? "(OK)" : "(Missing)"}
                    </div>
                  </div>
                  {entry.exists && entry.track_id && (
                    <button
                      type="button"
                      onClick={() =>
                        onPlayEntry({
                          track_id: entry.track_id!,
                          title: entry.title,
                          artist: entry.artist,
                        })
                      }
                    >
                      <Play size={13} />
                      <span>Play</span>
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
