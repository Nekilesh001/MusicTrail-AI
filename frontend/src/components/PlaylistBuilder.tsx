import type { ReactNode } from "react";

interface PlaylistBuilderProps {
  rootPath: string;
  playlistName: string;
  targetCount: number;
  selectedCount: number;
  onNameChange: (name: string) => void;
  onTargetCountChange: (count: number) => void;
  onPreview: () => void;
  children?: ReactNode;
}

export function PlaylistBuilder({
  rootPath,
  playlistName,
  targetCount,
  selectedCount,
  onNameChange,
  onTargetCountChange,
  onPreview,
  children,
}: PlaylistBuilderProps) {
  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Playlist Builder</h2>
      </div>
      <div className="card-body">
        <label className="field-row">
          Playlist Name
          <input
            type="text"
            aria-label="Playlist Name"
            value={playlistName}
            onChange={(e) => onNameChange(e.target.value)}
          />
        </label>
        <label className="field-row">
          Target Track Count
          <input
            type="number"
            aria-label="Target Track Count"
            min={1}
            max={500}
            value={targetCount}
            onChange={(e) => onTargetCountChange(Number(e.target.value) || 1)}
          />
        </label>
        <button
          className="primary"
          disabled={!rootPath || !playlistName.trim()}
          onClick={onPreview}
        >
          Preview Playlist ({selectedCount} selected)
        </button>
        {children}
      </div>
    </section>
  );
}
