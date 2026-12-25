import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AISettings } from "./components/AISettings";
import { AudioPlayer } from "./components/AudioPlayer";
import { CommandCenter } from "./components/CommandCenter";
import { LibrarySelector } from "./components/LibrarySelector";
import { PlaylistBuilder } from "./components/PlaylistBuilder";
import { PlaylistPreview } from "./components/PlaylistPreview";
import { SavedPlaylists } from "./components/SavedPlaylists";
import { TrackTable } from "./components/TrackTable";
import type {
  CurrentTrack,
  LLMDecisionPreview,
  LLMProviderName,
  LLMStatus,
  PlaylistDetail,
  PlaylistPreview as PlaylistPreviewData,
  SavedPlaylistSummary,
  ScanSummary,
  StatusMessage,
  TrackItem,
} from "./types";

export function App() {
  const [backendReady, setBackendReady] = useState(false);
  const [backendError, setBackendError] = useState<string | null>(null);

  const [rootPath, setRootPath] = useState<string>(() => {
    return localStorage.getItem("musictrail:lastRootPath") || "";
  });
  const [scanning, setScanning] = useState(false);
  const [scanSummary, setScanSummary] = useState<ScanSummary | null>(null);
  const [tracks, setTracks] = useState<TrackItem[]>([]);
  const [artists, setArtists] = useState<string[]>([]);
  const [selectedArtist, setSelectedArtist] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [playlistName, setPlaylistName] = useState<string>("Night Drive");
  const [targetCount, setTargetCount] = useState<number>(5);
  const [preview, setPreview] = useState<PlaylistPreviewData | null>(null);
  const [confirmReplace, setConfirmReplace] = useState<boolean>(false);

  const [savedPlaylists, setSavedPlaylists] = useState<SavedPlaylistSummary[]>([]);
  const [openedPlaylist, setOpenedPlaylist] = useState<PlaylistDetail | null>(null);
  const [currentTrack, setCurrentTrack] = useState<CurrentTrack | null>(null);
  const [statusMessage, setStatusMessage] = useState<StatusMessage | null>(null);
  const previewRequestSeq = useRef<number>(0);

  // Stage 2: AI Command Center & Settings state
  const [llmStatus, setLlmStatus] = useState<LLMStatus | null>(null);
  const [aiProvider, setAiProvider] = useState<LLMProviderName>("groq");
  const [aiModel, setAiModel] = useState<string>("");
  const [aiConnectionStatus, setAiConnectionStatus] = useState<
    "untested" | "testing" | "connected" | "error"
  >("untested");
  const [aiTesting, setAiTesting] = useState<boolean>(false);
  const [aiTestMessage, setAiTestMessage] = useState<{
    kind: "success" | "error";
    text: string;
  } | null>(null);
  const [aiCommand, setAiCommand] = useState<string>("");
  const [aiSubmitting, setAiSubmitting] = useState<boolean>(false);
  const [aiDecision, setAiDecision] = useState<LLMDecisionPreview | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);
  const testConnSeq = useRef<number>(0);
  const commandSeq = useRef<number>(0);

  const invalidatePreview = useCallback(
    (reason?: string) => {
      previewRequestSeq.current += 1;
      if (preview) {
        void window.musictrail.rejectProposal(preview.proposal_id).catch(() => {
          // Best-effort server-side invalidation
        });
        setPreview(null);
        setConfirmReplace(false);
        if (reason) {
          setStatusMessage({ kind: "warning", text: reason });
        }
      }
    },
    [preview]
  );

  // Poll backend readiness on startup
  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        const status = await window.musictrail.getBackendStatus();
        if (!active) return;
        setBackendReady(status.ready);
        setBackendError(status.error);
      } catch (err) {
        if (!active) return;
        setBackendError(err instanceof Error ? err.message : String(err));
      }
    };
    void check();
    const timer = setInterval(() => {
      if (!backendReady) {
        void check();
      }
    }, 600);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [backendReady]);

  const loadLibraryData = async (
    targetRoot: string,
    artistFilter = selectedArtist,
    search = searchQuery
  ) => {
    const [tracksRes, playlistsRes] = await Promise.all([
      window.musictrail.getTracks({
        rootPath: targetRoot,
        artist: artistFilter || undefined,
        search: search || undefined,
      }),
      window.musictrail.getPlaylists(targetRoot),
    ]);
    setTracks(tracksRes.tracks);
    setArtists(tracksRes.artists);
    setSavedPlaylists(playlistsRes.playlists);
  };

  useEffect(() => {
    if (!backendReady) return;
    void window.musictrail
      .getLlmStatus()
      .then((status) => {
        setLlmStatus(status);
        setAiProvider(status.active_provider);
        setAiModel(status.active_model);
      })
      .catch(() => {
        // Non-fatal if LLM status check fails
      });
    if (rootPath) {
      void loadLibraryData(rootPath).catch(() => {
        // Library might need initial scan or re-authorization
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backendReady]);

  useEffect(() => {
    if (!backendReady || !rootPath) return;
    void window.musictrail
      .getTracks({
        rootPath,
        artist: selectedArtist || undefined,
        search: searchQuery || undefined,
      })
      .then((res) => {
        setTracks(res.tracks);
        setArtists(res.artists);
      })
      .catch(() => {
        // Ignore if not scanned yet
      });
  }, [backendReady, rootPath, selectedArtist, searchQuery]);

  const handlePickFolder = async () => {
    const chosen = await window.musictrail.pickFolder();
    if (!chosen) return;
    invalidatePreview();
    setRootPath(chosen);
    localStorage.setItem("musictrail:lastRootPath", chosen);
    setSelectedIds(new Set());
    setOpenedPlaylist(null);
    await handleScan(chosen);
  };

  const handleScan = async (targetRoot = rootPath) => {
    if (!targetRoot) return;
    setScanning(true);
    setStatusMessage(null);
    try {
      const summary = await window.musictrail.scanLibrary(targetRoot);
      setScanSummary(summary);
      await loadLibraryData(targetRoot, "", "");
      setSelectedArtist("");
      setSearchQuery("");
      setStatusMessage({
        kind: "success",
        text: `Indexed ${summary.tracks_indexed} track(s) in ${summary.duration_ms} ms.`,
      });
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Scan failed.",
      });
    } finally {
      setScanning(false);
    }
  };

  const toggleTrackSelection = (trackId: string) => {
    invalidatePreview("Selection changed. Please generate a fresh playlist preview.");
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(trackId)) {
        next.delete(trackId);
      } else {
        next.add(trackId);
      }
      return next;
    });
  };

  const handleSelectTopFiltered = () => {
    invalidatePreview("Selection changed. Please generate a fresh playlist preview.");
    const next = new Set<string>();
    for (const track of tracks.slice(0, Math.max(1, targetCount))) {
      next.add(track.track_id);
    }
    setSelectedIds(next);
  };

  const handlePlaylistNameChange = (name: string) => {
    invalidatePreview("Playlist name changed. Please generate a fresh playlist preview.");
    setPlaylistName(name);
  };

  const handleTargetCountChange = (count: number) => {
    invalidatePreview("Target count changed. Please generate a fresh playlist preview.");
    setTargetCount(count);
  };

  const handlePreviewPlaylist = async () => {
    if (!rootPath) return;
    const requestId = ++previewRequestSeq.current;
    setStatusMessage(null);
    setConfirmReplace(false);
    try {
      const res = await window.musictrail.previewPlaylist({
        rootPath,
        name: playlistName,
        trackIds: Array.from(selectedIds),
        targetCount,
      });
      if (requestId !== previewRequestSeq.current) {
        void window.musictrail.rejectProposal(res.proposal_id).catch(() => { });
        return;
      }
      setPreview(res);
    } catch (err) {
      if (requestId !== previewRequestSeq.current) {
        return;
      }
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Preview failed.",
      });
    }
  };

  const handleRejectPreview = async () => {
    if (preview) {
      await window.musictrail.rejectProposal(preview.proposal_id).catch(() => { });
    }
    setPreview(null);
    setConfirmReplace(false);
    setStatusMessage({
      kind: "warning",
      text: "Preview rejected. No playlist files were written to disk.",
    });
  };

  const handleApprovePlaylist = async () => {
    if (!rootPath || !preview || preview.tracks.length === 0) return;
    if (preview.existing_playlist && !confirmReplace) {
      setStatusMessage({
        kind: "error",
        text: "Please confirm replacing the existing playlist before approving.",
      });
      return;
    }

    try {
      const res = await window.musictrail.createPlaylist({
        proposalId: preview.proposal_id,
        rootPath,
        name: preview.name,
        trackIds: preview.tracks.map((t) => t.track_id),
        approved: true,
        allowReplace: preview.existing_playlist ? confirmReplace : false,
      });
      setPreview(null);
      setConfirmReplace(false);
      setStatusMessage({
        kind: "success",
        text: `Saved ${res.playlist.rel_path} with ${res.track_count} track(s).`,
      });
      const playlistsRes = await window.musictrail.getPlaylists(rootPath);
      setSavedPlaylists(playlistsRes.playlists);
      const detail = await window.musictrail.getPlaylistEntries({
        rootPath,
        name: res.playlist.name,
      });
      setOpenedPlaylist(detail);
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to save playlist.",
      });
    }
  };

  const handleOpenPlaylist = async (name: string) => {
    if (!rootPath) return;
    try {
      const detail = await window.musictrail.getPlaylistEntries({
        rootPath,
        name,
      });
      setOpenedPlaylist(detail);
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to open playlist.",
      });
    }
  };

  const handleProviderChange = (nextProvider: LLMProviderName) => {
    testConnSeq.current += 1;
    commandSeq.current += 1;
    setAiProvider(nextProvider);
    setAiModel(llmStatus?.providers[nextProvider]?.default_model ?? "");
    setAiTesting(false);
    setAiSubmitting(false);
    setAiConnectionStatus("untested");
    setAiTestMessage(null);
    setAiError(null);
    setAiDecision(null);
  };

  const handleModelChange = (nextModel: string) => {
    testConnSeq.current += 1;
    commandSeq.current += 1;
    setAiModel(nextModel);
    setAiTesting(false);
    setAiSubmitting(false);
    setAiConnectionStatus("untested");
    setAiTestMessage(null);
    setAiError(null);
    setAiDecision(null);
  };

  const handleTestAiConnection = async () => {
    const reqId = ++testConnSeq.current;
    setAiTesting(true);
    setAiConnectionStatus("testing");
    setAiTestMessage(null);
    try {
      const res = await window.musictrail.testLlmConnection({
        provider: aiProvider,
        model: aiModel || undefined,
      });
      if (reqId !== testConnSeq.current) return;
      setAiConnectionStatus("connected");
      setAiTestMessage({
        kind: "success",
        text: `Connected to ${res.provider.toUpperCase()} (${res.model}).`,
      });
    } catch (err) {
      if (reqId !== testConnSeq.current) return;
      setAiConnectionStatus("error");
      setAiTestMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Connection test failed.",
      });
    } finally {
      if (reqId === testConnSeq.current) {
        setAiTesting(false);
      }
    }
  };

  const handleSubmitAiCommand = async () => {
    if (!aiCommand.trim()) return;
    const reqId = ++commandSeq.current;
    setAiSubmitting(true);
    setAiError(null);
    setAiDecision(null);
    try {
      const decision = await window.musictrail.submitLlmCommand({
        command: aiCommand,
        rootPath: rootPath || undefined,
        provider: aiProvider,
        model: aiModel || undefined,
      });
      if (reqId !== commandSeq.current) return;
      setAiDecision(decision);
    } catch (err) {
      if (reqId !== commandSeq.current) return;
      setAiError(err instanceof Error ? err.message : "Command analysis failed.");
    } finally {
      if (reqId === commandSeq.current) {
        setAiSubmitting(false);
      }
    }
  };

  const handleClearAiCommand = () => {
    commandSeq.current += 1;
    setAiSubmitting(false);
    setAiCommand("");
    setAiDecision(null);
    setAiError(null);
  };

  const selectedCount = useMemo(() => selectedIds.size, [selectedIds]);
  const activeKeyConfigured =
    llmStatus?.providers[aiProvider]?.key_configured ?? false;

  return (
    <div className="app-shell">
      <LibrarySelector
        rootPath={rootPath}
        backendReady={backendReady}
        backendError={backendError}
        scanning={scanning}
        onPickFolder={() => void handlePickFolder()}
        onRescan={() => void handleScan()}
      />

      <div style={{ padding: "12px 20px 0" }}>
        <CommandCenter
          backendReady={backendReady}
          activeProvider={aiProvider}
          activeModel={aiModel}
          keyConfigured={activeKeyConfigured}
          connectionStatus={aiConnectionStatus}
          command={aiCommand}
          submitting={aiSubmitting}
          decision={aiDecision}
          error={aiError}
          onCommandChange={setAiCommand}
          onSubmit={() => void handleSubmitAiCommand()}
          onClear={handleClearAiCommand}
        />
      </div>

      <main className="main-grid">
        <TrackTable
          rootPath={rootPath}
          tracks={tracks}
          artists={artists}
          selectedArtist={selectedArtist}
          searchQuery={searchQuery}
          selectedIds={selectedIds}
          targetCount={targetCount}
          scanSummary={scanSummary}
          statusMessage={statusMessage}
          onArtistChange={setSelectedArtist}
          onSearchChange={setSearchQuery}
          onSelectTopFiltered={handleSelectTopFiltered}
          onToggleTrack={toggleTrackSelection}
          onPlayTrack={(track) =>
            setCurrentTrack({
              track_id: track.track_id,
              title: track.title,
              artist: track.artist,
            })
          }
        />

        <aside className="sidebar-stack">
          <PlaylistBuilder
            rootPath={rootPath}
            playlistName={playlistName}
            targetCount={targetCount}
            selectedCount={selectedCount}
            onNameChange={handlePlaylistNameChange}
            onTargetCountChange={handleTargetCountChange}
            onPreview={() => void handlePreviewPlaylist()}
          >
            {preview && (
              <PlaylistPreview
                preview={preview}
                confirmReplace={confirmReplace}
                onConfirmReplaceChange={setConfirmReplace}
                onApprove={() => void handleApprovePlaylist()}
                onReject={() => void handleRejectPreview()}
              />
            )}
          </PlaylistBuilder>

          <SavedPlaylists
            playlists={savedPlaylists}
            openedPlaylist={openedPlaylist}
            onOpenPlaylist={(name) => void handleOpenPlaylist(name)}
            onPlayEntry={(entry) => setCurrentTrack(entry)}
          />

          <AISettings
            llmStatus={llmStatus}
            provider={aiProvider}
            model={aiModel}
            testing={aiTesting}
            testMessage={aiTestMessage}
            onProviderChange={handleProviderChange}
            onModelChange={handleModelChange}
            onTestConnection={() => void handleTestAiConnection()}
          />
        </aside>
      </main>

      <AudioPlayer
        currentTrack={currentTrack}
        audioUrl={
          currentTrack
            ? window.musictrail.getTrackAudioUrl(currentTrack.track_id)
            : undefined
        }
      />
    </div>
  );
}
