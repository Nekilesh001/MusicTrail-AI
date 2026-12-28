import { contextBridge, ipcRenderer } from "electron";

export interface TrackItem {
  track_id: string;
  library_id: number;
  rel_path: string;
  title: string;
  artist: string;
  album: string;
  duration_sec: number;
  fmt: string;
  file_size: number;
  mtime_ns: number;
}

export interface ScanSummary {
  library_id: number;
  root_path: string;
  total_files_discovered: number;
  audio_files_discovered: number;
  tracks_indexed: number;
  artists: string[];
  unsupported_files: Array<{ rel_path: string; ext: string }>;
  corrupt_files: Array<{ rel_path: string; error: string }>;
  permission_errors: Array<{ path: string; reason: string }>;
  skipped_items: Array<{ path: string; reason: string }>;
  duration_ms: number;
}

export interface PlaylistPreview {
  proposal_id: string;
  name: string;
  target_rel_path: string;
  operation_type: "create_playlist" | "replace_playlist";
  existing_playlist: boolean;
  allow_replace: boolean;
  requested_count: number;
  matched_count: number;
  shortfall: number;
  options: string[];
  tracks: TrackItem[];
  status: string;
  created_at: string;
  expires_at: string;
}

export interface SavedPlaylistSummary {
  name: string;
  rel_path: string;
  updated_at: string | null;
}

export interface PlaylistDetail {
  name: string;
  rel_path: string;
  entries: Array<{
    entry_path: string;
    rel_path: string;
    exists: boolean;
    within_root: boolean;
    track_id: string | null;
    title: string;
    artist: string;
    duration_sec: number;
  }>;
  total_entries: number;
  valid_entries: number;
}

