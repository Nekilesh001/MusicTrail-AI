interface LibrarySelectorProps {
  rootPath: string;
  backendReady: boolean;
  backendError: string | null;
  scanning: boolean;
  onPickFolder: () => void;
  onRescan: () => void;
}

export function LibrarySelector({
  rootPath,
  backendReady,
  backendError,
  scanning,
  onPickFolder,
  onRescan,
}: LibrarySelectorProps) {
  return (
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
        <button onClick={onPickFolder} disabled={!backendReady || scanning}>
          Select Music Folder
        </button>
        <button
          onClick={onRescan}
          disabled={!backendReady || !rootPath || scanning}
        >
          {scanning ? "Scanning..." : "Rescan"}
        </button>
      </div>
    </header>
  );
}
