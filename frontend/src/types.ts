export interface MoodLabel {
  mood: string;
  confidence: number;
  source: string;
}

export interface ActivityLabel {
  activity: string;
  confidence: number;
  source: string;
}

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
  moods?: MoodLabel[];
  activities?: ActivityLabel[];
  analysis_status?: string;
  score?: number;
  confidence?: number;
  reason?: string;
  low_confidence?: boolean;
}

export interface AnalysisProgress {
  library_id: number | null;
  status: "idle" | "running" | "paused" | "cancelled" | "completed" | "failed";
  mode: string;
  total_tracks: number;
  completed_count: number;
  cached_count: number;
  cloud_enriched_count?: number;
  cloud_cached_count?: number;
  pending_count: number;
  failed_count: number;
  current_track_id: string | null;
  current_track_title: string | null;
  last_error: string | null;
}

export interface ConversationItem {
  thread_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  is_active: number;
}

export interface PendingApprovalPayload {
  proposal_id: string;
  operation_type: string;
  track_id?: string;
  title?: string;
  artist?: string;
  existing_moods?: string[];
  moods?: string[];
  excluded_moods?: string[];
  existing_language?: string;
  language?: string;
  language_code?: string;
  playlist_name?: string;
  track_ids?: string[];
  destination?: string;
  storage_mode?: PlaylistStorageMode;
  existing_conflict?: boolean;
  existing_count?: number;
  newly_added_count?: number;
  skipped_duplicates?: string[];
  final_count?: number;
  consequences?: string;
}

export interface PendingApprovalRun {
  run_id: string;
  thread_id: string;
  original_goal: string;
  current_goal: string;
  execution_status: string;
  iteration_count: number;
  pending_approval_json?: string | null;
  pending_approval?: PendingApprovalPayload | null;
  updated_at: string;
}

