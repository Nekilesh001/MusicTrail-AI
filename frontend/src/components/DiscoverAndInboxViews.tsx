import { useState } from "react";
import { Compass, ExternalLink, FolderPlus, Inbox, RotateCcw, Search, Upload } from "lucide-react";

interface DiscoverViewProps {
  rootPath: string;
}

export function DiscoverView({ rootPath }: DiscoverViewProps) {
  const [title, setTitle] = useState("");
  const [artist, setArtist] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [artistDetail, setArtistDetail] = useState<Record<string, unknown> | null>(null);

  const handleSearch = async () => {
    setLoading(true);
    setError(null);
    setArtistDetail(null);
    try {
      const res = await window.musictrail.discoverSearch?.({
        title: title.trim() || undefined,
        artist: artist.trim() || undefined,
        rootPath: rootPath || undefined,
      });
      setItems(res?.items || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Discovery search failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleInspectArtist = async (artistName: string) => {
    setError(null);
    try {
      const res = await window.musictrail.discoverArtist?.({ name: artistName });
      setArtistDetail(res || null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Artist lookup failed.");
    }
  };

  return (
    <section className="panel" data-testid="discover-view">
      <div className="panel-header">
        <h2 style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Compass size={16} />
          <span>Online Music Discovery (MusicBrainz &amp; ListenBrainz)</span>
        </h2>
      </div>
      <div className="card-body">
        <div className="filters-row">
          <input
            type="text"
            placeholder="Song title..."
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
          <input
            type="text"
            placeholder="Artist name..."
            value={artist}
            onChange={(e) => setArtist(e.target.value)}
          />
          <button type="button" className="primary" onClick={() => void handleSearch()} disabled={loading}>
            <Search size={14} />
            <span>{loading ? "Searching..." : "Search Metadata"}</span>
          </button>
        </div>

        {error && <div className="banner error">{error}</div>}

        {artistDetail && (
          <div className="banner" data-testid="artist-explorer-card">
            <strong>{String(artistDetail.name || "")}</strong>
            {Array.isArray(artistDetail.genres) && artistDetail.genres.length > 0 && (
              <div className="muted">Genres: {(artistDetail.genres as string[]).join(", ")}</div>
            )}
            {Array.isArray(artistDetail.related_artists) && artistDetail.related_artists.length > 0 && (
              <div className="muted">
                Related:{" "}
                {(artistDetail.related_artists as Array<{ name: string }>)
                  .map((r) => r.name)
                  .slice(0, 6)
                  .join(", ")}
              </div>
            )}
          </div>
        )}

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {items.length === 0 ? (
            <div className="muted">
              Search MusicBrainz for verified song, artist, album, and Cover Art Archive metadata.
            </div>
          ) : (
            items.map((it) => (
              <div key={String(it.mbid)} className="list-item">
                <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                  {typeof it.artwork_url === "string" && (
                    <img
                      src={it.artwork_url}
                      alt=""
                      style={{ width: 42, height: 42, borderRadius: 6, objectFit: "cover" }}
                    />
                  )}
                  <div>
                    <div style={{ fontWeight: 500 }}>{String(it.title || "")}</div>
                    <div className="muted">
                      {String(it.artist || "")}
                      {it.album ? ` • ${String(it.album)}` : ""}
                    </div>
                  </div>
                </div>
                <div className="button-row">
                  <span className="status-pill">
                    {it.availability_status === "local_playable" ? "Local Playable" : "Online Metadata"}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleInspectArtist(String(it.artist || ""))}
                  >
                    Artist Info
                  </button>
                  {typeof it.external_url === "string" && (
                    <a href={it.external_url} target="_blank" rel="noreferrer" className="muted">
                      <ExternalLink size={14} />
                    </a>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </section>
  );
}

interface InboxViewProps {
  rootPath: string;
  mode: "inbox" | "unorganized";
}

export function InboxAndOrganizeView({ rootPath, mode }: InboxViewProps) {
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [watchStatus, setWatchStatus] = useState<{ watching: boolean; watched_folder: string | null }>({
    watching: false,
    watched_folder: null,
  });
  const [orgPreview, setOrgPreview] = useState<Record<string, unknown> | null>(null);
  const [strategy, setStrategy] = useState("artist");
  const [storageMode, setStorageMode] = useState<"reference" | "physical_folder">("reference");
  const [history, setHistory] = useState<Array<Record<string, unknown>>>([]);
  const [error, setError] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState<string | null>(null);

  const refresh = async () => {
    try {
      const res = await window.musictrail.listInbox?.(mode === "unorganized" ? "unorganized" : undefined);
      if (res) {
        setItems(res.items);
        setWatchStatus(res.watch);
      }
      const hist = await window.musictrail.getOrganizationHistory?.();
      if (hist) setHistory(hist.history);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load inbox.");
    }
  };

  const handleImportFiles = async () => {
    setError(null);
    const paths = await window.musictrail.pickAudioFiles?.();
    if (!paths || paths.length === 0) return;
    try {
      await window.musictrail.importInboxFiles?.({ filePaths: paths, rootPath: rootPath || undefined });
      setStatusNote(`Imported ${paths.length} audio file(s) into Inbox.`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed.");
    }
  };

  const handleStartWatch = async () => {
    const folder = await window.musictrail.pickFolder();
    if (!folder) return;
    try {
      const st = await window.musictrail.startInboxWatch?.(folder);
      if (st) setWatchStatus(st);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start folder monitor.");
    }
  };

  const handlePreviewOrg = async (inboxId: string) => {
    if (!rootPath) {
      setError("Select a music library folder first.");
      return;
    }
    setError(null);
    try {
      const prev = await window.musictrail.previewOrganization?.({
        inboxId,
        rootPath,
        strategy,
        storageMode,
      });
      setOrgPreview(prev || null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Organization preview failed.");
    }
  };

  const handleApplyOrg = async (approved: boolean) => {
    if (!orgPreview) return;
    try {
      await window.musictrail.applyOrganization?.({
        opId: String(orgPreview.op_id),
        approved,
      });
      setStatusNote(approved ? "Organization applied and original file preserved." : "Organization rejected.");
      setOrgPreview(null);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Organization execution failed.");
    }
  };

  return (
    <section className="panel" data-testid={mode === "inbox" ? "music-inbox-view" : "unorganized-view"}>
      <div className="panel-header">
        <h2 style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Inbox size={16} />
          <span>{mode === "inbox" ? "Music Inbox & Import Queue" : "Unorganized Collection"}</span>
        </h2>
        <div className="button-row">
          <button type="button" onClick={() => void refresh()}>
            Refresh
          </button>
          <button type="button" className="primary" onClick={() => void handleImportFiles()}>
            <Upload size={14} />
            <span>Import Audio Files</span>
          </button>
          {mode === "inbox" && (
            watchStatus.watching ? (
              <button type="button" onClick={() => void window.musictrail.stopInboxWatch?.().then((s) => s && setWatchStatus(s))}>
                Stop Monitor
              </button>
            ) : (
              <button type="button" onClick={() => void handleStartWatch()}>
                <FolderPlus size={14} />
                <span>Monitor Folder</span>
              </button>
            )
          )}
        </div>
      </div>

      <div className="card-body">
        {watchStatus.watching && (
          <div className="banner">
            Monitoring folder: <code>{watchStatus.watched_folder}</code>
          </div>
        )}
        {statusNote && <div className="banner success">{statusNote}</div>}
        {error && <div className="banner error">{error}</div>}

        <div className="filters-row">
          <select aria-label="Organization strategy" value={strategy} onChange={(e) => setStrategy(e.target.value)}>
            <option value="artist">Organize by Artist</option>
            <option value="album">Organize by Album</option>
            <option value="mood">Organize by Mood</option>
            <option value="activity">Organize by Activity</option>
            <option value="language">Organize by Language</option>
            <option value="genre">Organize by Genre</option>
          </select>
          <select
            aria-label="Organization storage mode"
            value={storageMode}
            onChange={(e) => setStorageMode(e.target.value as "reference" | "physical_folder")}
          >
            <option value="reference">Reference Playlist (No Copy)</option>
            <option value="physical_folder">Physical Playlist Folder (Copy)</option>
          </select>
        </div>

        {orgPreview && (
          <div className="banner" style={{ border: "1px solid var(--accent)" }} data-testid="organization-preview">
            <div><strong>Organization Proposal:</strong> {String(orgPreview.classification_reason || "")}</div>
            <div className="muted">Original: <code>{String(orgPreview.original_path || "")}</code></div>
            <div className="muted">Proposed: <code>{String(orgPreview.proposed_path || "")}</code></div>
            <div className="muted">
              Playlists: {Array.isArray(orgPreview.playlist_assignments) ? (orgPreview.playlist_assignments as string[]).join(", ") : ""}
            </div>
            <div className="button-row" style={{ marginTop: 8 }}>
              <button type="button" className="primary" onClick={() => void handleApplyOrg(true)}>
                Approve Organization
              </button>
              <button type="button" onClick={() => void handleApplyOrg(false)}>
                Reject
              </button>
            </div>
          </div>
        )}

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {items.length === 0 ? (
            <div className="muted">No files in {mode === "inbox" ? "Inbox" : "Unorganized"} yet. Click Import Audio Files or Refresh.</div>
          ) : (
            items.map((it) => (
              <div key={String(it.inbox_id)} className="list-item">
                <div>
                  <div style={{ fontWeight: 500 }}>{String(it.title || "")}</div>
                  <div className="muted">
                    {String(it.artist || "")} • {String(it.fmt || "").toUpperCase()} • {String(it.status || "")}
                  </div>
                </div>
                <button type="button" onClick={() => void handlePreviewOrg(String(it.inbox_id))}>
                  Preview Organize
                </button>
              </div>
            ))
          )}
        </div>

        {history.length > 0 && (
          <div style={{ marginTop: 12 }}>
            <h4>Recent Organization History</h4>
            {history.slice(0, 5).map((h) => (
              <div key={String(h.op_id)} className="list-item">
                <div className="muted">
                  {String(h.strategy)} ({String(h.status)}) — <code>{String(h.proposed_path)}</code>
                </div>
                {h.status === "applied" && (
                  <button
                    type="button"
                    onClick={() => void window.musictrail.undoOrganization?.(String(h.op_id)).then(() => refresh())}
                  >
                    <RotateCcw size={13} />
                    <span>Undo</span>
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