contextBridge.exposeInMainWorld("musictrail", {
  getBackendStatus: (): Promise<{ ready: boolean; error: string | null }> =>
    ipcRenderer.invoke("musictrail:backendStatus"),
  pickFolder: (): Promise<string | null> =>
    ipcRenderer.invoke("musictrail:pickFolder"),
  scanLibrary: (rootPath: string): Promise<ScanSummary> =>
    ipcRenderer.invoke("musictrail:scanLibrary", rootPath),
  getTracks: (args: {
    rootPath: string;
    artist?: string;
    search?: string;
    mood?: string;
    activity?: string;
  }): Promise<{
    library_id: number;
    root_path: string;
    last_scanned_at: string | null;
    artists: string[];
    tracks: TrackItem[];
  }> => ipcRenderer.invoke("musictrail:getTracks", args),
  previewPlaylist: (args: {
    rootPath: string;
    name: string;
    trackIds: string[];
    targetCount?: number;
    storageMode?: "reference" | "physical_folder";
    includeM3u8?: boolean;
    allowReplace?: boolean;
  }): Promise<PlaylistPreview> =>
    ipcRenderer.invoke("musictrail:previewPlaylist", args),
  rejectProposal: (
    proposalId: string
  ): Promise<{ proposal_id: string; status: string }> =>
    ipcRenderer.invoke("musictrail:rejectProposal", proposalId),
  createPlaylist: (args: {
    proposalId: string;
    rootPath: string;
    name: string;
    trackIds: string[];
    storageMode?: "reference" | "physical_folder";
    includeM3u8?: boolean;
    approved: boolean;
    allowReplace?: boolean;
  }): Promise<{
    playlist: SavedPlaylistSummary;
    proposal_id: string;
    storage_mode: "reference" | "physical_folder";
    operation_type: string;
    track_count: number;
    written_path: string;
  }> => ipcRenderer.invoke("musictrail:createPlaylist", args),
  getPlaylists: (
    rootPath: string
  ): Promise<{ playlists: SavedPlaylistSummary[] }> =>
    ipcRenderer.invoke("musictrail:getPlaylists", rootPath),
  getPlaylistEntries: (args: {
    rootPath: string;
    name: string;
  }): Promise<PlaylistDetail> =>
    ipcRenderer.invoke("musictrail:getPlaylistEntries", args),
  getTrackAudioUrl: (trackId: string): string =>
    `musictrail-media://track/${encodeURIComponent(trackId)}`,
  getLlmStatus: (args?: { provider?: string; model?: string }) =>
    ipcRenderer.invoke("musictrail:getLlmStatus", args ?? {}),
  getLlmModels: (provider?: string) =>
    ipcRenderer.invoke("musictrail:getLlmModels", provider),
  saveLlmPreferences: (args: { provider: "groq" | "nvidia"; model: string }) =>
    ipcRenderer.invoke("musictrail:saveLlmPreferences", args),
  testLlmConnection: (args?: { provider?: string; model?: string }) =>
    ipcRenderer.invoke("musictrail:testLlmConnection", args ?? {}),
  submitLlmCommand: (args: {
    command: string;
    rootPath?: string;
    provider?: string;
    model?: string;
  }) => ipcRenderer.invoke("musictrail:submitLlmCommand", args),
  runAgentCommand: (args: {
    command: string;
    rootPath?: string;
    provider?: string;
    model?: string;
    threadId?: string;
    inputType?: string;
  }) => ipcRenderer.invoke("musictrail:runAgentCommand", args),
  acknowledgePlayback: (args: {
    threadId?: string;
    requestId: string;
    status: "playing" | "paused" | "failed";
    track?: { track_id: string; title: string; artist: string } | null;
    error?: string;
    playbackSessionId?: string;
    isResume?: boolean;
  }) => ipcRenderer.invoke("musictrail:acknowledgePlayback", args),
  startAnalysis: (args: {
    rootPath: string;
    mode?: "all" | "new" | "track";
    trackId?: string;
    cloudEnrichment?: boolean;
  }) => ipcRenderer.invoke("musictrail:startAnalysis", args),
  pauseAnalysis: () => ipcRenderer.invoke("musictrail:pauseAnalysis"),
  resumeAnalysis: () => ipcRenderer.invoke("musictrail:resumeAnalysis"),
  cancelAnalysis: () => ipcRenderer.invoke("musictrail:cancelAnalysis"),
  getAnalysisStatus: () => ipcRenderer.invoke("musictrail:getAnalysisStatus"),
  updateTrackMoods: (args: {
    trackId: string;
    moods: string[];
    excludedMoods?: string[];
  }) => ipcRenderer.invoke("musictrail:updateTrackMoods", args),
  submitTrackFeedback: (args: {
    trackId: string;
    feedbackType: "good_match" | "not_a_match" | "like" | "dislike" | "exclude_mood";
    contextMood?: string;
    contextActivity?: string;
    reason?: string;
  }) => ipcRenderer.invoke("musictrail:submitTrackFeedback", args),
  getLearnedPreferences: () => ipcRenderer.invoke("musictrail:getLearnedPreferences"),
  addLearnedPreference: (args: { prefType: "preferred_artist" | "excluded_artist"; value: string }) =>
    ipcRenderer.invoke("musictrail:addLearnedPreference", args),
  resetLearnedPreferences: () => ipcRenderer.invoke("musictrail:resetLearnedPreferences"),
  listConversations: () => ipcRenderer.invoke("musictrail:listConversations"),
  createConversation: (title?: string) => ipcRenderer.invoke("musictrail:createConversation", title),
  activateConversation: (threadId: string) =>
    ipcRenderer.invoke("musictrail:activateConversation", threadId),
  renameConversation: (args: { threadId: string; title: string }) =>
    ipcRenderer.invoke("musictrail:renameConversation", args),
  deleteConversation: (threadId: string) =>
    ipcRenderer.invoke("musictrail:deleteConversation", threadId),
  getConversationState: (threadId: string) =>
    ipcRenderer.invoke("musictrail:getConversationState", threadId),
  getPendingApprovals: () => ipcRenderer.invoke("musictrail:getPendingApprovals"),
  resumeAgentRun: (args: {
    threadId: string;
    runId: string;
    decision: "approve" | "reject" | "modify" | "cancel" | "alternatives";
    allowReplace?: boolean;
    rejectedTrackIds?: string[];
  }) => ipcRenderer.invoke("musictrail:resumeAgentRun", args),
  getRecentlyPlayed: (args?: { threadId?: string; distinct?: boolean }) =>
    ipcRenderer.invoke("musictrail:getRecentlyPlayed", args),
  openPlaylistsFolder: (rootPath: string): Promise<boolean> =>
    ipcRenderer.invoke("musictrail:openPlaylistsFolder", rootPath),
});
