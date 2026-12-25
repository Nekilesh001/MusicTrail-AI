import { useEffect } from "react";
import { AlertTriangle, Check, Trash2, X } from "lucide-react";
import type { PlaylistPreview as PlaylistPreviewData } from "../types";

function formatDuration(sec: number): string {
  const total = Math.max(0, Math.round(sec));
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

interface PlaylistPreviewModalProps {
  preview: PlaylistPreviewData;
  editableName: string;
  confirmReplace: boolean;
  creating: boolean;
  validationError: string | null;
  onNameChange: (name: string) => void;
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
  confirmReplace,
  creating,
  validationError,
  onNameChange,
  onRefreshPreview,
  onRemoveTrack,
  onConfirmReplaceChange,
  onApprove,
  onEditSelection,
  onReject,
}: PlaylistPreviewModalProps) {
  const nameChangedSincePreview =
    editableName.trim() !== preview.name.trim();
  const needsReplaceConfirmation = preview.existing_playlist;
  const canApprove =
    !creating &&
    !nameChangedSincePreview &&
    preview.tracks.length >= 1 &&
    (!needsReplaceConfirmation || confirmReplace);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onEditSelection();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onEditSelection]);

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
            onClick={onEditSelection}
          >
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          <div style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
            <label className="field-row" style={{ flex: 1, minWidth: 220 }}>
              Playlist Name
              <input
                type="text"
                aria-label="Modal Playlist Name"
                value={editableName}
                onChange={(e) => onNameChange(e.target.value)}
              />
            </label>
            {nameChangedSincePreview && (
              <button
                type="button"
                onClick={onRefreshPreview}
                disabled={!editableName.trim()}
              >
                Update Preview
              </button>
            )}
          </div>

          <div className="muted">
            Destination: <code>{preview.target_rel_path}</code> • Selected:{" "}
            <strong>{preview.tracks.length}</strong> track(s)
          </div>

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
                <strong>Conflict:</strong>{" "}
                <code>{preview.target_rel_path}</code> already exists on disk.
              </div>
              <div className="muted" style={{ marginTop: 4 }}>
                Rename the playlist above, confirm replacement below, or reject to
                cancel.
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
          <button type="button" onClick={onEditSelection}>
            Edit Selection
          </button>
          <button type="button" className="danger" onClick={onReject}>
            Reject / Cancel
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
                ? "Writing..."
                : preview.existing_playlist
                ? "Approve & Replace .m3u8"
                : "Approve & Create .m3u8"}
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
