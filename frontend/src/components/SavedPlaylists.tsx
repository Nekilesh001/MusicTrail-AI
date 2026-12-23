import type { PlaylistDetail, SavedPlaylistSummary } from "../types";

interface SavedPlaylistsProps {
  playlists: SavedPlaylistSummary[];
  openedPlaylist: PlaylistDetail | null;
  onOpenPlaylist: (name: string) => void;
  onPlayEntry: (entry: {
    track_id: string;
    title: string;
    artist: string;
  }) => void;
}

export function SavedPlaylists({
  playlists,
  openedPlaylist,
  onOpenPlaylist,
  onPlayEntry,
}: SavedPlaylistsProps) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Saved Playlists ({playlists.length})</h2>
      </div>
      <div className="card-body">
        {playlists.length === 0 ? (
          <span className="muted">No playlists saved under Playlists/.</span>
        ) : (
          playlists.map((pl) => (
            <div key={pl.name} className="list-item">
              <div>
                <div>{pl.name}</div>
                <div className="muted">{pl.rel_path}</div>
              </div>
              <button onClick={() => onOpenPlaylist(pl.name)}>Open</button>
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
                      {entry.entry_path} {entry.exists ? "(OK)" : "(Missing)"}
                    </div>
                  </div>
                  {entry.exists && entry.track_id && (
                    <button
                      onClick={() =>
                        onPlayEntry({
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
  );
}
