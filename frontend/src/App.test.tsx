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
    mtime_ns: 10,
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
    mtime_ns: 20,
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
      total_files_discovered: 3,
      audio_files_discovered: 3,
      tracks_indexed: 2,
      artists: ["Artist"],
      unsupported_files: [{ rel_path: "Artist/Extra.m4a", ext: ".m4a" }],
      corrupt_files: [],
      permission_errors: [],
      skipped_items: [],
      duration_ms: 12,
    }),
    getTracks: vi.fn().mockResolvedValue({
      library_id: 1,
      root_path: "D:\\TempMusic",
      last_scanned_at: "2026-12-25T00:00:00Z",
      artists: ["Artist"],
      tracks: sampleTracks,
    }),
    previewPlaylist: vi.fn().mockImplementation(async ({ name, trackIds, targetCount }) => {
      previewCounter += 1;
      const preview: PlaylistPreview = {
        proposal_id: `prop_${previewCounter}`,
        name,
        target_rel_path: `Playlists/${name}.m3u8`,
        storage_mode: "reference",
        include_m3u8: true,
        estimated_bytes: 0,
        operation_type: existingPlaylist ? "replace_playlist" : "create_playlist",
        existing_playlist: existingPlaylist,
        allow_replace: false,
        requested_count: targetCount ?? 1,
        matched_count: trackIds.length,
        shortfall: Math.max(0, (targetCount ?? 1) - trackIds.length),
        options: [],
        tracks: sampleTracks.filter((t) => trackIds.includes(t.track_id)),
        status: "pending",
        created_at: "2026-12-25T00:00:00Z",
        expires_at: "2026-12-25T00:30:00Z",
      };
      return preview;
    }),
    rejectProposal: vi.fn().mockResolvedValue({ proposal_id: "prop_1", status: "rejected" }),
    createPlaylist: vi.fn().mockResolvedValue({
      playlist: { name: "Night Drive", rel_path: "Playlists/Night Drive.m3u8", updated_at: "2026-12-25T00:00:00Z" },
      proposal_id: "prop_1",
      storage_mode: "reference",
      operation_type: "create_playlist",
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
      active_model: "openai/gpt-oss-20b",
      active_key_configured: true,
      providers: {
        groq: { key_configured: true, default_model: "openai/gpt-oss-20b" },
        nvidia: { key_configured: false, default_model: "" },
      },
    }),
    getLlmModels: vi.fn().mockResolvedValue({
      provider: "groq",
      models: [
        { id: "openai/gpt-oss-20b", owned_by: "OpenAI", is_chat_candidate: true },
        { id: "whisper-large-v3", owned_by: "OpenAI", is_chat_candidate: false },
      ],
    }),
    saveLlmPreferences: vi.fn().mockResolvedValue({
      provider: "groq",
      model: "openai/gpt-oss-20b",
      saved: true,
    }),
    testLlmConnection: vi.fn().mockResolvedValue({
      ok: true,
      provider: "groq",
      model: "openai/gpt-oss-20b",
      sample_action: "list_playlists",
    }),
    submitLlmCommand: vi.fn().mockResolvedValue({
      provider: "groq",
      model: "openai/gpt-oss-20b",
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
    runAgentCommand: vi.fn().mockResolvedValue({
      thread_id: "t1",
      run_id: "run1",
      provider: "groq",
      model: "openai/gpt-oss-20b",
      assistant_message: "Found 2 matching track(s) in your local library.",
      tracks: sampleTracks,
      playlists: [],
      playback_command: null,
      selected_track_ids: [],
      playlist_proposal_request: null,
      clarification_options: [],
      activity: {
        user_intent: "Find Arctic Monkeys songs",
        selected_action: "search_local_tracks",
        parameters: { artist: "Arctic Monkeys" },
        goal_description: "Find Arctic Monkeys songs",
        target_count: null,
        explanation: "Searching local library.",
        requires_human_approval: false,
        action_status: "ready_for_preview",
        is_implemented: true,
        execution_status: "completed",
        iterations: 1,
        steps: [
          {
            iteration: 1,
            tool: "search_local_tracks",
            parameters: { artist: "Arctic Monkeys" },
            outcome: "Found 2 matching track(s) in local library.",
            result_count: 2,
            status: "completed",
            goal_progress: "Satisfied",
          },
        ],
        observations: ["Found 2 matching track(s) in local library."],
        requested_count: null,
        matched_count: 2,
        remaining_count: 0,
        goal_satisfied: true,
      },
    }),
    acknowledgePlayback: vi.fn().mockResolvedValue({
      thread_id: "t1",
      request_id: "req1",
      status: "playing",
      goal_satisfied: true,
      execution_status: "completed",
      message: "Playing 'One' by Artist.",
    }),
    openPlaylistsFolder: vi.fn().mockResolvedValue(true),
  };
}

