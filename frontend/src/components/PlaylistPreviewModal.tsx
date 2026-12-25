import { useEffect } from "react";
import { AlertTriangle, Check, Loader2, Trash2, X } from "lucide-react";
import type {
  PlaylistPreview as PlaylistPreviewData,
  PlaylistStorageMode,
} from "../types";

function formatDuration(sec: number): string {
  const total = Math.max(0, Math.round(sec));
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

interface PlaylistPreviewModalProps {
  preview: PlaylistPreviewData;
  editableName: string;
  storageMode: PlaylistStorageMode;
  includeM3u8: boolean;
  confirmReplace: boolean;
  creating: boolean;
  validationError: string | null;
  onNameChange: (name: string) => void;
  onStorageModeChange: (mode: PlaylistStorageMode) => void;
  onIncludeM3u8Change: (checked: boolean) => void;
  onRefreshPreview: () => void;
  onRemoveTrack: (trackId: string) => void;
  onConfirmReplaceChange: (checked: boolean) => void;
  onApprove: () => void;
  onEditSelection: () => void;
  onReject: () => void;
}

export function PlaylistPreviewModal({
  preview,
  editableName,
  storageMode,
  includeM3u8,
  confirmReplace,
  creating,
  validationError,
  onNameChange,
  onStorageModeChange,
  onIncludeM3u8Change,
  onRefreshPreview,
  onRemoveTrack,
  onConfirmReplaceChange,
  onApprove,
  onEditSelection,
  onReject,
}: PlaylistPreviewModalProps) {
  const nameChangedSincePreview =
    editableName.trim() !== preview.name.trim();
  const modeChangedSincePreview =
    storageMode !== preview.storage_mode ||
    (storageMode === "physical_folder" && includeM3u8 !== preview.include_m3u8);
  const needsRefresh = nameChangedSincePreview || modeChangedSincePreview;
  const needsReplaceConfirmation = preview.existing_playlist;
  const canApprove =
    !creating &&
    !needsRefresh &&
    preview.tracks.length >= 1 &&
    (!needsReplaceConfirmation || confirmReplace);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !creating) {
        onEditSelection();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onEditSelection, creating]);

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="playlist-modal-title"
      data-testid="playlist-preview"
    >
      <div className="modal-dialog">
        <div className="modal-header">
          <h2 id="playlist-modal-title">Review Playlist Proposal</h2>
          <button
            type="button"
            className="icon-btn"
            aria-label="Close modal"
            disabled={creating}
            onClick={onEditSelection}
          >
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          <div style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
            <label className="field-row" style={{ flex: 2, minWidth: 180 }}>
              Playlist Name
              <input
                type="text"
                aria-label="Modal Playlist Name"
                value={editableName}
                disabled={creating}
                onChange={(e) => onNameChange(e.target.value)}
              />
            </label>
            <label className="field-row" style={{ flex: 1, minWidth: 170 }}>
              Storage Mode
              <select
                aria-label="Storage Mode"
                value={storageMode}
                disabled={creating}
                onChange={(e) =>
                  onStorageModeChange(e.target.value as PlaylistStorageMode)
                }
              >
                <option value="reference">Reference Playlist (.m3u8)</option>
                <option value="physical_folder">Physical Playlist Folder</option>
              </select>
            </label>
            {nameChangedSincePreview && (
              <button
                type="button"
                onClick={onRefreshPreview}
                disabled={!editableName.trim() || creating}
              >
                Update Preview
              </button>
            )}
          </div>

          {storageMode === "physical_folder" && (
            <label
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: 13,
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={includeM3u8}
                disabled={creating}
                onChange={(e) => onIncludeM3u8Change(e.target.checked)}
              />
              <span>Include M3U8 playlist file inside folder</span>
            </label>
          )}

          <div className="muted" data-testid="modal-storage-summary">
            Destination: <code>{preview.target_rel_path}</code> • Selected:{" "}
            <strong>{preview.tracks.length}</strong> track(s) • Est. additional
            storage:{" "}
            <strong>
              {preview.storage_mode === "physical_folder"
                ? formatBytes(preview.estimated_bytes)
                : "0 B (reference only)"}
            </strong>
          </div>

          {creating && (
            <div className="banner" role="status">
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Loader2 size={15} className="spin" />
                <span>
                  {preview.storage_mode === "physical_folder"
                    ? "Copying audio files and verifying integrity..."
                    : "Writing playlist file..."}
                </span>
              </div>
            </div>
          )}

          {nameChangedSincePreview && (
            <div className="banner warning">
              Playlist name changed. Click <strong>Update Preview</strong> to
              generate a fresh proposal for <code>{editableName.trim() || "..."}</code>.
            </div>
          )}

          {validationError && (
            <div className="banner error" role="alert">
              {validationError}
            </div>
          )}

          {preview.existing_playlist && (
            <div className="banner warning" data-testid="conflict-warning">
              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <AlertTriangle size={15} />
                <strong>Duplicate Playlist Conflict:</strong>{" "}
                <code>{preview.target_rel_path}</code> already exists on disk.
              </div>
              <div className="muted" style={{ marginTop: 4 }}>
                Cancelling will preserve the existing playlist untouched. Rename
                above, confirm replacement below, or cancel.
              </div>
              <label
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                  marginTop: 8,
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={confirmReplace}
                  disabled={creating}
                  onChange={(e) => onConfirmReplaceChange(e.target.checked)}
                />
                <span>Confirm replacing existing playlist</span>
              </label>
            </div>
          )}

          {preview.shortfall > 0 && (
            <div className="banner warning">
              Note: {preview.matched_count} of {preview.requested_count} target
              track(s) selected ({preview.shortfall} short of target). You can
              still approve with {preview.matched_count} track(s).
            </div>
          )}

          <div className="modal-track-list">
            {preview.tracks.length === 0 ? (
              <div className="banner error">
                No tracks remaining. Add at least 1 track to create a playlist.
              </div>
            ) : (
              preview.tracks.map((t, idx) => (
                <div key={t.track_id} className="list-item">
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 500 }}>
                      {idx + 1}. {t.title}
                    </div>
                    <div className="muted">
                      {t.artist} • {formatDuration(t.duration_sec)}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="danger"
                    disabled={creating}
                    aria-label={`Remove ${t.title}`}
                    onClick={() => onRemoveTrack(t.track_id)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="modal-footer">
          <button type="button" disabled={creating} onClick={onEditSelection}>
            Edit Selection
          </button>
          <button
            type="button"
            className="danger"
            disabled={creating}
            onClick={onReject}
          >
            {preview.existing_playlist ? "Cancel Replacement" : "Reject / Cancel"}
          </button>
          <button
            type="button"
            className="primary"
            disabled={!canApprove}
            onClick={onApprove}
          >
            <Check size={15} />
            <span>
              {creating
                ? "Working..."
                : preview.existing_playlist
                ? "Approve & Replace"
                : preview.storage_mode === "physical_folder"
                ? "Approve & Copy Folder"
                : "Approve & Create .m3u8"}
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
