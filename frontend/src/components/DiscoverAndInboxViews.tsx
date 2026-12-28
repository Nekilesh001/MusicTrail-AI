import { useRef, useState } from "react";
import { Compass, ExternalLink, FolderPlus, Inbox, RotateCcw, Search, Upload } from "lucide-react";

interface DiscoverViewProps {
  rootPath: string;
}

export function DiscoverView({ rootPath }: DiscoverViewProps) {
  const [title, setTitle] = useState("");
  const [artist, setArtist] = useState("");
  const [loading, setLoading] = useState(false);
  const [progressStage, setProgressStage] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [artistDetail, setArtistDetail] = useState<Record<string, unknown> | null>(null);
  const activeReqId = useRef(0);

  const handleSearch = async () => {
    const reqId = ++activeReqId.current;
    setLoading(true);
    setProgressStage("Searching online...");
    setStatusNote(null);
    setError(null);
    setArtistDetail(null);

    const waitTimer = window.setTimeout(() => {
      if (activeReqId.current === reqId) setProgressStage("Waiting for provider...");
    }, 1200);
    const retryTimer = window.setTimeout(() => {
      if (activeReqId.current === reqId) setProgressStage("Retrying request...");
    }, 3200);

    try {
      const res = await window.musictrail.discoverSearch?.({
        title: title.trim() || undefined,
        artist: artist.trim() || undefined,
        rootPath: rootPath || undefined,
      });
      if (activeReqId.current !== reqId) return;
      setItems(res?.items || []);
      if (res?.status_note) {
        setStatusNote(res.status_note);
      } else if (res?.from_cache) {
        setStatusNote("Using cached results...");
      } else if (res?.provider) {
        setStatusNote(`Loaded from ${res.provider}.`);
      }
    } catch (err) {
      if (activeReqId.current !== reqId) return;
      setError(err instanceof Error ? err.message : "Discovery search failed.");
    } finally {
      window.clearTimeout(waitTimer);
      window.clearTimeout(retryTimer);
      if (activeReqId.current === reqId) {
        setLoading(false);
        setProgressStage(null);
      }
    }
  };

  const handleCancelSearch = () => {
    activeReqId.current += 1;
    setLoading(false);
    setProgressStage(null);
    setStatusNote("Search cancelled.");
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
            <span>{loading ? progressStage || "Searching online..." : "Search Metadata"}</span>
          </button>
          {loading && (
            <button type="button" onClick={handleCancelSearch}>
              Cancel
            </button>
          )}
        </div>

        {progressStage && (
          <div className="banner" role="status" data-testid="discovery-progress">
            {progressStage}
          </div>
        )}
        {statusNote && !progressStage && <div className="banner">{statusNote}</div>}
        {error && (
          <div className="banner error" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <span>{error}</span>
            <button type="button" onClick={() => void handleSearch()}>
              Retry
            </button>
          </div>
        )}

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
  onLibraryUpdated?: () => void;
}

interface DownloadQueueItem {
  id: string;
  url: string;
  filename: string;
  sourceName: string;
  authorizationNote: string;
  status: "preview" | "downloading" | "completed" | "failed" | "cancelled";
  progressText?: string;
  error?: string;
  resultStatus?: string;
}

export function InboxAndOrganizeView({ rootPath, mode, onLibraryUpdated }: InboxViewProps) {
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

  const [dlUrl, setDlUrl] = useState("");
  const [dlFilename, setDlFilename] = useState("");
  const [dlSourceName, setDlSourceName] = useState("Creator / Public Domain");
  const [dlAuthConfirmed, setDlAuthConfirmed] = useState(false);
  const [dlBulkText, setDlBulkText] = useState("");
  const [dlQueue, setDlQueue] = useState<DownloadQueueItem[]>([]);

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
      onLibraryUpdated?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed.");
    }
  };

  const handleStageDownloads = () => {
    setError(null);
    if (!dlAuthConfirmed) {
      setError("Please confirm that the audio URL(s) are creator-authorized or public-domain before staging.");
      return;
    }
    const staged: DownloadQueueItem[] = [];
    if (dlUrl.trim() && dlFilename.trim()) {
      staged.push({
        id: `dl-${Date.now()}-0`,
        url: dlUrl.trim(),
        filename: dlFilename.trim(),
        sourceName: dlSourceName.trim() || "Authorized HTTPS",
        authorizationNote: "User-confirmed authorized source",
        status: "preview",
      });
    }
    if (dlBulkText.trim()) {
      const lines = dlBulkText.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
      lines.forEach((line, idx) => {
        const parts = line.split("|").map((p) => p.trim());
        if (parts.length >= 2 && parts[0] && parts[1]) {
          staged.push({
            id: `dl-${Date.now()}-${idx + 1}`,
            url: parts[0],
            filename: parts[1],
            sourceName: parts[2] || dlSourceName.trim() || "Authorized HTTPS",
            authorizationNote: "User-confirmed authorized bulk source",
            status: "preview",
          });
        }
      });
    }
    if (staged.length === 0) {
      setError("Enter a valid HTTPS URL + Filename (or bulk lines formatted as url | filename).");
      return;
    }
    setDlQueue((prev) => [...staged, ...prev]);
    setDlUrl("");
    setDlFilename("");
    setDlBulkText("");
  };

  const executeDownloadItem = async (item: DownloadQueueItem) => {
    setError(null);
    setDlQueue((prev) =>
      prev.map((q) => (q.id === item.id ? { ...q, status: "downloading", progressText: "Downloading...", error: undefined } : q))
    );
    try {
      const res = await window.musictrail.downloadAuthorizedAudio?.({
        url: item.url,
        filename: item.filename,
        rootPath: rootPath || undefined,
        downloadId: item.id,
        sourceName: item.sourceName,
        authorizationNote: item.authorizationNote,
      });
      const importedStatus = String(res?.imported?.status || "unorganized");
      setDlQueue((prev) =>
        prev.map((q) =>
          q.id === item.id
            ? {
                ...q,
                status: "completed",
                progressText: importedStatus === "duplicate" ? "Imported (Duplicate detected)" : "Imported to Inbox",
                resultStatus: importedStatus,
              }
            : q
        )
      );
      setStatusNote(`Authorized download completed: ${item.filename}`);
      await refresh();
      onLibraryUpdated?.();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Download failed.";
      setDlQueue((prev) =>
        prev.map((q) =>
          q.id === item.id
            ? {
                ...q,
                status: msg.toLowerCase().includes("cancel") ? "cancelled" : "failed",
                error: msg,
                progressText: undefined,
              }
            : q
        )
      );
    }
  };

  const handleCancelDownload = async (id: string) => {
    try {
      await window.musictrail.cancelAuthorizedDownload?.(id);
    } catch {
      // Best-effort cancellation
    }
    setDlQueue((prev) => prev.map((q) => (q.id === id ? { ...q, status: "cancelled", progressText: "Cancelled" } : q)));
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

        {mode === "inbox" && (
          <div className="banner" style={{ marginBottom: 12 }} data-testid="authorized-download-panel">
            <strong>Authorized Downloads &amp; Imports</strong>
            <div className="muted" style={{ marginTop: 4 }}>
              Destination: <code>{rootPath ? `${rootPath}\\Inbox` : "Managed App Inbox"}</code> — Only creator-authorized or public-domain HTTPS audio streams are permitted.
            </div>
            <div className="filters-row" style={{ marginTop: 8 }}>
              <input
                type="url"
                aria-label="Authorized audio URL"
                placeholder="https://example.org/track.mp3"
                value={dlUrl}
                onChange={(e) => setDlUrl(e.target.value)}
              />
              <input
                type="text"
                aria-label="Target filename"
                placeholder="Track Name.mp3"
                value={dlFilename}
                onChange={(e) => setDlFilename(e.target.value)}
              />
              <input
                type="text"
                aria-label="Authorized source name"
                placeholder="Source (e.g. Jamendo / CC0)"
                value={dlSourceName}
                onChange={(e) => setDlSourceName(e.target.value)}
              />
            </div>
            <textarea
              aria-label="Bulk authorized URLs"
              rows={2}
              placeholder="Optional bulk list (one per line): https://... | Filename.mp3 | Source"
              value={dlBulkText}
              onChange={(e) => setDlBulkText(e.target.value)}
              style={{ width: "100%", marginTop: 6 }}
            />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
              <label style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <input
                  type="checkbox"
                  checked={dlAuthConfirmed}
                  onChange={(e) => setDlAuthConfirmed(e.target.checked)}
                />
                <span>I confirm these recordings are authorized for download</span>
              </label>
              <button type="button" onClick={handleStageDownloads}>
                Preview Download
              </button>
            </div>

            {dlQueue.length > 0 && (
              <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 6 }} data-testid="authorized-download-queue">
                {dlQueue.map((q) => (
                  <div key={q.id} className="list-item">
                    <div>
                      <div style={{ fontWeight: 500 }}>
                        {q.filename} <span className="status-pill">{q.sourceName}</span>
                      </div>
                      <div className="muted">
                        Status: {q.status}
                        {q.progressText ? ` — ${q.progressText}` : ""}
                        {q.error ? ` (${q.error})` : ""}
                      </div>
                    </div>
                    <div className="button-row">
                      {q.status === "preview" && (
                        <>
                          <button type="button" className="primary" onClick={() => void executeDownloadItem(q)}>
                            Approve &amp; Download
                          </button>
                          <button
                            type="button"
                            onClick={() => setDlQueue((prev) => prev.filter((item) => item.id !== q.id))}
                          >
                            Cancel
                          </button>
                        </>
                      )}
                      {q.status === "downloading" && (
                        <button type="button" onClick={() => void handleCancelDownload(q.id)}>
                          Cancel
                        </button>
                      )}
                      {(q.status === "failed" || q.status === "cancelled") && (
                        <button type="button" onClick={() => void executeDownloadItem(q)}>
                          Retry
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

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
