import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FolderOpen, ListMusic, Music2, Sparkles } from "lucide-react";
import { AISettings } from "./components/AISettings";
import { AudioPlayer, type RepeatMode } from "./components/AudioPlayer";
import {
  CommandCenter,
  type AssistantChatMessage,
} from "./components/CommandCenter";
import { DiscoverView, InboxAndOrganizeView } from "./components/DiscoverAndInboxViews";
import { LibrarySelector } from "./components/LibrarySelector";
import { PlaylistBuilder } from "./components/PlaylistBuilder";
import { PlaylistPreviewModal } from "./components/PlaylistPreviewModal";
import { SavedPlaylists } from "./components/SavedPlaylists";
import { Sidebar, type NavSection } from "./components/Sidebar";
import { TrackTable } from "./components/TrackTable";
import type {
  AnalysisProgress,
  ConversationItem,
  CurrentTrack,
  DiscoveredModel,
  LearnedPreference,
  LLMProviderName,
  LLMStatus,
  PendingApprovalRun,
  PlaybackCommand,
  PlaylistDetail,
  PlaylistPreview as PlaylistPreviewData,
  PlaylistStorageMode,
  SavedPlaylistSummary,
  ScanSummary,
  StatusMessage,
  TrackItem,
} from "./types";

const SECTION_TITLES: Record<NavSection, string> = {
  home: "Home",
  library: "My Library",
  artists: "Artists",
  albums: "Albums",
  recent: "Recently Added",
  playlists: "Playlists",
  discover: "Discover",
  inbox: "Music Inbox",
  unorganized: "Unorganized",
  assistant: "AI Assistant",
  settings: "Settings",
};

