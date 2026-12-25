import { FolderOpen, RefreshCw } from "lucide-react";

interface LibrarySelectorProps {
  sectionTitle: string;
  rootPath: string;
  backendReady: boolean;
  scanning: boolean;
  onPickFolder: () => void;
  onRescan: () => void;
}

export function LibrarySelector({
  sectionTitle,
  rootPath,
  backendReady,
  scanning,
  onPickFolder,
  onRescan,
}: LibrarySelectorProps) {
  return (
    <header className="topbar">
      <div className="topbar-title">
        <h2>{sectionTitle}</h2>
        <p>{rootPath ? `Library: ${rootPath}` : "No music folder selected"}</p>
      </div>
      <div className="topbar-actions">
        <button onClick={onPickFolder} disabled={!backendReady || scanning}>
          <FolderOpen size={15} />
          <span>Select Music Folder</span>
        </button>
        <button
          onClick={onRescan}
          disabled={!backendReady || !rootPath || scanning}
        >
          <RefreshCw size={15} className={scanning ? "spin" : ""} />
          <span>{scanning ? "Scanning..." : "Rescan"}</span>
        </button>
      </div>
    </header>
  );
}
