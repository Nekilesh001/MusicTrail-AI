import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import type { MusicTrailAPI, PlaylistPreview, TrackItem } from "./types";

const sampleTracks: TrackItem[] = [
  {
    track_id: "track_1",
    library_id: 1,
    rel_path: "Artist/One.wav",
    title: "One",
    artist: "Artist",
    album: "Album",
    duration_sec: 120,
    fmt: "wav",
    file_size: 1000,
    mtime_ns: 1,
  },
  {
    track_id: "track_2",
    library_id: 1,
    rel_path: "Artist/Two.wav",
    title: "Two",
    artist: "Artist",
    album: "Album",
    duration_sec: 130,
    fmt: "wav",
    file_size: 1000,
    mtime_ns: 2,
  },
];

function createMockApi(existingPlaylist = false): MusicTrailAPI {
  let previewCounter = 0;
  return {
    getBackendStatus: vi.fn().mockResolvedValue({ ready: true, error: null }),
    pickFolder: vi.fn().mockResolvedValue("D:\\TempMusic"),
    scanLibrary: vi.fn().mockResolvedValue({
      library_id: 1,
      root_path: "D:\\TempMusic",
      tracks_indexed: 2,
      artists: ["Artist"],
      unsupported_files: [],
      corrupt_files: [],
      skipped_items: [],
      duration_ms: 12,
    }),
    getTracks: vi.fn().mockResolvedValue({
      library_id: 1,
      root_path: "D:\\TempMusic",
      last_scanned_at: "2026-12-23T00:00:00Z",
      artists: ["Artist"],
      tracks: sampleTracks,
    }),
    previewPlaylist: vi.fn().mockImplementation(async ({ name, trackIds, targetCount }) => {
      previewCounter += 1;
      const preview: PlaylistPreview = {
        proposal_id: `prop_${previewCounter}`,
        name,
        target_rel_path: `Playlists/${name}.m3u8`,
        operation_type: existingPlaylist ? "replace_playlist" : "create_playlist",
        existing_playlist: existingPlaylist,
        allow_replace: false,
        requested_count: targetCount ?? 5,
        matched_count: trackIds.length,
        shortfall: Math.max(0, (targetCount ?? 5) - trackIds.length),
        options: [],
        tracks: sampleTracks.filter((t) => trackIds.includes(t.track_id)),
        status: "pending",
        created_at: "2026-12-23T00:00:00Z",
        expires_at: "2026-12-23T00:30:00Z",
      };
      return preview;
    }),
    rejectProposal: vi.fn().mockResolvedValue({ proposal_id: "prop_1", status: "rejected" }),
    createPlaylist: vi.fn().mockResolvedValue({
      playlist: { name: "Night Drive", rel_path: "Playlists/Night Drive.m3u8", updated_at: "2026-12-23T00:00:00Z" },
      proposal_id: "prop_1",
      track_count: 1,
      written_path: "D:\\TempMusic\\Playlists\\Night Drive.m3u8",
    }),
    getPlaylists: vi.fn().mockResolvedValue({ playlists: [] }),
    getPlaylistEntries: vi.fn().mockResolvedValue({
      name: "Night Drive",
      rel_path: "Playlists/Night Drive.m3u8",
      entries: [],
      total_entries: 0,
      valid_entries: 0,
    }),
    getTrackAudioUrl: vi.fn().mockImplementation((id: string) => `musictrail-media://track/${id}`),
    getLlmStatus: vi.fn().mockResolvedValue({
      active_provider: "groq",
      active_model: "llama-3.3-70b-versatile",
      active_key_configured: true,
      providers: {
        groq: { key_configured: true, default_model: "llama-3.3-70b-versatile" },
        nvidia: { key_configured: false, default_model: "" },
      },
    }),
    testLlmConnection: vi.fn().mockResolvedValue({
      ok: true,
      provider: "groq",
      model: "llama-3.3-70b-versatile",
      sample_action: "list_playlists",
    }),
    submitLlmCommand: vi.fn().mockResolvedValue({
      provider: "groq",
      model: "llama-3.3-70b-versatile",
      user_intent: "Find five songs by A. R. Rahman",
      selected_action: "search_local_tracks",
      parameters: { artist: "A. R. Rahman" },
      goal_description: "Search local tracks by A. R. Rahman",
      target_count: 5,
      explanation: "Searching local tracks for A. R. Rahman.",
      requires_human_approval: false,
      action_status: "ready_for_preview",
      is_implemented: true,
    }),
  };
}