export function App() {
  const [activeSection, setActiveSection] = useState<NavSection>("home");
  const [backendReady, setBackendReady] = useState(false);
  const [backendError, setBackendError] = useState<string | null>(null);

  const [rootPath, setRootPath] = useState<string>(() => {
    return localStorage.getItem("musictrail:lastRootPath") || "";
  });
  const [scanning, setScanning] = useState(false);
  const [scanSummary, setScanSummary] = useState<ScanSummary | null>(null);
  const [allTracks, setAllTracks] = useState<TrackItem[]>([]);
  const [tracks, setTracks] = useState<TrackItem[]>([]);
  const [artists, setArtists] = useState<string[]>([]);
  const [selectedArtist, setSelectedArtist] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [playlistName, setPlaylistName] = useState<string>("Night Drive");
  const [targetCount, setTargetCount] = useState<string>("");
  const [storageMode, setStorageMode] = useState<PlaylistStorageMode>(() => {
    const saved = localStorage.getItem("musictrail:preferredStorageMode");
    return saved === "physical_folder" ? "physical_folder" : "reference";
  });
  const [includeM3u8, setIncludeM3u8] = useState<boolean>(true);
  const [preview, setPreview] = useState<PlaylistPreviewData | null>(null);
  const [modalPlaylistName, setModalPlaylistName] = useState<string>("Night Drive");
  const [confirmReplace, setConfirmReplace] = useState<boolean>(false);
  const [creatingPlaylist, setCreatingPlaylist] = useState<boolean>(false);
  const [modalError, setModalError] = useState<string | null>(null);

  const [savedPlaylists, setSavedPlaylists] = useState<SavedPlaylistSummary[]>([]);
  const [openedPlaylist, setOpenedPlaylist] = useState<PlaylistDetail | null>(null);
  const [statusMessage, setStatusMessage] = useState<StatusMessage | null>(null);

  // Playback state & queue
  const [currentTrack, setCurrentTrack] = useState<CurrentTrack | null>(null);
  const [pendingPlaybackCommand, setPendingPlaybackCommand] =
    useState<PlaybackCommand | null>(null);
  const [playQueue, setPlayQueue] = useState<CurrentTrack[]>([]);
  const [shuffle, setShuffle] = useState<boolean>(false);
  const [repeatMode, setRepeatMode] = useState<RepeatMode>("off");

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
  const [aiMessages, setAiMessages] = useState<AssistantChatMessage[]>([]);
  const [aiError, setAiError] = useState<string | null>(null);
  const [agentThreadId, setAgentThreadId] = useState<string>(() => "default");
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<PendingApprovalRun[]>([]);
  const [resolvingApprovalIds, setResolvingApprovalIds] = useState<Set<string>>(new Set());
  const [resolvedApprovalIds, setResolvedApprovalIds] = useState<Set<string>>(new Set());
  const [selectedMood, setSelectedMood] = useState<string>("");
  const [selectedActivity, setSelectedActivity] = useState<string>("");
  const [analysisProgress, setAnalysisProgress] = useState<AnalysisProgress | null>(null);
  const [analysisStats, setAnalysisStats] = useState<{
    total_tracks: number;
    locally_analyzed: number;
    cloud_enriched: number;
    unknown_language: number;
    failed_tracks: number;
    remaining_tracks: number;
  } | null>(null);
  const [cloudEnrichment, setCloudEnrichment] = useState<boolean>(false);
  const [learnedPrefs, setLearnedPrefs] = useState<LearnedPreference[]>([]);
  const [availableModels, setAvailableModels] = useState<DiscoveredModel[]>([]);
  const [fetchingModels, setFetchingModels] = useState<boolean>(false);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [savingPrefs, setSavingPrefs] = useState<boolean>(false);
  const testConnSeq = useRef<number>(0);
  const commandSeq = useRef<number>(0);

  const invalidatePreview = useCallback(
    (reason?: string) => {
      previewRequestSeq.current += 1;
      if (preview) {
        void window.musictrail.rejectProposal(preview.proposal_id).catch(() => { });
        setPreview(null);
        setConfirmReplace(false);
        setModalError(null);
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
    search = searchQuery,
    mood = selectedMood,
    activity = selectedActivity
  ) => {
    const [filteredRes, fullRes, playlistsRes] = await Promise.all([
      window.musictrail.getTracks({
        rootPath: targetRoot,
        artist: artistFilter || undefined,
        search: search || undefined,
        mood: mood || undefined,
        activity: activity || undefined,
      }),
      window.musictrail.getTracks({ rootPath: targetRoot }),
      window.musictrail.getPlaylists(targetRoot),
    ]);
    setTracks(filteredRes.tracks);
    setArtists(filteredRes.artists);
    setAllTracks(fullRes.tracks);
    setSavedPlaylists(playlistsRes.playlists);
    if (window.musictrail.getAnalysisStats) {
      void window.musictrail
        .getAnalysisStats(targetRoot)
        .then(setAnalysisStats)
        .catch(() => { });
    }
  };

  const refreshConversationsAndApprovals = async () => {
    if (window.musictrail.listConversations) {
      try {
        const res = await window.musictrail.listConversations();
        setConversations(res.conversations);
        if (res.active?.thread_id) {
          setAgentThreadId(res.active.thread_id);
        }
      } catch { /* ignore */ }
    }
    if (window.musictrail.getPendingApprovals) {
      try {
        const res = await window.musictrail.getPendingApprovals();
        setPendingApprovals(res.pending);
      } catch (err) {
        setAiError(err instanceof Error ? err.message : "Failed to retrieve pending approvals.");
      }
    }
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
      .catch(() => { });

    void refreshConversationsAndApprovals();
    if (window.musictrail.getLearnedPreferences) {
      void window.musictrail
        .getLearnedPreferences()
        .then((res) => setLearnedPrefs(res.preferences))
        .catch(() => { });
    }
    if (window.musictrail.getAnalysisStatus) {
      void window.musictrail
        .getAnalysisStatus()
        .then((st) => setAnalysisProgress(st))
        .catch(() => { });
    }

    if (rootPath) {
      void loadLibraryData(rootPath).catch(() => { });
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
        mood: selectedMood || undefined,
        activity: selectedActivity || undefined,
      })
      .then((res) => {
        setTracks(res.tracks);
        setArtists(res.artists);
      })
      .catch(() => { });
  }, [backendReady, rootPath, selectedArtist, searchQuery, selectedMood, selectedActivity]);

  useEffect(() => {
    if (!backendReady || !analysisProgress || analysisProgress.status !== "running") return;
    const timer = setInterval(() => {
      void window.musictrail
        .getAnalysisStatus?.()
        .then((st) => {
          setAnalysisProgress(st);
          if (st.status === "completed" && rootPath) {
            void loadLibraryData(rootPath).catch(() => { });
          }
        })
        .catch(() => { });
    }, 1000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [backendReady, analysisProgress?.status, rootPath]);

  const handlePickFolder = async () => {
    const chosen = await window.musictrail.pickFolder();
    if (!chosen) return;
    invalidatePreview();
    setRootPath(chosen);
    localStorage.setItem("musictrail:lastRootPath", chosen);
    setSelectedIds(new Set());
    setOpenedPlaylist(null);
    await handleScan(chosen);
    setActiveSection("library");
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

  const handlePlaylistNameChange = (name: string) => {
    invalidatePreview("Playlist name changed. Please generate a fresh playlist preview.");
    setPlaylistName(name);
  };

  const handleTargetCountChange = (count: string) => {
    invalidatePreview("Target count changed. Please generate a fresh playlist preview.");
    setTargetCount(count);
  };

  const requestPlaylistPreview = async (
    nameOverride?: string,
    idsOverride?: string[],
    storageModeOverride?: PlaylistStorageMode,
    includeM3u8Override?: boolean
  ) => {
    if (!rootPath) return;
    const ids = idsOverride ?? Array.from(selectedIds);
    if (ids.length === 0) {
      setStatusMessage({
        kind: "error",
        text: "Select at least 1 track before previewing a playlist.",
      });
      return;
    }
    const effectiveName = (nameOverride ?? playlistName).trim() || "New Playlist";
    const effectiveMode = storageModeOverride ?? storageMode;
    const effectiveIncludeM3u8 = includeM3u8Override ?? includeM3u8;
    const parsedTarget = Number.parseInt(targetCount, 10);
    const effectiveTarget =
      Number.isFinite(parsedTarget) && parsedTarget >= 1 ? parsedTarget : ids.length;

    const requestId = ++previewRequestSeq.current;
    setStatusMessage(null);
    setModalError(null);
    setConfirmReplace(false);
    try {
      const res = await window.musictrail.previewPlaylist({
        rootPath,
        name: effectiveName,
        trackIds: ids,
        targetCount: effectiveTarget,
        storageMode: effectiveMode,
        includeM3u8: effectiveIncludeM3u8,
      });
      if (requestId !== previewRequestSeq.current) {
        void window.musictrail.rejectProposal(res.proposal_id).catch(() => { });
        return;
      }
      setPlaylistName(res.name);
      setModalPlaylistName(res.name);
      setPreview(res);
    } catch (err) {
      if (requestId !== previewRequestSeq.current) return;
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Preview failed.",
      });
    }
  };

  const handleStorageModeChange = async (nextMode: PlaylistStorageMode) => {
    setStorageMode(nextMode);
    localStorage.setItem("musictrail:preferredStorageMode", nextMode);
    if (preview) {
      await window.musictrail.rejectProposal(preview.proposal_id).catch(() => { });
      await requestPlaylistPreview(modalPlaylistName, undefined, nextMode, includeM3u8);
    }
  };

  const handleIncludeM3u8Change = async (checked: boolean) => {
    setIncludeM3u8(checked);
    if (preview && storageMode === "physical_folder") {
      await window.musictrail.rejectProposal(preview.proposal_id).catch(() => { });
      await requestPlaylistPreview(modalPlaylistName, undefined, storageMode, checked);
    }
  };

  const handleRemoveTrackFromModal = async (trackId: string) => {
    const nextIds = Array.from(selectedIds).filter((id) => id !== trackId);
    setSelectedIds(new Set(nextIds));
    if (nextIds.length === 0) {
      if (preview) {
        await window.musictrail.rejectProposal(preview.proposal_id).catch(() => { });
      }
      setPreview((prev) => (prev ? { ...prev, tracks: [], matched_count: 0 } : null));
      return;
    }
    await requestPlaylistPreview(modalPlaylistName, nextIds);
  };

  const handleEditSelection = () => {
    if (preview) {
      void window.musictrail.rejectProposal(preview.proposal_id).catch(() => { });
    }
    setPreview(null);
    setConfirmReplace(false);
    setModalError(null);
  };

  const handleRejectPreview = async () => {
    const wasReplace = Boolean(preview?.existing_playlist);
    const plName = preview?.name ?? playlistName;
    if (preview) {
      await window.musictrail.rejectProposal(preview.proposal_id).catch(() => { });
    }
    setPreview(null);
    setConfirmReplace(false);
    setModalError(null);
    setStatusMessage({
      kind: "warning",
      text: wasReplace
        ? `Existing playlist replacement cancelled. Existing playlist '${plName}' was preserved unchanged.`
        : "New playlist creation cancelled. No files were written.",
    });
  };

  const handleApprovePlaylist = async () => {
    if (!rootPath || !preview || preview.tracks.length === 0) return;
    if (preview.existing_playlist && !confirmReplace) {
      setModalError("Please confirm replacing the existing playlist before approving.");
      return;
    }

    setCreatingPlaylist(true);
    setModalError(null);
    try {
      const res = await window.musictrail.createPlaylist({
        proposalId: preview.proposal_id,
        rootPath,
        name: preview.name,
        trackIds: preview.tracks.map((t) => t.track_id),
        storageMode: preview.storage_mode,
        includeM3u8: preview.include_m3u8,
        approved: true,
        allowReplace: preview.existing_playlist ? confirmReplace : false,
      });
      const wasReplace = preview.existing_playlist;
      setPreview(null);
      setConfirmReplace(false);
      let successText: string;
      if (wasReplace) {
        successText = `Playlist '${res.playlist.name}' was successfully replaced.`;
      } else if (res.storage_mode === "physical_folder") {
        successText = `Playlist '${res.playlist.name}' was successfully copied to ${res.playlist.rel_path} (${res.track_count} track(s)).`;
      } else {
        successText = `Saved ${res.playlist.rel_path} with ${res.track_count} track(s).`;
      }
      setStatusMessage({
        kind: "success",
        text: successText,
      });
      const playlistsRes = await window.musictrail.getPlaylists(rootPath);
      setSavedPlaylists(playlistsRes.playlists);
      const detail = await window.musictrail.getPlaylistEntries({
        rootPath,
        name: res.playlist.name,
      });
      setOpenedPlaylist(detail);
      setActiveSection("playlists");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Unknown error";
      setModalError(`Playlist creation failed: ${msg}`);
    } finally {
      setCreatingPlaylist(false);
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

  const handleOpenPlaylistsFolder = async () => {
    if (!rootPath) return;
    try {
      await window.musictrail.openPlaylistsFolder(rootPath);
    } catch (err) {
      setStatusMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Could not open Playlists folder.",
      });
    }
  };

  // Playback queue controls
  const startPlayback = (track: CurrentTrack, queueSource: CurrentTrack[]) => {
    setPlayQueue(queueSource);
    setCurrentTrack(track);
  };

  const currentQueueIndex = useMemo(() => {
    if (!currentTrack) return -1;
    return playQueue.findIndex((t) => t.track_id === currentTrack.track_id);
  }, [currentTrack, playQueue]);

  const handlePrevTrack = () => {
    if (playQueue.length === 0 || currentQueueIndex < 0) return;
    const prevIdx =
      currentQueueIndex > 0 ? currentQueueIndex - 1 : playQueue.length - 1;
    setCurrentTrack(playQueue[prevIdx]);
  };

  const handleNextTrack = () => {
    if (playQueue.length === 0 || currentQueueIndex < 0) return;
    if (shuffle && playQueue.length > 1) {
      let randIdx = currentQueueIndex;
      while (randIdx === currentQueueIndex) {
        randIdx = Math.floor(Math.random() * playQueue.length);
      }
      setCurrentTrack(playQueue[randIdx]);
      return;
    }
    const nextIdx = (currentQueueIndex + 1) % playQueue.length;
    setCurrentTrack(playQueue[nextIdx]);
  };

  const handleTrackEnded = () => {
    if (playQueue.length === 0 || currentQueueIndex < 0) return;
    if (currentQueueIndex < playQueue.length - 1 || repeatMode === "all" || shuffle) {
      handleNextTrack();
    }
  };

  // Derived Artists, Albums, and Recently Added views from real backend data
  const artistStats = useMemo(() => {
    const map = new Map<string, number>();
    for (const t of allTracks) {
      map.set(t.artist, (map.get(t.artist) ?? 0) + 1);
    }
    return Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [allTracks]);

  const albumStats = useMemo(() => {
    const map = new Map<string, { artist: string; count: number }>();
    for (const t of allTracks) {
      const existing = map.get(t.album);
      if (existing) {
        existing.count += 1;
      } else {
        map.set(t.album, { artist: t.artist, count: 1 });
      }
    }
    return Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [allTracks]);

  const recentTracks = useMemo(() => {
    return [...allTracks].sort((a, b) => b.mtime_ns - a.mtime_ns).slice(0, 50);
  }, [allTracks]);

  // Stage 2 AI handlers
  const handleProviderChange = (nextProvider: LLMProviderName) => {
    testConnSeq.current += 1;
    commandSeq.current += 1;
    setAiProvider(nextProvider);
    setAiModel(llmStatus?.providers[nextProvider]?.default_model ?? "");
    setAvailableModels([]);
    setModelsError(null);
    setAiTesting(false);
    setAiSubmitting(false);
    setAiConnectionStatus("untested");
    setAiTestMessage(null);
    setAiError(null);
  };

  const handleFetchModels = async () => {
    setFetchingModels(true);
    setModelsError(null);
    try {
      const res = await window.musictrail.getLlmModels(aiProvider);
      setAvailableModels(res.models);
    } catch (err) {
      setModelsError(
        err instanceof Error ? err.message : "Failed to fetch provider models."
      );
    } finally {
      setFetchingModels(false);
    }
  };

  const handleSaveAiPreferences = async () => {
    setSavingPrefs(true);
    setAiTestMessage(null);
    try {
      const res = await window.musictrail.saveLlmPreferences({
        provider: aiProvider,
        model: aiModel,
      });
      const freshStatus = await window.musictrail.getLlmStatus();
      setLlmStatus(freshStatus);
      setAiTestMessage({
        kind: "success",
        text: `Saved preferences: ${res.provider.toUpperCase()} (${res.model || "default"}).`,
      });
    } catch (err) {
      setAiTestMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to save preferences.",
      });
    } finally {
      setSavingPrefs(false);
    }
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

  const handleSubmitAiCommand = async (overrideCommand?: string) => {
    const trimmed = (overrideCommand ?? aiCommand).trim();
    if (!trimmed) return;
    const reqId = ++commandSeq.current;
    const userMsgId = `u-${Date.now()}-${reqId}`;
    setAiMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", text: trimmed },
    ]);
    if (!overrideCommand) setAiCommand("");
    setAiSubmitting(true);
    setAiError(null);
    try {
      const result = await window.musictrail.runAgentCommand({
        command: trimmed,
        rootPath: rootPath || undefined,
        provider: aiProvider,
        model: aiModel || undefined,
        threadId: agentThreadId,
        inputType: "text",
      });
      if (reqId !== commandSeq.current) return;

      const assistantMsgId = `a-${result.run_id}`;
      setAiMessages((prev) => [
        ...prev,
        {
          id: assistantMsgId,
          role: "assistant",
          text: result.assistant_message,
          result,
        },
      ]);

      if (result.playback_command) {
        const cmd = result.playback_command;
        if (cmd.action === "play" && cmd.track) {
          setPlayQueue(result.tracks.length > 0 ? result.tracks : [cmd.track]);
          setCurrentTrack(cmd.track);
        } else if (cmd.action === "next") {
          handleNextTrack();
        } else if (cmd.action === "previous") {
          handlePrevTrack();
        }
        setPendingPlaybackCommand(cmd);
      }
      if (
        result.selected_track_ids.length > 0 ||
        result.activity.selected_action === "update_selection"
      ) {
        setSelectedIds(new Set(result.selected_track_ids));
      }
      if (result.playlist_proposal_request) {
        await requestPlaylistPreview(
          result.playlist_proposal_request.name,
          result.playlist_proposal_request.track_ids
        );
      }
      await refreshConversationsAndApprovals();
    } catch (err) {
      if (reqId !== commandSeq.current) return;
      const raw = err instanceof Error ? err.message : "Command execution failed.";
      const cleaned = raw.replace(/^Error invoking remote method '[^']+':\s*(Error:\s*)?/i, "");
      setAiError(cleaned);
    } finally {
      if (reqId === commandSeq.current) {
        setAiSubmitting(false);
      }
    }
  };

  const handlePlaybackAck = async (ack: {
    requestId: string;
    status: "playing" | "paused" | "failed";
    track?: CurrentTrack | null;
    error?: string;
  }) => {
    setPendingPlaybackCommand((prev) =>
      prev?.request_id === ack.requestId ? null : prev
    );
    try {
      const ackRes = await window.musictrail.acknowledgePlayback({
        threadId: agentThreadId,
        requestId: ack.requestId,
        status: ack.status,
        track: ack.track ?? currentTrack,
        error: ack.error,
      });
      setAiMessages((prev) =>
        prev.map((m) => {
          if (m.result?.playback_command?.request_id !== ack.requestId) return m;
          return {
            ...m,
            text: ackRes.message,
            result: {
              ...m.result,
              activity: {
                ...m.result.activity,
                execution_status: ackRes.execution_status,
                goal_satisfied: ackRes.goal_satisfied,
                observations: [...m.result.activity.observations, ackRes.message],
              },
            },
          };
        })
      );
    } catch {
      // Ignore stale ack errors
    }
  };

  const handleClearAiCommand = () => {
    commandSeq.current += 1;
    setAiSubmitting(false);
    setAiCommand("");
    setAiMessages([]);
    setAiError(null);
  };

  const selectedCount = useMemo(() => selectedIds.size, [selectedIds]);
  const activeKeyConfigured =
    llmStatus?.providers[aiProvider]?.key_configured ?? false;

  const renderEmptyOnboarding = () => (
    <section className="empty-hero" data-testid="empty-onboarding">
      <div className="brand-icon" style={{ width: 44, height: 44 }}>
        <Music2 size={22} />
      </div>
      <h2>Welcome to MusicTrail AI</h2>
      <p className="muted" style={{ fontSize: 14, lineHeight: 1.5, margin: 0 }}>
        Select a local music folder to index your library read-only, play tracks
        with full seeking, and create UTF-8 M3U8 playlists with explicit approval.
      </p>
      <div className="banner" style={{ width: "100%" }}>
        <strong>Supported Audio Formats:</strong> MP3, FLAC, WAV, OGG, OPUS
        <div className="muted" style={{ marginTop: 4 }}>
          Unsupported formats (such as M4A/AAC/WMA) and corrupted files are
          reported transparently without modifying your collection.
        </div>
      </div>
      <button
        type="button"
        className="primary"
        disabled={!backendReady || scanning}
        onClick={() => void handlePickFolder()}
      >
        <FolderOpen size={16} />
        <span>Select Music Folder</span>
      </button>
    </section>
  );

  return (
    <div className="app-layout">
      <Sidebar
        activeSection={activeSection}
        backendReady={backendReady}
        backendError={backendError}
        onSelectSection={setActiveSection}
      />

      <div className="workspace-area">
        <LibrarySelector
          sectionTitle={SECTION_TITLES[activeSection]}
          rootPath={rootPath}
          backendReady={backendReady}
          scanning={scanning}
          onPickFolder={() => void handlePickFolder()}
          onRescan={() => void handleScan()}
        />

        <div className="content-scroll">
          {activeSection === "home" && (
            <>
              {!rootPath ? (
                renderEmptyOnboarding()
              ) : (
                <>
                  <div className="cards-grid">
                    <div className="stat-card">
                      <span className="muted">Indexed Tracks</span>
                      <span className="stat-val">{allTracks.length}</span>
                    </div>
                    <div className="stat-card">
                      <span className="muted">Artists</span>
                      <span className="stat-val">{artistStats.length}</span>
                    </div>
                    <div className="stat-card">
                      <span className="muted">Albums</span>
                      <span className="stat-val">{albumStats.length}</span>
                    </div>
                    <div className="stat-card">
                      <span className="muted">Saved Playlists</span>
                      <span className="stat-val">{savedPlaylists.length}</span>
                    </div>
                  </div>
                  <div className="button-row">
                    <button
                      type="button"
                      className="primary"
                      onClick={() => setActiveSection("library")}
                    >
                      Browse My Library
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveSection("playlists")}
                    >
                      <ListMusic size={15} />
                      <span>Manage Playlists</span>
                    </button>
                    <button
                      type="button"
                      className="ai-btn"
                      onClick={() => setActiveSection("assistant")}
                    >
                      <Sparkles size={15} />
                      <span>Open AI Assistant</span>
                    </button>
                  </div>
                </>
              )}
            </>
          )}

          {activeSection === "library" &&
            (!rootPath ? (
              renderEmptyOnboarding()
            ) : (
              <TrackTable
                rootPath={rootPath}
                scanning={scanning}
                tracks={tracks}
                artists={artists}
                selectedArtist={selectedArtist}
                selectedMood={selectedMood}
                selectedActivity={selectedActivity}
                searchQuery={searchQuery}
                selectedIds={selectedIds}
                currentTrackId={currentTrack?.track_id}
                scanSummary={scanSummary}
                statusMessage={statusMessage}
                onArtistChange={setSelectedArtist}
                onMoodChange={setSelectedMood}
                onActivityChange={setSelectedActivity}
                onSearchChange={setSearchQuery}
                onToggleTrack={toggleTrackSelection}
                onClearSelection={() => {
                  invalidatePreview();
                  setSelectedIds(new Set());
                }}
                onOpenPlaylistModal={() => void requestPlaylistPreview()}
                onPlayTrack={(track) => startPlayback(track, tracks)}
                onEditTrackMoods={(track, moods) => {
                  void window.musictrail
                    .updateTrackMoods?.({ trackId: track.track_id, moods })
                    .then(() => {
                      if (rootPath) void loadLibraryData(rootPath);
                    })
                    .catch(() => { });
                }}
              />
            ))}

          {activeSection === "artists" &&
            (!rootPath ? (
              renderEmptyOnboarding()
            ) : (
              <section className="panel">
                <div className="panel-header">
                  <h3>Artists ({artistStats.length})</h3>
                </div>
                <div className="card-body">
                  {artistStats.length === 0 ? (
                    <span className="muted">No artists indexed yet.</span>
                  ) : (
                    <div className="cards-grid">
                      {artistStats.map(([artist, count]) => (
                        <button
                          key={artist}
                          type="button"
                          className="list-item"
                          onClick={() => {
                            setSelectedArtist(artist);
                            setSearchQuery("");
                            setActiveSection("library");
                          }}
                        >
                          <span style={{ fontWeight: 500 }}>{artist}</span>
                          <span className="muted">{count} track(s)</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </section>
            ))}

          {activeSection === "albums" &&
            (!rootPath ? (
              renderEmptyOnboarding()
            ) : (
              <section className="panel">
                <div className="panel-header">
                  <h3>Albums ({albumStats.length})</h3>
                </div>
                <div className="card-body">
                  {albumStats.length === 0 ? (
                    <span className="muted">No albums indexed yet.</span>
                  ) : (
                    <div className="cards-grid">
                      {albumStats.map(([album, info]) => (
                        <button
                          key={album}
                          type="button"
                          className="list-item"
                          onClick={() => {
                            setSelectedArtist("");
                            setSearchQuery(album);
                            setActiveSection("library");
                          }}
                        >
                          <div style={{ textAlign: "left" }}>
                            <div style={{ fontWeight: 500 }}>{album}</div>
                            <div className="muted">{info.artist}</div>
                          </div>
                          <span className="muted">{info.count}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </section>
            ))}

          {activeSection === "recent" &&
            (!rootPath ? (
              renderEmptyOnboarding()
            ) : (
              <section className="panel">
                <div className="panel-header">
                  <h3>Recently Added ({recentTracks.length})</h3>
                </div>
                <div className="card-body">
                  {recentTracks.length === 0 ? (
                    <span className="muted">No tracks indexed yet.</span>
                  ) : (
                    recentTracks.map((t) => (
                      <div key={t.track_id} className="list-item">
                        <div>
                          <div style={{ fontWeight: 500 }}>{t.title}</div>
                          <div className="muted">
                            {t.artist} • {t.album}
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => startPlayback(t, recentTracks)}
                        >
                          Play
                        </button>
                      </div>
                    ))
                  )}
                </div>
              </section>
            ))}

          {activeSection === "playlists" &&
            (!rootPath ? (
              renderEmptyOnboarding()
            ) : (
              <>
                {statusMessage && (
                  <div className={`banner ${statusMessage.kind}`} role="status">
                    {statusMessage.text}
                  </div>
                )}
                <PlaylistBuilder
                  rootPath={rootPath}
                  playlistName={playlistName}
                  targetCount={targetCount}
                  selectedCount={selectedCount}
                  onNameChange={handlePlaylistNameChange}
                  onTargetCountChange={handleTargetCountChange}
                  onPreview={() => void requestPlaylistPreview()}
                />
                <SavedPlaylists
                  rootPath={rootPath}
                  playlists={savedPlaylists}
                  openedPlaylist={openedPlaylist}
                  onOpenPlaylist={(name) => void handleOpenPlaylist(name)}
                  onOpenFolder={() => void handleOpenPlaylistsFolder()}
                  onPlayEntry={(entry) =>
                    startPlayback(entry, [entry])
                  }
                />
              </>
            ))}

          {activeSection === "discover" && <DiscoverView rootPath={rootPath} />}

          {activeSection === "inbox" && (
            <InboxAndOrganizeView
              rootPath={rootPath}
              mode="inbox"
              onLibraryUpdated={() => {
                if (rootPath) void loadLibraryData(rootPath);
              }}
            />
          )}

          {activeSection === "unorganized" && (
            <InboxAndOrganizeView
              rootPath={rootPath}
              mode="unorganized"
              onLibraryUpdated={() => {
                if (rootPath) void loadLibraryData(rootPath);
              }}
            />
          )}

          {activeSection === "assistant" && (
            <CommandCenter
              backendReady={backendReady}
              activeProvider={aiProvider}
              activeModel={aiModel}
              keyConfigured={activeKeyConfigured}
              connectionStatus={aiConnectionStatus}
              command={aiCommand}
              submitting={aiSubmitting}
              messages={aiMessages}
              selectedTrackIds={selectedIds}
              error={aiError}
              onCommandChange={setAiCommand}
              onSubmit={(overrideCmd) => void handleSubmitAiCommand(overrideCmd)}
              onClear={handleClearAiCommand}
              onPlayTrack={(track, queue) => startPlayback(track, queue)}
              onAddTrackToPlaylist={(trackId) => {
                setSelectedIds((prev) => {
                  const next = new Set(prev);
                  if (next.has(trackId)) next.delete(trackId);
                  else next.add(trackId);
                  return next;
                });
              }}
              onOpenPlaylist={(name) => {
                void handleOpenPlaylist(name);
                setActiveSection("playlists");
              }}
              conversations={conversations}
              activeThreadId={agentThreadId}
              pendingApprovals={pendingApprovals}
              rootPath={rootPath}
              onStop={() => {
                commandSeq.current += 1;
                setAiSubmitting(false);
              }}
              onOpenSettings={() => setActiveSection("settings")}
              onContinueAction={(args) => {
                setAiError(null);
                setAiSubmitting(true);
                void window.musictrail
                  .continueAgentRun?.(args)
                  .then((res) => {
                    if (!res) return;
                    setAiMessages((prev) => [
                      ...prev,
                      {
                        id: `cont-${Date.now()}`,
                        role: "assistant",
                        text: res.assistant_message,
                        result: res,
                      },
                    ]);
                  })
                  .catch((err) => {
                    setAiError(err instanceof Error ? err.message : "Continuation action failed.");
                  })
                  .finally(() => setAiSubmitting(false));
              }}
              onNewConversation={() => {
                void window.musictrail
                  .createConversation?.("New Conversation")
                  .then((res) => {
                    setAgentThreadId(res.conversation.thread_id);
                    setAiMessages([]);
                    void refreshConversationsAndApprovals();
                  })
                  .catch(() => { });
              }}
              onSelectConversation={(tid) => {
                void window.musictrail
                  .activateConversation?.(tid)
                  .then(() => {
                    setAgentThreadId(tid);
                    setAiMessages([]);
                    void refreshConversationsAndApprovals();
                  })
                  .catch(() => { });
              }}
              onDeleteConversation={(tid) => {
                void window.musictrail
                  .deleteConversation?.(tid)
                  .then(() => void refreshConversationsAndApprovals())
                  .catch(() => { });
              }}
              onResumeApproval={(run, decision, options) => {
                setAiError(null);
                setResolvingApprovalIds((prev) => new Set(prev).add(run.run_id));
                void window.musictrail
                  .resumeAgentRun?.({
                    threadId: run.thread_id,
                    runId: run.run_id,
                    decision,
                    ...(decision === "approve" && run.pending_approval?.existing_conflict ? { allowReplace: true } : {}),
                    modifiedMoods: options?.modifiedMoods,
                    modifiedLanguage: options?.modifiedLanguage,
                  })
                  .then((res) => {
                    if (res.execution_status === "failed") {
                      setAiError(res.assistant_message);
                    } else {
                      setResolvedApprovalIds((prev) => new Set(prev).add(run.run_id));
                      setAiMessages((prev) => [
                        ...prev,
                        { id: `resume-${Date.now()}`, role: "assistant", text: res.assistant_message },
                      ]);
                    }
                    void refreshConversationsAndApprovals();
                    if (rootPath) void loadLibraryData(rootPath);
                  })
                  .catch((err) => {
                    setAiError(err instanceof Error ? err.message : "Approval resumption failed.");
                    void refreshConversationsAndApprovals();
                  })
                  .finally(() => {
                    setResolvingApprovalIds((prev) => {
                      const next = new Set(prev);
                      next.delete(run.run_id);
                      return next;
                    });
                  });
              }}
              resolvingApprovalIds={resolvingApprovalIds}
              resolvedApprovalIds={resolvedApprovalIds}
              onTrackFeedback={(track, feedbackType) => {
                void window.musictrail
                  .submitTrackFeedback?.({
                    trackId: track.track_id,
                    feedbackType,
                  })
                  .catch(() => { });
              }}
              onEditTrackMoods={(track, moods) => {
                void window.musictrail
                  .updateTrackMoods?.({ trackId: track.track_id, moods })
                  .then(() => {
                    if (rootPath) void loadLibraryData(rootPath);
                  })
                  .catch(() => { });
              }}
            />
          )}

          {activeSection === "settings" && (
            <>
              <section className="panel">
                <div className="panel-header">
                  <h3>Music Library Location</h3>
                </div>
                <div className="card-body">
                  <div className="muted">
                    Current folder:{" "}
                    <code>{rootPath || "No folder selected"}</code>
                  </div>
                  <div className="button-row">
                    <button
                      type="button"
                      onClick={() => void handlePickFolder()}
                      disabled={!backendReady || scanning}
                    >
                      Change Music Folder
                    </button>
                  </div>
                </div>
              </section>

              <AISettings
                llmStatus={llmStatus}
                provider={aiProvider}
                model={aiModel}
                availableModels={availableModels}
                fetchingModels={fetchingModels}
                modelsError={modelsError}
                testing={aiTesting}
                savingPrefs={savingPrefs}
                testMessage={aiTestMessage}
                onProviderChange={handleProviderChange}
                onModelChange={handleModelChange}
                rootPath={rootPath}
                analysisProgress={analysisProgress}
                analysisStats={analysisStats}
                cloudEnrichment={cloudEnrichment}
                learnedPrefs={learnedPrefs}
                onStartAnalysis={(mode) => {
                  if (!rootPath) return;
                  void window.musictrail
                    .startAnalysis?.({
                      rootPath,
                      mode,
                      cloudEnrichment: mode === "enrich_missing" ? true : cloudEnrichment,
                    })
                    .then((st) => setAnalysisProgress(st))
                    .catch(() => { });
                }}
                onPauseAnalysis={() => {
                  void window.musictrail.pauseAnalysis?.().then(setAnalysisProgress).catch(() => { });
                }}
                onResumeAnalysis={() => {
                  void window.musictrail.resumeAnalysis?.().then(setAnalysisProgress).catch(() => { });
                }}
                onCancelAnalysis={() => {
                  void window.musictrail.cancelAnalysis?.().then(setAnalysisProgress).catch(() => { });
                }}
                onToggleCloudEnrichment={setCloudEnrichment}
                onResetPreferences={() => {
                  void window.musictrail
                    .resetLearnedPreferences?.()
                    .then(() => setLearnedPrefs([]))
                    .catch(() => { });
                }}
                onResetAutoClassifications={() => {
                  void window.musictrail
                    .resetAutoClassifications?.()
                    .then(() => {
                      if (rootPath) void loadLibraryData(rootPath);
                    })
                    .catch(() => { });
                }}
                onFetchModels={() => void handleFetchModels()}
                onSavePreferences={() => void handleSaveAiPreferences()}
                onTestConnection={() => void handleTestAiConnection()}
              />
            </>
          )}
        </div>
      </div>

      {preview && (
        <PlaylistPreviewModal
          preview={preview}
          editableName={modalPlaylistName}
          storageMode={storageMode}
          includeM3u8={includeM3u8}
          confirmReplace={confirmReplace}
          creating={creatingPlaylist}
          validationError={modalError}
          onNameChange={(next) => {
            setModalPlaylistName(next);
            setPlaylistName(next);
          }}
          onStorageModeChange={(mode) => void handleStorageModeChange(mode)}
          onIncludeM3u8Change={(checked) => void handleIncludeM3u8Change(checked)}
          onRefreshPreview={() => void requestPlaylistPreview(modalPlaylistName)}
          onRemoveTrack={(id) => void handleRemoveTrackFromModal(id)}
          onConfirmReplaceChange={setConfirmReplace}
          onApprove={() => void handleApprovePlaylist()}
          onEditSelection={handleEditSelection}
          onReject={() => void handleRejectPreview()}
        />
      )}

      <AudioPlayer
        currentTrack={currentTrack}
        audioUrl={
          currentTrack
            ? window.musictrail.getTrackAudioUrl(currentTrack.track_id)
            : undefined
        }
        pendingPlaybackCommand={pendingPlaybackCommand}
        hasPrev={playQueue.length > 1}
        hasNext={playQueue.length > 1}
        shuffle={shuffle}
        repeatMode={repeatMode}
        onPrev={handlePrevTrack}
        onNext={handleNextTrack}
        onEnded={handleTrackEnded}
        onToggleShuffle={() => setShuffle((s) => !s)}
        onCycleRepeat={() =>
          setRepeatMode((m) =>
            m === "off" ? "all" : m === "all" ? "one" : "off"
          )
        }
        onPlaybackAck={(ack) => void handlePlaybackAck(ack)}
      />
    </div>
  );
}