describe("MusicTrail Desktop UI & Stabilization Regression Tests", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("shows onboarding empty state and supports 1-song playlist creation via modal", async () => {
    const api = createMockApi(false);
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());
    expect(screen.getByTestId("empty-onboarding")).toBeInTheDocument();

    fireEvent.click(screen.getAllByText("Select Music Folder")[0]);
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    // Expandable scan summary shows discovered/unsupported files
    expect(screen.getByTestId("scan-summary")).toBeInTheDocument();
    fireEvent.click(screen.getByText("View Details"));
    expect(screen.getByText(/Artist\/Extra.m4a/)).toBeInTheDocument();

    // Select 1 track and open playlist modal directly
    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText(/Create Playlist \(1\)/));
    await waitFor(() => expect(screen.getByTestId("playlist-preview")).toBeInTheDocument());

    fireEvent.click(screen.getByText("Approve & Create .m3u8"));
    await waitFor(() =>
      expect(api.createPlaylist).toHaveBeenCalledWith(
        expect.objectContaining({
          proposalId: "prop_1",
          approved: true,
          trackIds: ["track_1"],
        })
      )
    );
  });

  it("invalidates preview when playlist name, selection, or target count changes on Playlists tab", async () => {
    const api = createMockApi(false);
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getAllByText("Select Music Folder")[0]);
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText("Playlists"));

    fireEvent.click(screen.getByText(/Preview Playlist/));
    await waitFor(() => expect(screen.getByTestId("playlist-preview")).toBeInTheDocument());

    // Close via Edit Selection, then change playlist name
    fireEvent.click(screen.getByText("Edit Selection"));
    fireEvent.change(screen.getByLabelText("Playlist Name"), { target: { value: "Morning Mix" } });
    expect(screen.queryByTestId("playlist-preview")).not.toBeInTheDocument();
    expect(api.rejectProposal).toHaveBeenCalledWith("prop_1");
  });

  it("requires explicit replacement confirmation in modal when playlist already exists", async () => {
    const api = createMockApi(true);
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getAllByText("Select Music Folder")[0]);
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText(/Create Playlist \(1\)/));

    await waitFor(() => expect(screen.getByTestId("conflict-warning")).toBeInTheDocument());

    const replaceBtn = screen.getByText("Approve & Replace").closest("button") as HTMLButtonElement;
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

    fireEvent.click(screen.getAllByText("Select Music Folder")[0]);
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText("Playlists"));
    fireEvent.click(screen.getByText(/Preview Playlist/));

    // User edits playlist name while preview request is still in-flight
    fireEvent.change(screen.getByLabelText("Playlist Name"), { target: { value: "Updated Name" } });

    resolveDelayed({
      proposal_id: "prop_stale",
      name: "Night Drive",
      target_rel_path: "Playlists/Night Drive.m3u8",
      storage_mode: "reference",
      include_m3u8: true,
      estimated_bytes: 0,
      operation_type: "create_playlist",
      existing_playlist: false,
      allow_replace: false,
      requested_count: 1,
      matched_count: 1,
      shortfall: 0,
      options: [],
      tracks: [sampleTracks[0]],
      status: "pending",
      created_at: "2026-12-25T00:00:00Z",
      expires_at: "2026-12-25T00:30:00Z",
    });

    await waitFor(() => expect(api.rejectProposal).toHaveBeenCalledWith("prop_stale"));
    expect(screen.queryByTestId("playlist-preview")).not.toBeInTheDocument();
  });

  it("executes AI Assistant command, displays track results and collapsible Agent Activity, and clears", async () => {
    const api = createMockApi(false);
    let resolveCmd!: (val: Awaited<ReturnType<MusicTrailAPI["runAgentCommand"]>>) => void;
    api.runAgentCommand = vi.fn().mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveCmd = resolve;
        })
    );
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("AI Assistant"));
    const input = screen.getByLabelText("AI Command Input");
    fireEvent.change(input, { target: { value: "Find me Arctic Monkeys songs" } });
    fireEvent.click(screen.getByText("Send"));

    expect(screen.getByText("Running...")).toBeInTheDocument();

    resolveCmd({
      thread_id: "t1",
      run_id: "run1",
      provider: "groq",
      model: "openai/gpt-oss-20b",
      assistant_message: "Found 2 matching track(s) in your local library.",
      tracks: sampleTracks,
      playlists: [],
      playback_command: null,
      selected_track_ids: [],
      playlist_proposal_request: null,
      clarification_options: [],
      activity: {
        user_intent: "Find Arctic Monkeys songs",
        selected_action: "search_local_tracks",
        parameters: { artist: "Arctic Monkeys" },
        goal_description: "Find Arctic Monkeys songs",
        target_count: null,
        explanation: "Searching local library.",
        requires_human_approval: false,
        action_status: "ready_for_preview",
        is_implemented: true,
        execution_status: "completed",
        iterations: 1,
        steps: [
          {
            iteration: 1,
            tool: "search_local_tracks",
            parameters: { artist: "Arctic Monkeys" },
            outcome: "Found 2 matching track(s) in local library.",
            result_count: 2,
            status: "completed",
            goal_progress: "Satisfied",
          },
        ],
        observations: ["Found 2 matching track(s) in local library."],
        requested_count: null,
        matched_count: 2,
        remaining_count: 0,
        goal_satisfied: true,
      },
    });

    await waitFor(() => expect(screen.getByTestId("assistant-track-results")).toBeInTheDocument());
    expect(screen.getByText("Found 2 matching track(s) in your local library.")).toBeInTheDocument();

    // Expand Agent Activity
    fireEvent.click(screen.getByText(/Agent Activity/));
    expect(screen.getByTestId("agent-activity-details")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Clear"));
    expect(screen.queryByTestId("assistant-track-results")).not.toBeInTheDocument();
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

    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("Settings"));
    fireEvent.click(screen.getByText("Test Connection"));
    await waitFor(() => expect(screen.getByText(/Connected to GROQ/)).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Model ID"), {
      target: { value: "llama-3.1-8b-instant" },
    });
    expect(screen.queryByText(/Connected to GROQ/)).not.toBeInTheDocument();

    // Start slow connection test, then switch provider while in-flight
    fireEvent.click(screen.getByText("Test Connection"));
    fireEvent.change(screen.getByLabelText("LLM Provider"), {
      target: { value: "nvidia" },
    });

    resolveTestConn({
      ok: true,
      provider: "groq",
      model: "llama-3.1-8b-instant",
      sample_action: "list_playlists",
    });

    await waitFor(() => expect(screen.getByLabelText("LLM Provider")).toHaveValue("nvidia"));
    expect(screen.queryByText(/Connected to GROQ/)).not.toBeInTheDocument();
  });

  it("distinguishes replacement cancellation message and fetches/saves discovered models", async () => {
    const api = createMockApi(true);
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getAllByText("Select Music Folder")[0]);
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    fireEvent.click(screen.getByLabelText("Select One"));
    fireEvent.click(screen.getByText(/Create Playlist \(1\)/));
    await waitFor(() => expect(screen.getByTestId("conflict-warning")).toBeInTheDocument());

    fireEvent.click(screen.getByText("Cancel Replacement"));
    await waitFor(() =>
      expect(
        screen.getByText(/Existing playlist replacement cancelled\. Existing playlist 'Night Drive' was preserved unchanged\./)
      ).toBeInTheDocument()
    );

    // Settings -> Fetch Available Models -> Select & Save Preferences
    fireEvent.click(screen.getByText("Settings"));
    fireEvent.click(screen.getByText("Fetch Available Models"));
    await waitFor(() => expect(screen.getByLabelText("Discovered Model Select")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Discovered Model Select"), {
      target: { value: "openai/gpt-oss-20b" },
    });
    fireEvent.click(screen.getByText("Save Preferences"));
    await waitFor(() =>
      expect(api.saveLlmPreferences).toHaveBeenCalledWith({
        provider: "groq",
        model: "openai/gpt-oss-20b",
      })
    );
  });

  it("supports mood/activity filters, music analysis controls, and HITL pending approval resume", async () => {
    const api = createMockApi(false);
    api.startAnalysis = vi.fn().mockResolvedValue({
      library_id: 1,
      status: "running",
      mode: "all",
      total_tracks: 2,
      completed_count: 1,
      cached_count: 0,
      pending_count: 1,
      failed_count: 0,
      current_track_id: "t1",
      current_track_title: "One",
      last_error: null,
    });
    api.getAnalysisStatus = vi.fn().mockResolvedValue({
      library_id: 1,
      status: "completed",
      mode: "all",
      total_tracks: 2,
      completed_count: 2,
      cached_count: 0,
      pending_count: 0,
      failed_count: 0,
      current_track_id: null,
      current_track_title: null,
      last_error: null,
    });
    api.listConversations = vi.fn().mockResolvedValue({
      conversations: [
        {
          thread_id: "conv-1",
          title: "Midnight Vibes",
          created_at: "2026-12-28T00:00:00Z",
          updated_at: "2026-12-28T00:00:00Z",
          is_active: 1,
        },
      ],
      active: {
        thread_id: "conv-1",
        title: "Midnight Vibes",
        created_at: "2026-12-28T00:00:00Z",
        updated_at: "2026-12-28T00:00:00Z",
        is_active: 1,
      },
    });
    api.getPendingApprovals = vi.fn().mockResolvedValue({
      pending: [
        {
          run_id: "run-99",
          thread_id: "conv-1",
          original_goal: "Create playlist Midnight Vibes",
          current_goal: "Create playlist Midnight Vibes",
          execution_status: "awaiting_human_approval",
          iteration_count: 1,
          pending_approval_json: "{}",
          updated_at: "2026-12-28T00:00:00Z",
        },
      ],
    });
    api.resumeAgentRun = vi.fn().mockResolvedValue({
      thread_id: "conv-1",
      run_id: "run-99",
      execution_status: "completed",
      goal_satisfied: true,
      assistant_message: "Created playlist 'Midnight Vibes'.",
    });
    api.resetLearnedPreferences = vi.fn().mockResolvedValue({ ok: true });
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getAllByText("Select Music Folder")[0]);
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    // Mood filter triggers getTracks with mood
    fireEvent.change(screen.getByLabelText("Filter by mood"), { target: { value: "Relaxing" } });
    await waitFor(() =>
      expect(api.getTracks).toHaveBeenCalledWith(expect.objectContaining({ mood: "Relaxing" }))
    );

    // Settings -> Analyze Library & Reset Learned Preferences
    fireEvent.click(screen.getByText("Settings"));
    expect(screen.getByTestId("music-analysis-settings")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Analyze Library"));
    await waitFor(() => expect(api.startAnalysis).toHaveBeenCalled());
    fireEvent.click(screen.getByText("Reset Learned Preferences"));
    await waitFor(() => expect(api.resetLearnedPreferences).toHaveBeenCalled());

    // AI Assistant -> Pending Approval banner -> Approve
    fireEvent.click(screen.getByText("AI Assistant"));
    await waitFor(() => expect(screen.getByTestId("pending-approvals-banner")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Approve"));
    await waitFor(() =>
      expect(api.resumeAgentRun).toHaveBeenCalledWith({
        threadId: "conv-1",
        runId: "run-99",
        decision: "approve",
      })
    );
  });

  it("renders Discover, Music Inbox, Unorganized, and Bulk Input views", async () => {
    const api = createMockApi(false);
    api.discoverSearch = vi.fn().mockResolvedValue({
      items: [
        {
          mbid: "mb-1",
          title: "One",
          artist: "Artist A",
          album: "Album A",
          availability_status: "local_playable",
          external_url: "https://musicbrainz.org/recording/mb-1",
        },
      ],
      ambiguous: false,
      requires_clarification: false,
    });
    api.listInbox = vi.fn().mockResolvedValue({ items: [], watch: { watching: false, watched_folder: null } });
    api.getOrganizationHistory = vi.fn().mockResolvedValue({ history: [] });
    api.createBulkBatch = vi.fn().mockResolvedValue({
      batch: {
        batch_id: "b1",
        items: [{ item_id: "i1", title: "One", artist: "Artist A", status: "found_local" }],
      },
    });
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("Discover"));
    expect(screen.getByTestId("discover-view")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("Song title..."), { target: { value: "One" } });
    fireEvent.click(screen.getByText("Search Metadata"));
    await waitFor(() => expect(api.discoverSearch).toHaveBeenCalled());
    expect(screen.getByText("Local Playable")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Music Inbox"));
    expect(screen.getByTestId("music-inbox-view")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Unorganized"));
    expect(screen.getByTestId("unorganized-view")).toBeInTheDocument();

    fireEvent.click(screen.getByText("AI Assistant"));
    fireEvent.click(screen.getByLabelText("Bulk input"));
    expect(screen.getByTestId("bulk-input-panel")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Bulk song requests"), { target: { value: "One - Artist A" } });
    fireEvent.click(screen.getByText("Process Bulk Batch"));
    await waitFor(() => expect(api.createBulkBatch).toHaveBeenCalled());
    expect(screen.getByText("found_local")).toBeInTheDocument();
  });

  it("dispatches structured continuation actions instead of raw text prompts", async () => {
    const api = createMockApi(false);
    api.runAgentCommand = vi.fn().mockResolvedValue({
      thread_id: "t-struct",
      run_id: "run-struct-1",
      provider: "groq",
      model: "openai/gpt-oss-20b",
      assistant_message: "Found 0 matching tracks.",
      tracks: [],
      playlists: [],
      playback_command: null,
      selected_track_ids: [],
      playlist_proposal_request: null,
      clarification_options: ["Relax constraints", "Cancel the request"],
      clarification_actions: [
        { action: "relax_constraints", label: "Relax constraints" },
        { action: "cancel_request", label: "Cancel the request" },
      ],
      activity: {
        user_intent: "Find relaxing songs",
        selected_action: "search_by_mood",
        parameters: { mood: "Relaxing", language: "English" },
        goal_description: "Find relaxing songs",
        target_count: 5,
        explanation: "Searching",
        requires_human_approval: false,
        action_status: "ready_for_preview",
        is_implemented: true,
        execution_status: "insufficient_results",
        iterations: 1,
        steps: [],
        observations: [],
        requested_count: 5,
        matched_count: 0,
        remaining_count: 5,
        goal_satisfied: false,
      },
    });
    api.continueAgentRun = vi.fn().mockResolvedValue({
      thread_id: "t-struct",
      run_id: "run-struct-2",
      provider: "groq",
      model: "continuation",
      assistant_message: "Found 1 of 5 requested track(s) (4 short).",
      tracks: [sampleTracks[0]],
      playlists: [],
      playback_command: null,
      selected_track_ids: ["t1"],
      playlist_proposal_request: null,
      clarification_options: ["Accept available results"],
      clarification_actions: [{ action: "accept_available_results", label: "Accept available results" }],
      activity: {
        user_intent: "Find relaxing songs",
        selected_action: "include_related_moods",
        parameters: { mood: "Relaxing", language: "English" },
        goal_description: "Find relaxing songs",
        target_count: 5,
        explanation: "Found 1 of 5 requested track(s).",
        requires_human_approval: false,
        action_status: "ready_for_preview",
        is_implemented: true,
        execution_status: "insufficient_results",
        iterations: 2,
        steps: [],
        observations: [],
        requested_count: 5,
        matched_count: 1,
        remaining_count: 4,
        goal_satisfied: false,
      },
    });
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("AI Assistant"));
    fireEvent.change(screen.getByLabelText("AI Command Input"), {
      target: { value: "Find 5 relaxing English songs" },
    });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => expect(screen.getByText("Relax constraints")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Relax constraints"));

    await waitFor(() =>
      expect(api.continueAgentRun).toHaveBeenCalledWith({
        threadId: "t-struct",
        runId: "run-struct-1",
        action: "relax_constraints",
      })
    );
    // Continuation renders full track card and follow-up action
    await waitFor(() => expect(screen.getByText("Accept available results")).toBeInTheDocument());
    expect(screen.getByTestId("assistant-track-results")).toBeInTheDocument();
    expect(api.runAgentCommand).toHaveBeenCalledTimes(1);
  });

  it("renders inline approval card immediately on awaiting_human_approval and refreshes pending approvals", async () => {
    const api = createMockApi(false);
    api.runAgentCommand = vi.fn().mockResolvedValue({
      thread_id: "t-inline",
      run_id: "run-inline-1",
      provider: "groq",
      model: "openai/gpt-oss-20b",
      assistant_message: "Prepared mood update for 'One' by Artist A: Romantic.",
      tracks: [],
      playlists: [],
      playback_command: null,
      selected_track_ids: [],
      playlist_proposal_request: null,
      pending_approval: {
        proposal_id: "prop-mood-1",
        operation_type: "update_track_mood",
        track_id: "t1",
        title: "One",
        artist: "Artist A",
        existing_moods: [],
        moods: ["Romantic"],
        consequences: "Updates SQLite mood classification only.",
      },
      clarification_options: [],
      clarification_actions: [],
      activity: {
        user_intent: "Mark One as Romantic",
        selected_action: "update_track_mood",
        parameters: { title: "One", moods: ["Romantic"] },
        goal_description: "Mark One as Romantic",
        target_count: null,
        explanation: "Preparing mood update",
        requires_human_approval: true,
        action_status: "ready_for_preview",
        is_implemented: true,
        execution_status: "awaiting_human_approval",
        iterations: 1,
        steps: [],
        observations: [],
        requested_count: null,
        matched_count: null,
        remaining_count: null,
        goal_satisfied: false,
      },
    });
    api.getPendingApprovals = vi.fn().mockResolvedValue({ pending: [] });
    api.resumeAgentRun = vi.fn().mockResolvedValue({
      thread_id: "t-inline",
      run_id: "run-inline-1",
      execution_status: "completed",
      goal_satisfied: true,
      assistant_message: "Updated moods for 'One' to Romantic.",
    });
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("AI Assistant"));
    fireEvent.change(screen.getByLabelText("AI Command Input"), {
      target: { value: "Mark One as Romantic" },
    });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => expect(screen.getByTestId("inline-approval-card")).toBeInTheDocument());
    expect(api.getPendingApprovals).toHaveBeenCalled();
    expect(screen.getAllByText(/Artist A/).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(api.resumeAgentRun).toHaveBeenCalledWith(
        expect.objectContaining({
          threadId: "t-inline",
          runId: "run-inline-1",
          decision: "approve",
        })
      )
    );
    expect(screen.getByText("Resolved")).toBeInTheDocument();
  });

  it("displays recommendation relevance score separately from classification confidence and shows analysis stats controls", async () => {
    const api = createMockApi(true);
    api.getAnalysisStats = vi.fn().mockResolvedValue({
      total_tracks: 12,
      locally_analyzed: 10,
      cloud_enriched: 4,
      unknown_language: 2,
      failed_tracks: 1,
      remaining_tracks: 2,
    });
    api.startAnalysis = vi.fn().mockResolvedValue({
      status: "running",
      total: 12,
      completed: 0,
      pending: 12,
      failed: 0,
      current_track: null,
      last_error: null,
      mode: "enrich_missing",
    });
    api.runAgentCommand = vi.fn().mockResolvedValue({
      thread_id: "t-rel",
      run_id: "run-rel",
      provider: "groq",
      model: "openai/gpt-oss-20b",
      assistant_message: "Found 1 matching track.",
      tracks: [
        {
          ...sampleTracks[0],
          score: 0.87,
          confidence: 0.62,
          moods: ["Relaxing"],
          reason: "Mood match: Relaxing",
        },
      ],
      playlists: [],
      playback_command: null,
      selected_track_ids: [],
      playlist_proposal_request: null,
      clarification_options: [],
      clarification_actions: [],
      activity: {
        user_intent: "Find relaxing songs",
        selected_action: "search_by_mood",
        parameters: { mood: "Relaxing" },
        goal_description: "Find relaxing songs",
        target_count: 1,
        explanation: "Searching mood profiles.",
        requires_human_approval: false,
        action_status: "ready_for_preview",
        is_implemented: true,
        execution_status: "completed",
        iterations: 1,
        steps: [],
        observations: [],
        requested_count: 1,
        matched_count: 1,
        remaining_count: 0,
        goal_satisfied: true,
      },
    });
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getAllByText("Select Music Folder")[0]);
    await waitFor(() => expect(screen.getByText("One")).toBeInTheDocument());

    fireEvent.click(screen.getByText("AI Assistant"));
    fireEvent.change(screen.getByLabelText("AI Command Input"), {
      target: { value: "Find relaxing songs" },
    });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => expect(screen.getByText(/Relevance 0\.87/)).toBeInTheDocument());
    expect(screen.getByText(/Class\. conf\. 62%/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("Settings"));
    await waitFor(() => expect(screen.getByTestId("analysis-stats")).toBeInTheDocument());
    expect(screen.getByTestId("analysis-stats")).toHaveTextContent("Total: 12 · Local: 10 · Cloud: 4");
    fireEvent.click(screen.getByRole("button", { name: "Enrich Missing Info" }));
    await waitFor(() =>
      expect(api.startAnalysis).toHaveBeenCalledWith(
        expect.objectContaining({
          rootPath: "D:\\TempMusic",
          mode: "enrich_missing",
        })
      )
    );
    expect(screen.getByRole("button", { name: "Force Full Reanalysis" })).toBeInTheDocument();
  });

  it("renders interactive online candidate cards and supports authorized download preview/approval in Music Inbox", async () => {
    const api = createMockApi(true);
    api.downloadAuthorizedAudio = vi.fn().mockResolvedValue({
      imported: { inbox_id: "inb-dl-1", status: "unorganized", source_type: "authorized_download" },
    });
    api.runAgentCommand = vi.fn().mockResolvedValue({
      thread_id: "t-online",
      run_id: "run-online",
      provider: "groq",
      model: "openai/gpt-oss-20b",
      assistant_message: "Found 1 online metadata match(es) on MusicBrainz.",
      tracks: [],
      online_candidates: [
        {
          mbid: "mbid-999",
          title: "Online Track",
          artist: "Remote Artist",
          album: "Remote Album",
          duration_sec: 210,
          source: "MusicBrainz",
          availability_status: "online_metadata",
          local_track_id: null,
          authorized_download_url: null,
        },
      ],
      playlists: [],
      playback_command: null,
      selected_track_ids: [],
      playlist_proposal_request: null,
      clarification_options: [],
      clarification_actions: [],
      activity: {
        user_intent: "Search online for Online Track",
        selected_action: "search_online_music",
        parameters: { query: "Online Track" },
        goal_description: "Search online for Online Track",
        target_count: 1,
        explanation: "Searching MusicBrainz.",
        requires_human_approval: false,
        action_status: "ready_for_preview",
        is_implemented: true,
        execution_status: "completed",
        iterations: 1,
        steps: [],
        observations: [],
        requested_count: 1,
        matched_count: 1,
        remaining_count: 0,
        goal_satisfied: true,
      },
    });
    window.musictrail = api;

    render(<App />);
    await waitFor(() => expect(screen.getByText("Backend Ready")).toBeInTheDocument());

    fireEvent.click(screen.getByText("AI Assistant"));
    fireEvent.change(screen.getByLabelText("AI Command Input"), {
      target: { value: "Search online for Online Track" },
    });
    fireEvent.click(screen.getByText("Send"));

    await waitFor(() => expect(screen.getByTestId("assistant-online-candidates")).toBeInTheDocument());
    expect(screen.getByText("Source: MusicBrainz")).toBeInTheDocument();
    expect(screen.getByText("Online Metadata Only")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Music Inbox"));
    await waitFor(() => expect(screen.getByTestId("authorized-download-panel")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Authorized audio URL"), {
      target: { value: "https://archive.org/download/cc0/sample.mp3" },
    });
    fireEvent.change(screen.getByLabelText("Target filename"), {
      target: { value: "sample.mp3" },
    });
    fireEvent.click(screen.getByLabelText("I confirm these recordings are authorized for download"));
    fireEvent.click(screen.getByRole("button", { name: "Preview Download" }));

    await waitFor(() => expect(screen.getByTestId("authorized-download-queue")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Approve & Download" }));
    await waitFor(() =>
      expect(api.downloadAuthorizedAudio).toHaveBeenCalledWith(
        expect.objectContaining({
          url: "https://archive.org/download/cc0/sample.mp3",
          filename: "sample.mp3",
        })
      )
    );
  });
});
