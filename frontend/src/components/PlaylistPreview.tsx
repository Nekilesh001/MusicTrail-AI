import type { PlaylistPreview as PlaylistPreviewData } from "../types";

interface PlaylistPreviewProps {
  preview: PlaylistPreviewData;
  confirmReplace: boolean;
  onConfirmReplaceChange: (checked: boolean) => void;
  onApprove: () => void;
  onReject: () => void;
}

export function PlaylistPreview({
  preview,
  confirmReplace,
  onConfirmReplaceChange,
  onApprove,
  onReject,
}: PlaylistPreviewProps) {
  const needsReplaceConfirmation = preview.existing_playlist;
  const canApprove =
    preview.tracks.length > 0 &&
    (!needsReplaceConfirmation || confirmReplace);

  return (
    <div className="banner" data-testid="playlist-preview">
      <strong>Preview: {preview.target_rel_path}</strong>
      <div className="muted">
        Matched {preview.matched_count} of {preview.requested_count} requested
        track(s).
      </div>

      {preview.existing_playlist && (
        <div
          className="banner warning"
          style={{ margin: "8px 0" }}
          data-testid="conflict-warning"
        >
          <strong>Conflict:</strong>{" "}
          <code>{preview.target_rel_path}</code> already exists on disk.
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
        <div className="banner warning" style={{ margin: "8px 0" }}>
          Shortfall: {preview.shortfall} fewer track(s) than requested. Options:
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
          disabled={!canApprove}
          onClick={onApprove}
        >
          {preview.existing_playlist
            ? "Approve & Replace .m3u8"
            : "Approve & Write .m3u8"}
        </button>
        <button className="danger" onClick={onReject}>
          Reject
        </button>
      </div>
    </div>
  );
}
