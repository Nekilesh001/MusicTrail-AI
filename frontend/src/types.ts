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

export interface AgentRunResult {
  thread_id: string;
  run_id: string;
  provider: LLMProviderName;
  model: string;
  assistant_message: string;
  tracks: TrackItem[];
  playlists: SavedPlaylistSummary[];
  playback_command: PlaybackCommand | null;
  selected_track_ids: string[];
  playlist_proposal_request: {
    name: string;
    track_ids: string[];
    target_count: number;
  } | null;
  clarification_options: string[];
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
  }) => Promise<{
    thread_id: string;
    request_id: string;
    status: string;
    goal_satisfied: boolean;
    execution_status: string;
    message: string;
  }>;
  openPlaylistsFolder: (rootPath: string) => Promise<boolean>;
}

declare global {
  interface Window {
    musictrail: MusicTrailAPI;
  }
}