describe("Stage 1.1 Frontend Preview Invalidation & Conflict Handling", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("invalidates preview when playlist name, selection, or target count changes", async () => {
    const api = createMockApi(false);
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("Select Music Folder"));
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    // Select track 1 and preview
    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText(/Preview Playlist/));
    await waitFor(() => expect(screen.getByTestId("playlist-preview")).toBeInTheDocument());

    // 1. Change playlist name -> preview invalidated
    fireEvent.change(screen.getByLabelText("Playlist Name"), { target: { value: "Morning Mix" } });
    expect(screen.queryByTestId("playlist-preview")).not.toBeInTheDocument();
    expect(api.rejectProposal).toHaveBeenCalledWith("prop_1");

    // Preview again, then 2. change track selection -> preview invalidated
    fireEvent.click(screen.getByText(/Preview Playlist/));
    await waitFor(() => expect(screen.getByTestId("playlist-preview")).toBeInTheDocument());
    fireEvent.click(screen.getByLabelText("Select Two"));
    expect(screen.queryByTestId("playlist-preview")).not.toBeInTheDocument();

    // Preview again, then 3. change target count -> preview invalidated
    fireEvent.click(screen.getByText(/Preview Playlist/));
    await waitFor(() => expect(screen.getByTestId("playlist-preview")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("Target Track Count"), { target: { value: "3" } });
    expect(screen.queryByTestId("playlist-preview")).not.toBeInTheDocument();
  });

  it("requires explicit replacement confirmation when playlist already exists", async () => {
    const api = createMockApi(true);
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("Select Music Folder"));
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText(/Preview Playlist/));

    await waitFor(() => expect(screen.getByTestId("conflict-warning")).toBeInTheDocument());

    const replaceBtn = screen.getByText("Approve & Replace .m3u8") as HTMLButtonElement;
    expect(replaceBtn.disabled).toBe(true);

    fireEvent.click(screen.getByLabelText("Confirm replacing existing playlist"));
    expect(replaceBtn.disabled).toBe(false);

    fireEvent.click(replaceBtn);
    await waitFor(() =>
      expect(api.createPlaylist).toHaveBeenCalledWith(
        expect.objectContaining({
          proposalId: "prop_1",
          approved: true,
          allowReplace: true,
        })
      )
    );
  });

  it("discards delayed stale preview response when inputs change in-flight", async () => {
    const api = createMockApi(false);
    let resolveDelayed!: (value: PlaylistPreview) => void;
    api.previewPlaylist = vi.fn().mockImplementation(
      () =>
        new Promise<PlaylistPreview>((resolve) => {
          resolveDelayed = resolve;
        })
    );
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("Select Music Folder"));
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText(/Preview Playlist/));

    // User edits playlist name while preview request is still in-flight
    fireEvent.change(screen.getByLabelText("Playlist Name"), { target: { value: "Updated Name" } });

    // Delayed response finally resolves
    resolveDelayed({
      proposal_id: "prop_stale",
      name: "Night Drive",
      target_rel_path: "Playlists/Night Drive.m3u8",
      operation_type: "create_playlist",
      existing_playlist: false,
      allow_replace: false,
      requested_count: 5,
      matched_count: 1,
      shortfall: 4,
      options: [],
      tracks: [sampleTracks[0]],
      status: "pending",
      created_at: "2026-12-23T00:00:00Z",
      expires_at: "2026-12-23T00:30:00Z",
    });

    await waitFor(() => expect(api.rejectProposal).toHaveBeenCalledWith("prop_stale"));
    expect(screen.queryByTestId("playlist-preview")).not.toBeInTheDocument();
  });

  it("submits AI command, shows loading state, renders structured preview, and clears", async () => {
    const api = createMockApi(false);
    let resolveCmd!: (val: Awaited<ReturnType<MusicTrailAPI["submitLlmCommand"]>>) => void;
    api.submitLlmCommand = vi.fn().mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveCmd = resolve;
        })
    );
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    const input = screen.getByLabelText("AI Command Input");
    fireEvent.change(input, { target: { value: "Find five songs by A. R. Rahman." } });
    fireEvent.click(screen.getByText("Submit Command"));

    expect(screen.getByText("Analyzing...")).toBeInTheDocument();

    resolveCmd({
      provider: "groq",
      model: "llama-3.3-70b-versatile",
      user_intent: "Find five songs by A. R. Rahman",
      selected_action: "search_local_tracks",
      parameters: { artist: "A. R. Rahman" },
      goal_description: "Search local tracks by A. R. Rahman",
      target_count: 5,
      explanation: "Searching local library for A. R. Rahman.",
      requires_human_approval: false,
      action_status: "ready_for_preview",
      is_implemented: true,
    });

    await waitFor(() => expect(screen.getByTestId("decision-preview")).toBeInTheDocument());
    expect(screen.getByText(/Action Preview: search_local_tracks/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("Clear"));
    expect(screen.queryByTestId("decision-preview")).not.toBeInTheDocument();
  });

  it("displays error message when AI command fails and tests connection in settings", async () => {
    const api = createMockApi(false);
    api.submitLlmCommand = vi.fn().mockRejectedValue(new Error("GROQ API key is not configured."));
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("AI Command Input"), {
      target: { value: "Show my existing playlists." },
    });
    fireEvent.click(screen.getByText("Submit Command"));

    await waitFor(() =>
      expect(screen.getByText("GROQ API key is not configured.")).toBeInTheDocument()
    );

    fireEvent.click(screen.getByText("Test Connection"));
    await waitFor(() =>
      expect(screen.getByText(/Connected to GROQ/)).toBeInTheDocument()
    );
  });

  it("resets connection status on provider or model change and discards stale async responses", async () => {
    const api = createMockApi(false);
    let resolveTestConn!: (val: {
      ok: boolean;
      provider: "groq" | "nvidia";
      model: string;
      sample_action: string;
    }) => void;
    api.testLlmConnection = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        provider: "groq",
        model: "llama-3.3-70b-versatile",
        sample_action: "list_playlists",
      })
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveTestConn = resolve;
          })
      );

    let resolveStaleCmd!: (val: Awaited<ReturnType<MusicTrailAPI["submitLlmCommand"]>>) => void;
    api.submitLlmCommand = vi.fn().mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveStaleCmd = resolve;
        })
    );
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    // 1. Connect, then change Model ID -> connection status resets to untested (Key Configured)
    fireEvent.click(screen.getByText("Test Connection"));
    await waitFor(() => expect(screen.getByText("Connected")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Model ID"), {
      target: { value: "llama-3.1-8b-instant" },
    });
    expect(screen.queryByText("Connected")).not.toBeInTheDocument();
    expect(screen.getByText("Key Configured")).toBeInTheDocument();

    // 2. Start slow connection test + slow command, then switch provider while both are in-flight
    fireEvent.click(screen.getByText("Test Connection"));
    fireEvent.change(screen.getByLabelText("AI Command Input"), {
      target: { value: "Find songs" },
    });
    fireEvent.click(screen.getByText("Submit Command"));

    fireEvent.change(screen.getByLabelText("LLM Provider"), {
      target: { value: "nvidia" },
    });

    // Resolve stale testConnection and stale submitLlmCommand after provider changed
    resolveTestConn({
      ok: true,
      provider: "groq",
      model: "llama-3.1-8b-instant",
      sample_action: "list_playlists",
    });
    resolveStaleCmd({
      provider: "groq",
      model: "llama-3.1-8b-instant",
      user_intent: "Find songs",
      selected_action: "search_local_tracks",
      parameters: {},
      goal_description: "Find songs",
      target_count: null,
      explanation: "Stale result",
      requires_human_approval: false,
      action_status: "ready_for_preview",
      is_implemented: true,
    });

    // Allow microtasks to flush and confirm stale UI updates did not apply
    await waitFor(() => expect(screen.getByText("Provider: NVIDIA")).toBeInTheDocument());
    expect(screen.queryByText("Connected")).not.toBeInTheDocument();
    expect(screen.queryByTestId("decision-preview")).not.toBeInTheDocument();
  });
});