export interface LearnedPreference {
  pref_type: string;
  value: string;
  created_at: string;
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

export type PlaylistStorageMode = "reference" | "physical_folder";

export interface PlaylistPreview {
  proposal_id: string;
  name: string;
  target_rel_path: string;
  storage_mode: PlaylistStorageMode;
  include_m3u8: boolean;
  estimated_bytes: number;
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

export interface DiscoveredModel {
  id: string;
  owned_by: string;
  is_chat_candidate: boolean;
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

export interface CurrentTrack {
  track_id: string;
  title: string;
  artist: string;
}

export type LLMProviderName = "groq" | "nvidia";

export interface LLMStatus {
  active_provider: LLMProviderName;
  active_model: string;
  active_key_configured: boolean;
  providers: {
    groq: { key_configured: boolean; default_model: string };
    nvidia: { key_configured: boolean; default_model: string };
  };
}

export interface LLMDecisionPreview {
  provider: LLMProviderName;
  model: string;
  user_intent: string;
  selected_action: string;
  parameters: Record<string, unknown>;
  goal_description: string;
  target_count: number | null;
  explanation: string;
  requires_human_approval: boolean;
  action_status:
    | "ready_for_preview"
    | "planned_not_implemented"
    | "clarification_needed"
    | "unsupported";
  is_implemented: boolean;
}

export interface PlaybackCommand {
  request_id: string;
  action: "play" | "pause" | "resume" | "next" | "previous";
  track: CurrentTrack | null;
}

export interface AgentActivityStep {
  iteration: number;
  tool: string;
  parameters: Record<string, unknown>;
  outcome: string;
  result_count: number;
  status: string;
  goal_progress: string;
}

export interface OnlineCandidate {
  mbid: string;
  title: string;
  artist: string;
  artist_mbid?: string | null;
  album?: string;
  release_mbid?: string | null;
  duration_sec?: number | null;
  tags?: string[];
  artwork_url?: string | null;
  external_url?: string;
  source: string;
  availability_status: "local_playable" | "online_metadata" | "authorized_download";
  local_track_id?: string | null;
  authorized_download_url?: string | null;
  listen_count?: number | null;
}

export interface AgentRunResult {
  thread_id: string;
  run_id: string;
  provider: LLMProviderName;
  model: string;
  assistant_message: string;
  tracks: TrackItem[];
  online_candidates?: OnlineCandidate[];
  playlists: SavedPlaylistSummary[];
  playback_command: PlaybackCommand | null;
  selected_track_ids: string[];
  playlist_proposal_request: {
    name: string;
    track_ids: string[];
    target_count: number;
  } | null;
  pending_approval?: PendingApprovalPayload | null;
  clarification_options: string[];
  clarification_actions?: Array<{ action: string; label: string }>;
  activity: {
    user_intent: string;
    selected_action: string;
    parameters: Record<string, unknown>;
    goal_description: string;
    target_count: number | null;
    explanation: string;
    requires_human_approval: boolean;
    action_status: string;
    is_implemented: boolean;
    execution_status: string;
    iterations: number;
    steps: AgentActivityStep[];
    observations: string[];
    requested_count: number | null;
    matched_count: number | null;
    remaining_count: number | null;
    goal_satisfied: boolean;
  };
}

export interface StatusMessage {
  kind: "success" | "warning" | "error";
  text: string;
}

export interface MusicTrailAPI {
  getBackendStatus: () => Promise<{ ready: boolean; error: string | null }>;
  pickFolder: () => Promise<string | null>;
  scanLibrary: (rootPath: string) => Promise<ScanSummary>;
  getTracks: (args: {
    rootPath: string;
    artist?: string;
    search?: string;
    mood?: string;
    activity?: string;
  }) => Promise<{
    library_id: number;
    root_path: string;
    last_scanned_at: string | null;
    artists: string[];
    tracks: TrackItem[];
  }>;
  previewPlaylist: (args: {
    rootPath: string;
    name: string;
    trackIds: string[];
    targetCount?: number;
    storageMode?: PlaylistStorageMode;
    includeM3u8?: boolean;
    allowReplace?: boolean;
  }) => Promise<PlaylistPreview>;
  rejectProposal: (
    proposalId: string
  ) => Promise<{ proposal_id: string; status: string }>;
  createPlaylist: (args: {
    proposalId: string;
    rootPath: string;
    name: string;
    trackIds: string[];
    storageMode?: PlaylistStorageMode;
    includeM3u8?: boolean;
    approved: boolean;
    allowReplace?: boolean;
  }) => Promise<{
    playlist: SavedPlaylistSummary;
    proposal_id: string;
    storage_mode: PlaylistStorageMode;
    operation_type: string;
    track_count: number;
    written_path: string;
  }>;
  getPlaylists: (
    rootPath: string
  ) => Promise<{ playlists: SavedPlaylistSummary[] }>;
  getPlaylistEntries: (args: {
    rootPath: string;
    name: string;
  }) => Promise<PlaylistDetail>;
  getTrackAudioUrl: (trackId: string) => string;
  getLlmStatus: (args?: {
    provider?: string;
    model?: string;
  }) => Promise<LLMStatus>;
  getLlmModels: (provider?: LLMProviderName) => Promise<{
    provider: LLMProviderName;
    models: DiscoveredModel[];
  }>;
  saveLlmPreferences: (args: {
    provider: LLMProviderName;
    model: string;
  }) => Promise<{
    provider: LLMProviderName;
    model: string;
    saved: boolean;
  }>;
  testLlmConnection: (args?: {
    provider?: string;
    model?: string;
  }) => Promise<{
    ok: boolean;
    provider: LLMProviderName;
    model: string;
    sample_action: string;
  }>;
  submitLlmCommand: (args: {
    command: string;
    rootPath?: string;
    provider?: string;
    model?: string;
  }) => Promise<LLMDecisionPreview>;
  runAgentCommand: (args: {
    command: string;
    rootPath?: string;
    provider?: string;
    model?: string;
    threadId?: string;
    inputType?: string;
  }) => Promise<AgentRunResult>;
  acknowledgePlayback: (args: {
    threadId?: string;
    requestId: string;
    status: "playing" | "paused" | "failed";
    track?: CurrentTrack | null;
    error?: string;
    playbackSessionId?: string;
    isResume?: boolean;
  }) => Promise<{
    thread_id: string;
    request_id: string;
    status: string;
    goal_satisfied: boolean;
    execution_status: string;
    message: string;
  }>;
  startAnalysis?: (args: {
    rootPath: string;
    mode?: "all" | "new" | "track" | "retry_failed" | "enrich_missing" | "force_all";
    trackId?: string;
    cloudEnrichment?: boolean;
  }) => Promise<AnalysisProgress>;
  getAnalysisStats?: (rootPath: string) => Promise<{
    total_tracks: number;
    locally_analyzed: number;
    cloud_enriched: number;
    unknown_language: number;
    failed_tracks: number;
    remaining_tracks: number;
  }>;
  pauseAnalysis?: () => Promise<AnalysisProgress>;
  resumeAnalysis?: () => Promise<AnalysisProgress>;
  cancelAnalysis?: () => Promise<AnalysisProgress>;
  getAnalysisStatus?: () => Promise<AnalysisProgress>;
  updateTrackMoods?: (args: {
    trackId: string;
    moods: string[];
    excludedMoods?: string[];
  }) => Promise<{ ok: boolean; track_id: string; moods: string[] }>;
  submitTrackFeedback?: (args: {
    trackId: string;
    feedbackType: "good_match" | "not_a_match" | "like" | "dislike" | "exclude_mood";
    contextMood?: string;
    contextActivity?: string;
    reason?: string;
  }) => Promise<{ ok: boolean }>;
  getLearnedPreferences?: () => Promise<{
    preferences: LearnedPreference[];
    mood_categories: string[];
    activity_tags: string[];
  }>;
  addLearnedPreference?: (args: {
    prefType: "preferred_artist" | "excluded_artist";
    value: string;
  }) => Promise<{ ok: boolean }>;
  resetLearnedPreferences?: () => Promise<{ ok: boolean }>;
  listConversations?: () => Promise<{
    conversations: ConversationItem[];
    active: ConversationItem | null;
  }>;
  createConversation?: (title?: string) => Promise<{ conversation: ConversationItem }>;
  activateConversation?: (threadId: string) => Promise<{ conversation: ConversationItem }>;
  renameConversation?: (args: { threadId: string; title: string }) => Promise<{ ok: boolean }>;
  deleteConversation?: (threadId: string) => Promise<{ ok: boolean }>;
  getConversationState?: (threadId: string) => Promise<{
    thread_id: string;
    state: Record<string, unknown>;
    pending_approvals: PendingApprovalRun[];
  }>;
  getPendingApprovals?: () => Promise<{ pending: PendingApprovalRun[] }>;
  resumeAgentRun?: (args: {
    threadId: string;
    runId: string;
    decision: "approve" | "reject" | "modify" | "cancel" | "alternatives";
    allowReplace?: boolean;
    rejectedTrackIds?: string[];
    modifiedMoods?: string[];
    modifiedLanguage?: string;
  }) => Promise<{
    thread_id: string;
    run_id: string;
    execution_status: string;
    goal_satisfied: boolean;
    assistant_message: string;
  }>;
  getRecentlyPlayed?: (args?: {
    threadId?: string;
    distinct?: boolean;
  }) => Promise<{ items: Array<{ track_id: string; title: string; artist: string; played_at: string }>; total_events: number }>;
  pickAudioFiles?: () => Promise<string[]>;
  createBulkBatch?: (args: {
    threadId?: string;
    rawText: string;
    inputType?: "bulk_text" | "txt_import" | "csv_import";
    rootPath?: string;
  }) => Promise<{ batch: Record<string, unknown> }>;
  listBulkBatches?: (threadId?: string) => Promise<{ batches: Array<Record<string, unknown>> }>;
  processBulkBatch?: (args: { batchId: string; rootPath: string }) => Promise<{ batch: Record<string, unknown> }>;
  updateBulkItem?: (args: { itemId: string; title?: string; artist?: string; status?: string }) => Promise<{ ok: boolean }>;
  deleteBulkItem?: (itemId: string) => Promise<{ ok: boolean }>;
  getVoiceStatus?: () => Promise<{
    engine: string;
    model_size: string;
    estimated_size: string;
    model_loaded: boolean;
    model_cached: boolean;
    downloading: boolean;
    download_progress: number;
    device: string;
    compute_type: string;
    supported_languages: string[];
  }>;
  downloadVoiceModel?: (modelSize?: string) => Promise<Record<string, unknown>>;
  transcribeVoice?: (args: { audioBase64: string; language?: string }) => Promise<{ text: string; language: string }>;
  discoverSearch?: (args: {
    title?: string;
    artist?: string;
    album?: string;
    rootPath?: string;
    limit?: number;
  }) => Promise<{
    items: Array<Record<string, unknown>>;
    ambiguous: boolean;
    requires_clarification: boolean;
    from_cache?: boolean;
    stale?: boolean;
    fallback_used?: boolean;
    provider?: string;
    status_note?: string;
  }>;
  discoverArtist?: (args: { name?: string; mbid?: string }) => Promise<Record<string, unknown>>;
  listInbox?: (statusFilter?: string) => Promise<{ items: Array<Record<string, unknown>>; watch: { watching: boolean; watched_folder: string | null } }>;
  importInboxFiles?: (args: { filePaths: string[]; rootPath?: string }) => Promise<{ imported: Array<Record<string, unknown>> }>;
  startInboxWatch?: (folderPath: string) => Promise<{ watching: boolean; watched_folder: string | null }>;
  stopInboxWatch?: () => Promise<{ watching: boolean; watched_folder: string | null }>;
  registerExternalLink?: (args: { url: string; title?: string }) => Promise<Record<string, unknown>>;
  downloadAuthorizedAudio?: (args: {
    url: string;
    filename: string;
    rootPath?: string;
    downloadId?: string;
    sourceName?: string;
    authorizationNote?: string;
  }) => Promise<{ imported: Record<string, unknown> }>;
  cancelAuthorizedDownload?: (downloadId: string) => Promise<Record<string, unknown>>;
  getAuthorizedDownloadStatus?: (downloadId: string) => Promise<Record<string, unknown>>;
  previewOrganization?: (args: {
    inboxId: string;
    rootPath: string;
    strategy?: string;
    storageMode?: "reference" | "physical_folder";
    customPlaylist?: string;
  }) => Promise<Record<string, unknown>>;
  applyOrganization?: (args: { opId: string; approved: boolean }) => Promise<Record<string, unknown>>;
  undoOrganization?: (opId: string) => Promise<Record<string, unknown>>;
  getOrganizationHistory?: () => Promise<{ history: Array<Record<string, unknown>> }>;
  getTelegramStatus?: () => Promise<{
    configured: boolean;
    token_configured: boolean;
    allowed_user_count: number;
    polling?: boolean;
  }>;
  startTelegramPolling?: (rootPath?: string) => Promise<Record<string, unknown>>;
  stopTelegramPolling?: () => Promise<Record<string, unknown>>;
  continueAgentRun?: (args: {
    threadId: string;
    runId: string;
    action:
      | "relax_constraints"
      | "change_search_criteria"
      | "accept_available_results"
      | "include_related_moods"
      | "include_unknown_language"
      | "drop_language"
      | "reduce_count"
      | "cancel_request";
    updatedCriteria?: Record<string, unknown>;
  }) => Promise<AgentRunResult>;
  updateTrackLanguage?: (args: { trackId: string; language: string }) => Promise<{ ok: boolean }>;
  getTrackIntelligence?: (trackId: string) => Promise<Record<string, unknown>>;
  confirmTrackClassification?: (trackId: string) => Promise<{ ok: boolean }>;
  undoTrackCorrection?: (trackId: string) => Promise<{ ok: boolean }>;
  resetAutoClassifications?: (trackId?: string) => Promise<{ ok: boolean }>;
  openPlaylistsFolder: (rootPath: string) => Promise<boolean>;
}

declare global {
  interface Window {
    musictrail: MusicTrailAPI;
  }
}
