import { ListPlus } from "lucide-react";

interface PlaylistBuilderProps {
  rootPath: string;
  playlistName: string;
  targetCount: string;
  selectedCount: number;
  onNameChange: (name: string) => void;
  onTargetCountChange: (count: string) => void;
  onPreview: () => void;
}

export function PlaylistBuilder({
  rootPath,
  playlistName,
  targetCount,
  selectedCount,
  onNameChange,
  onTargetCountChange,
  onPreview,
}: PlaylistBuilderProps) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h3>Create Playlist</h3>
        <span className="muted">{selectedCount} track(s) selected</span>
      </div>
      <div className="card-body">
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
          <label className="field-row" style={{ flex: 2, minWidth: 200 }}>
            Playlist Name
            <input
              type="text"
              aria-label="Playlist Name"
              value={playlistName}
              onChange={(e) => onNameChange(e.target.value)}
            />
          </label>
          <label className="field-row" style={{ flex: 1, minWidth: 140 }}>
            Target Count (Optional)
            <input
              type="number"
              aria-label="Target Track Count"
              placeholder="Optional"
              min={1}
              max={500}
              value={targetCount}
              onChange={(e) => onTargetCountChange(e.target.value)}
            />
          </label>
        </div>

        <div className="button-row">
          <button
            type="button"
            className="primary"
            disabled={!rootPath || !playlistName.trim() || selectedCount === 0}
            onClick={onPreview}
          >
            <ListPlus size={15} />
            <span>Preview Playlist ({selectedCount} selected)</span>
          </button>
          {selectedCount === 0 && (
            <span className="muted">
              Select at least 1 track from My Library to preview a playlist.
            </span>
          )}
        </div>
      </div>
    </section>
  );
}
