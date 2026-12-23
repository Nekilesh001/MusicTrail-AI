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
  tracks_indexed: number;
  artists: string[];
  unsupported_files: Array<{ rel_path: string; ext: string }>;
  corrupt_files: Array<{ rel_path: string; error: string }>;
  skipped_items: Array<{ path: string; reason: string }>;
  duration_ms: number;
}

export interface PlaylistPreview {
  name: string;
  target_rel_path: string;
  requested_count: number;
  matched_count: number;
  shortfall: number;
  options: string[];
  tracks: TrackItem[];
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
  }) => Promise<PlaylistPreview>;
  createPlaylist: (args: {
    rootPath: string;
    name: string;
    trackIds: string[];
    approved: boolean;
  }) => Promise<{
    playlist: SavedPlaylistSummary;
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
}

declare global {
  interface Window {
    musictrail: MusicTrailAPI;
  }
}
