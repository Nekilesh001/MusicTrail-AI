import { _electron as electron, expect, test } from "@playwright/test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

function writePlayableWav(filePath: string, durationSec = 4, freqHz = 440): void {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const sampleRate = 16000;
  const numChannels = 1;
  const bitsPerSample = 16;
  const numSamples = Math.floor(sampleRate * durationSec);
  const dataSize = numSamples * numChannels * (bitsPerSample / 8);
  const buf = Buffer.alloc(44 + dataSize);

  buf.write("RIFF", 0);
  buf.writeUInt32LE(36 + dataSize, 4);
  buf.write("WAVE", 8);
  buf.write("fmt ", 12);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(numChannels, 22);
  buf.writeUInt32LE(sampleRate, 24);
  buf.writeUInt32LE(sampleRate * numChannels * (bitsPerSample / 8), 28);
  buf.writeUInt16LE(numChannels * (bitsPerSample / 8), 32);
  buf.writeUInt16LE(bitsPerSample, 34);
  buf.write("data", 36);
  buf.writeUInt32LE(dataSize, 40);

  for (let i = 0; i < numSamples; i += 1) {
    const sample = Math.round(12000 * Math.sin((2 * Math.PI * freqHz * i) / sampleRate));
    buf.writeInt16LE(sample, 44 + i * 2);
  }
  fs.writeFileSync(filePath, buf);
}

function createTempLibrary(baseDir: string): string {
  const root = path.join(baseDir, "TempMusicLib");
  fs.mkdirSync(root, { recursive: true });
  for (let i = 1; i <= 10; i += 1) {
    const folder = i <= 6 ? "Artist Alpha" : "Artist Beta";
    writePlayableWav(path.join(root, folder, `Track ${i}.wav`), 4, 300 + i * 25);
  }
  fs.writeFileSync(path.join(root, "Artist Beta", "Unsupported.m4a"), "FAKE_M4A");
  return root;
}

test("Electron desktop E2E: scan, play, seek 25/50/90%, reject, approve, conflict, restart", async () => {
  const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), "musictrail-e2e-"));
  const libRoot = createTempLibrary(tmpBase);
  const userDataDir = path.join(tmpBase, "userData");
  const frontendDir = path.resolve(__dirname, "..");

  const launchEnv: Record<string, string> = {
    MUSICTRAIL_USE_DIST: "1",
    MUSICTRAIL_USER_DATA_DIR: userDataDir,
  };
  for (const [k, v] of Object.entries(process.env)) {
    if (k !== "ELECTRON_RUN_AS_NODE" && typeof v === "string") {
      launchEnv[k] = v;
    }
  }

  const electronApp = await electron.launch({
    args: ["."],
    cwd: frontendDir,
    env: launchEnv,
  });

  try {
    const page = await electronApp.firstWindow();
    await page.setViewportSize({ width: 1280, height: 720 });

    await expect(page.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });

    // Task 1: Verify runtime preload bridge availability in Electron BrowserWindow
    const bridgeTypes = await page.evaluate(() => ({
      getLlmModels: typeof window.musictrail.getLlmModels,
      saveLlmPreferences: typeof window.musictrail.saveLlmPreferences,
      runAgentCommand: typeof window.musictrail.runAgentCommand,
    }));
    expect(bridgeTypes.getLlmModels).toBe("function");
    expect(bridgeTypes.saveLlmPreferences).toBe("function");
    expect(bridgeTypes.runAgentCommand).toBe("function");

    // Verify Fetch Available Models through real Electron Settings UI (mocked IPC backend response)
    await electronApp.evaluate(({ ipcMain }) => {
      ipcMain.removeHandler("musictrail:getLlmStatus");
      ipcMain.handle("musictrail:getLlmStatus", () => ({
        active_provider: "groq",
        active_model: "openai/gpt-oss-20b",
        active_key_configured: true,
        providers: {
          groq: { key_configured: true, default_model: "openai/gpt-oss-20b" },
          nvidia: { key_configured: false, default_model: "" },
        },
      }));
      ipcMain.removeHandler("musictrail:getLlmModels");
      ipcMain.handle("musictrail:getLlmModels", () => ({
        provider: "groq",
        models: [
          { id: "openai/gpt-oss-20b", owned_by: "OpenAI", is_chat_candidate: true },
          { id: "whisper-large-v3", owned_by: "OpenAI", is_chat_candidate: false },
        ],
      }));
    });
    // Reload page so getLlmStatus picks up key_configured=true from mocked IPC
    await page.reload();
    await expect(page.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await page.getByRole("button", { name: "Fetch Available Models" }).click();
    await expect(page.getByLabel("Discovered Model Select")).toBeVisible();
    await page.getByRole("button", { name: "Home", exact: true }).click();

    // Stub native folder dialog to return generated temporary library
    await electronApp.evaluate(({ dialog }, targetRoot) => {
      dialog.showOpenDialog = async () => ({
        canceled: false,
        filePaths: [targetRoot],
      });
    }, libRoot);

    await page.getByRole("button", { name: "Select Music Folder" }).first().click();
    await expect(page.getByText("Tracks (10)")).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("scan-summary")).toContainText("10 indexed");
    await expect(page.getByTestId("scan-summary")).toContainText("1 unsupported");

    // Search/filter
    await page.getByPlaceholder("Search title, artist, album, or path...").fill("Track 1");
    await expect(page.getByText("Track 1", { exact: true })).toBeVisible();
    await page.getByPlaceholder("Search title, artist, album, or path...").fill("");

    // Play audio and verify real seeking at 25%, 50%, 90%
    await page.getByLabel("Play Track 1", { exact: true }).click();
    const audioReady = await page.waitForFunction(() => {
      const audio = document.querySelector("audio");
      return Boolean(audio && Number.isFinite(audio.duration) && audio.duration >= 3.5);
    });
    expect(await audioReady.jsonValue()).toBe(true);

    for (const pct of [0.25, 0.5, 0.9]) {
      const actualTime = await page.evaluate(async (fraction) => {
        const audio = document.querySelector("audio")!;
        const target = audio.duration * fraction;
        await new Promise<void>((resolve) => {
          const onSeeked = () => {
            audio.removeEventListener("seeked", onSeeked);
            resolve();
          };
          audio.addEventListener("seeked", onSeeked);
          audio.currentTime = target;
          setTimeout(resolve, 1500);
        });
        return { currentTime: audio.currentTime, target, duration: audio.duration };
      }, pct);
      expect(Math.abs(actualTime.currentTime - actualTime.target)).toBeLessThan(0.5);
    }

    // Select 1 song -> preview modal -> Reject -> no file written
    await page.getByLabel("Select Track 1", { exact: true }).click();
    await page.getByRole("button", { name: /Create Playlist \(1\)/ }).click();
    await expect(page.getByTestId("playlist-preview")).toBeVisible();

    await page.getByRole("button", { name: "Reject / Cancel" }).click();
    await expect(page.getByTestId("playlist-preview")).not.toBeVisible();
    expect(fs.existsSync(path.join(libRoot, "Playlists", "Night Drive.m3u8"))).toBe(false);

    // Reopen modal -> Approve & Create -> verify physical M3U8 file
    await page.getByRole("button", { name: /Create Playlist \(1\)/ }).click();
    await expect(page.getByTestId("playlist-preview")).toBeVisible();
    const shotsDir = path.join(
      "C:",
      "Users",
      "NEKILESH",
      ".gemini",
      "antigravity",
      "brain",
      "bb8071d7-d458-4a92-8770-6a45edc6d20c",
      "scratch",
      "screenshots"
    );
    fs.mkdirSync(shotsDir, { recursive: true });
    await page.screenshot({ path: path.join(shotsDir, "playlist-modal-1280x720.png") });
    await page.getByRole("button", { name: "Approve & Create .m3u8" }).click();
    await expect(page.getByTestId("playlist-preview")).not.toBeVisible();

    const m3u8Path = path.join(libRoot, "Playlists", "Night Drive.m3u8");
    expect(fs.existsSync(m3u8Path)).toBe(true);

    // Duplicate playlist conflict detection
    await page.getByRole("button", { name: "My Library" }).click();
    await page.getByRole("button", { name: /Create Playlist \(1\)/ }).click();
    await expect(page.getByTestId("conflict-warning")).toBeVisible();
    await page.getByRole("button", { name: "Cancel Replacement" }).click();

    // Responsive check at 1366x768 & 1920x1080
    for (const vp of [
      { width: 1366, height: 768 },
      { width: 1536, height: 864 },
      { width: 1920, height: 1080 },
    ]) {
      await page.setViewportSize(vp);
      const box = await page.getByTestId("audio-player").boundingBox();
      expect(box).not.toBeNull();
      expect(box!.y + box!.height).toBeLessThanOrEqual(vp.height + 1);
    }
  } finally {
    await electronApp.close();
  }

  // Restart Electron and verify saved playlist persists
  const relaunched = await electron.launch({
    args: ["."],
    cwd: frontendDir,
    env: launchEnv,
  });
  try {
    const page2 = await relaunched.firstWindow();
    await expect(page2.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });
    await page2.getByRole("button", { name: "Playlists", exact: true }).click();
    await expect(page2.getByText("Night Drive", { exact: true })).toBeVisible({ timeout: 10000 });
    await page2.getByRole("button", { name: "Open", exact: true }).first().click();
    await expect(page2.getByTestId("opened-playlist")).toContainText("1/1 valid");
  } finally {
    await relaunched.close();
    fs.rmSync(tmpBase, { recursive: true, force: true });
  }
});

test("Electron desktop E2E: AI command playback advances actual audio.currentTime and supports repeat play", async () => {
  const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), "musictrail-e2e-aiplay-"));
  const libRoot = path.join(tmpBase, "TempAiMusic");
  writePlayableWav(path.join(libRoot, "Arctic Monkeys", "Do I Wanna Know.wav"), 4, 440);
  const userDataDir = path.join(tmpBase, "userData");
  const frontendDir = path.resolve(__dirname, "..");

  const launchEnv: Record<string, string> = {
    MUSICTRAIL_USE_DIST: "1",
    MUSICTRAIL_USER_DATA_DIR: userDataDir,
  };
  for (const [k, v] of Object.entries(process.env)) {
    if (k !== "ELECTRON_RUN_AS_NODE" && typeof v === "string") {
      launchEnv[k] = v;
    }
  }

  const electronApp = await electron.launch({
    args: ["."],
    cwd: frontendDir,
    env: launchEnv,
  });

  try {
    const page = await electronApp.firstWindow();
    await expect(page.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });

    await electronApp.evaluate(({ dialog }, targetRoot) => {
      dialog.showOpenDialog = async () => ({
        canceled: false,
        filePaths: [targetRoot],
      });
    }, libRoot);

    await page.getByRole("button", { name: "Select Music Folder" }).first().click();
    await expect(page.getByText("Tracks (1)")).toBeVisible({ timeout: 15000 });

    const firstTrackInfo = await page.evaluate(async (root) => {
      const res = await window.musictrail.getTracks({ rootPath: root });
      return res.tracks[0];
    }, libRoot);

    // Mock only the external LLM agent response to issue a real play_track command
    await electronApp.evaluate(({ ipcMain }, track) => {
      let count = 0;
      ipcMain.removeHandler("musictrail:runAgentCommand");
      ipcMain.handle("musictrail:runAgentCommand", () => {
        count += 1;
        return {
          thread_id: "e2e-pb",
          run_id: `run-${count}`,
          provider: "groq",
          model: "openai/gpt-oss-20b",
          assistant_message: `Starting playback of '${track.title}' by ${track.artist}...`,
          tracks: [track],
          playlists: [],
          playback_command: {
            request_id: `req-${count}`,
            action: "play",
            track: {
              track_id: track.track_id,
              title: track.title,
              artist: track.artist,
            },
          },
          selected_track_ids: [],
          playlist_proposal_request: null,
          clarification_options: [],
          activity: {
            user_intent: "Play the first one",
            selected_action: "play_track",
            parameters: { index: 1 },
            goal_description: "Play first track",
            target_count: null,
            explanation: "Playing track.",
            requires_human_approval: false,
            action_status: "ready_for_preview",
            is_implemented: true,
            execution_status: "awaiting_playback_confirmation",
            iterations: 1,
            steps: [],
            observations: ["Dispatched playback request."],
            requested_count: null,
            matched_count: 1,
            remaining_count: 0,
            goal_satisfied: false,
          },
        };
      });
      ipcMain.removeHandler("musictrail:acknowledgePlayback");
      ipcMain.handle("musictrail:acknowledgePlayback", (_e, args) => ({
        thread_id: args.threadId || "e2e-pb",
        request_id: args.requestId,
        status: args.status,
        goal_satisfied: args.status === "playing",
        execution_status: args.status === "playing" ? "completed" : "playback_failed",
        message: `Playing '${track.title}' by ${track.artist}.`,
      }));
    }, firstTrackInfo);

    await page.getByRole("button", { name: "AI Assistant", exact: true }).click();
    await page.getByLabel("AI Command Input").fill("Play the first one");
    await page.getByRole("button", { name: "Send", exact: true }).click();

    // Verify actual HTMLAudioElement is playing and currentTime advances naturally
    await page.waitForFunction(() => {
      const audio = document.querySelector("audio");
      return Boolean(audio && !audio.paused && audio.currentTime > 0.1);
    }, { timeout: 10000 });

    const t1 = await page.evaluate(() => document.querySelector("audio")!.currentTime);
    await page.waitForTimeout(400);
    const t2 = await page.evaluate(() => document.querySelector("audio")!.currentTime);
    expect(t2).toBeGreaterThan(t1);

    // Repeat command for the SAME track must also play cleanly
    await page.getByLabel("AI Command Input").fill("Play the first one");
    await page.getByRole("button", { name: "Send", exact: true }).click();
    await page.waitForFunction(() => {
      const audio = document.querySelector("audio");
      return Boolean(audio && !audio.paused);
    }, { timeout: 10000 });
  } finally {
    await electronApp.close();
    fs.rmSync(tmpBase, { recursive: true, force: true });
  }
});

test("Electron desktop E2E: modal footer visible & scrollable for 1, 5, 10, 50, 100 tracks + Settings visible", async () => {
  const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), "musictrail-e2e-100-"));
  const libRoot = path.join(tmpBase, "TempMusic100");
  fs.mkdirSync(libRoot, { recursive: true });
  for (let i = 1; i <= 100; i += 1) {
    writePlayableWav(path.join(libRoot, "Bulk Artist", `Song ${String(i).padStart(3, "0")}.wav`), 1, 440);
  }
  const userDataDir = path.join(tmpBase, "userData");
  const frontendDir = path.resolve(__dirname, "..");

  const launchEnv: Record<string, string> = {
    MUSICTRAIL_USE_DIST: "1",
    MUSICTRAIL_USER_DATA_DIR: userDataDir,
  };
  for (const [k, v] of Object.entries(process.env)) {
    if (k !== "ELECTRON_RUN_AS_NODE" && typeof v === "string") {
      launchEnv[k] = v;
    }
  }

  const electronApp = await electron.launch({
    args: ["."],
    cwd: frontendDir,
    env: launchEnv,
  });

  try {
    const page = await electronApp.firstWindow();
    await page.setViewportSize({ width: 1280, height: 720 });
    await expect(page.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });

    // Task 1: Verify runtime preload bridge availability in Electron BrowserWindow
    const bridgeTypes = await page.evaluate(() => ({
      getLlmModels: typeof window.musictrail.getLlmModels,
      saveLlmPreferences: typeof window.musictrail.saveLlmPreferences,
      runAgentCommand: typeof window.musictrail.runAgentCommand,
    }));
    expect(bridgeTypes.getLlmModels).toBe("function");
    expect(bridgeTypes.saveLlmPreferences).toBe("function");
    expect(bridgeTypes.runAgentCommand).toBe("function");

    // Verify Fetch Available Models through real Electron Settings UI (mocked IPC backend response)
    await electronApp.evaluate(({ ipcMain }) => {
      ipcMain.removeHandler("musictrail:getLlmStatus");
      ipcMain.handle("musictrail:getLlmStatus", () => ({
        active_provider: "groq",
        active_model: "openai/gpt-oss-20b",
        active_key_configured: true,
        providers: {
          groq: { key_configured: true, default_model: "openai/gpt-oss-20b" },
          nvidia: { key_configured: false, default_model: "" },
        },
      }));
      ipcMain.removeHandler("musictrail:getLlmModels");
      ipcMain.handle("musictrail:getLlmModels", () => ({
        provider: "groq",
        models: [
          { id: "openai/gpt-oss-20b", owned_by: "OpenAI", is_chat_candidate: true },
          { id: "whisper-large-v3", owned_by: "OpenAI", is_chat_candidate: false },
        ],
      }));
    });
    // Reload page so getLlmStatus picks up key_configured=true from mocked IPC
    await page.reload();
    await expect(page.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await page.getByRole("button", { name: "Fetch Available Models" }).click();
    await expect(page.getByLabel("Discovered Model Select")).toBeVisible();
    await page.getByRole("button", { name: "Home", exact: true }).click();

    await electronApp.evaluate(({ dialog }, targetRoot) => {
      dialog.showOpenDialog = async () => ({
        canceled: false,
        filePaths: [targetRoot],
      });
    }, libRoot);

    await page.getByRole("button", { name: "Select Music Folder" }).first().click();
    await expect(page.getByText("Tracks (100)")).toBeVisible({ timeout: 20000 });

    // Verify Settings -> Test Connection is visible & clickable without clipping
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    const testConnBtn = page.getByRole("button", { name: "Test Connection" });
    await expect(testConnBtn).toBeVisible();
    const testConnBox = await testConnBtn.boundingBox();
    expect(testConnBox).not.toBeNull();
    expect(testConnBox!.y + testConnBox!.height).toBeLessThanOrEqual(720);

    // Return to My Library and test modal at 1, 5, 10, 50, 100 tracks
    await page.getByRole("button", { name: "My Library", exact: true }).click();
    let selectedSoFar = 0;
    for (const targetCount of [1, 5, 10, 50, 100]) {
      await page.evaluate(
        ({ fromIdx, toIdx }) => {
          const boxes = document.querySelectorAll<HTMLInputElement>(
            'tbody input[type="checkbox"]'
          );
          for (let i = fromIdx; i < toIdx; i += 1) {
            boxes[i]?.click();
          }
        },
        { fromIdx: selectedSoFar, toIdx: targetCount }
      );
      selectedSoFar = targetCount;

      await page.getByRole("button", { name: new RegExp(`Create Playlist \\(${targetCount}\\)`) }).click();
      await expect(page.getByTestId("playlist-preview")).toBeVisible();

      for (const btnName of ["Edit Selection", "Reject / Cancel", "Approve & Create .m3u8"]) {
        const btn = page.getByRole("button", { name: btnName });
        await expect(btn).toBeVisible();
        const box = await btn.boundingBox();
        expect(box).not.toBeNull();
        expect(box!.width).toBeGreaterThan(20);
        expect(box!.height).toBeGreaterThan(20);
        expect(box!.y + box!.height).toBeLessThanOrEqual(720);
      }

      if (targetCount >= 10) {
        const scrollInfo = await page.evaluate(() => {
          const list = document.querySelector(".modal-track-list") as HTMLElement;
          return { scrollHeight: list.scrollHeight, clientHeight: list.clientHeight };
        });
        expect(scrollInfo.scrollHeight).toBeGreaterThan(scrollInfo.clientHeight);
      }

      await page.getByRole("button", { name: "Reject / Cancel" }).click();
      await expect(page.getByTestId("playlist-preview")).not.toBeVisible();
    }
  } finally {
    await electronApp.close();
    fs.rmSync(tmpBase, { recursive: true, force: true });
  }
});


test("Electron desktop E2E: insufficient artist search, continuation cards, partial accept, stale rejection & mood persistence", async () => {
  const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), "musictrail-b11-e2e-"));
  const libRoot = path.join(tmpBase, "music");
  const userDataDir = path.join(tmpBase, "userdata");
  fs.mkdirSync(libRoot, { recursive: true });
  writePlayableWav(path.join(libRoot, "Track_One.wav"), 320, 1.5);
  writePlayableWav(path.join(libRoot, "Track_Two.wav"), 440, 1.5);

  const frontendDir = path.resolve(__dirname, "..");
  const launchEnv: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) {
    if (k !== "ELECTRON_RUN_AS_NODE" && typeof v === "string") launchEnv[k] = v;
  }
  launchEnv.MUSICTRAIL_USER_DATA_DIR = userDataDir;
  launchEnv.MUSICTRAIL_USE_DIST = "1";

  const electronApp = await electron.launch({
    args: ["."],
    cwd: frontendDir,
    env: launchEnv,
  });

  try {
    const page = await electronApp.firstWindow();
    await expect(page.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });

    await electronApp.evaluate(({ dialog }, targetRoot) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [targetRoot] });
    }, libRoot);

    await page.getByRole("button", { name: "Select Music Folder" }).first().click();
    await expect(page.getByText("Tracks (2)")).toBeVisible({ timeout: 15000 });

    // Edit mood on Track_One and verify persistence
    await page.getByRole("button", { name: "Edit moods for Track_One" }).click();
    await page.getByRole("button", { name: "Romantic" }).click();
    await page.getByRole("button", { name: "Save Moods" }).click();
    await expect(page.locator("tbody").getByText("Romantic")).toBeVisible();

    // Mock IPC runAgentCommand + continueAgentRun to test full continuation UI flow
    await page.evaluate(() => {
      const orig = window.musictrail;
      window.musictrail.getLlmStatus = async () => ({
        active_provider: "groq",
        active_model: "openai/gpt-oss-20b",
        active_key_configured: true,
        providers: {
          groq: { key_configured: true, default_model: "openai/gpt-oss-20b" },
          nvidia: { key_configured: false, default_model: "" },
        },
      });
      window.musictrail.runAgentCommand = async () => ({
        thread_id: "e2e-cont",
        run_id: "e2e-run-1",
        provider: "groq",
        model: "openai/gpt-oss-20b",
        assistant_message: "Found 1 matching track(s), 4 short of 5.",
        tracks: [],
        playlists: [],
        playback_command: null,
        selected_track_ids: [],
        playlist_proposal_request: null,
        clarification_options: ["Relax constraints", "Accept available results"],
        clarification_actions: [
          { action: "relax_constraints", label: "Relax constraints" },
          { action: "accept_available_results", label: "Accept available results" },
        ],
        activity: {
          user_intent: "Find 5 songs",
          selected_action: "search_local_tracks",
          parameters: { artist: "Unknown Artist" },
          goal_description: "Find 5 songs",
          target_count: 5,
          explanation: "Found 1 of 5",
          requires_human_approval: false,
          action_status: "ready_for_preview",
          is_implemented: true,
          execution_status: "insufficient_results",
          iterations: 1,
          steps: [],
          observations: [],
          requested_count: 5,
          matched_count: 1,
          remaining_count: 4,
          goal_satisfied: false,
        },
      });
      const usedRuns = new Set<string>();
      window.musictrail.continueAgentRun = async ({ runId, action }) => {
        if (usedRuns.has(runId)) throw new Error("Continuation is stale.");
        usedRuns.add(runId);
        if (action === "relax_constraints") {
          return {
            thread_id: "e2e-cont",
            run_id: "e2e-run-2",
            provider: "groq",
            model: "continuation",
            assistant_message: "Choose which constraint to relax:",
            tracks: [],
            playlists: [],
            playback_command: null,
            selected_track_ids: [],
            playlist_proposal_request: null,
            clarification_options: ["Include related moods", "Accept available results"],
            clarification_actions: [
              { action: "include_related_moods", label: "Include related moods" },
              { action: "accept_available_results", label: "Accept available results" },
            ],
            activity: {
              user_intent: "Relax",
              selected_action: "relax_constraints",
              parameters: {},
              goal_description: "Relax",
              target_count: 5,
              explanation: "Choose option",
              requires_human_approval: false,
              action_status: "ready_for_preview",
              is_implemented: true,
              execution_status: "clarification_needed",
              iterations: 2,
              steps: [],
              observations: [],
              requested_count: 5,
              matched_count: 1,
              remaining_count: 4,
              goal_satisfied: false,
            },
          };
        }
        const tracksRes = await orig.getTracks({ rootPath: "" }).catch(() => ({ tracks: [] }));
        return {
          thread_id: "e2e-cont",
          run_id: "e2e-run-3",
          provider: "groq",
          model: "continuation",
          assistant_message: "Accepted 1 available track(s).",
          tracks: tracksRes.tracks.slice(0, 1),
          playlists: [],
          playback_command: null,
          selected_track_ids: [],
          playlist_proposal_request: null,
          clarification_options: [],
          clarification_actions: [],
          activity: {
            user_intent: "Accept",
            selected_action: action,
            parameters: {},
            goal_description: "Accept",
            target_count: 1,
            explanation: "Accepted",
            requires_human_approval: false,
            action_status: "ready_for_preview",
            is_implemented: true,
            execution_status: "completed",
            iterations: 3,
            steps: [],
            observations: [],
            requested_count: 1,
            matched_count: 1,
            remaining_count: 0,
            goal_satisfied: true,
          },
        };
      };
    });

    await page.getByRole("button", { name: "AI Assistant", exact: true }).click();
    await page.getByLabel("AI Command Input").fill("Find 5 songs by Unknown Artist");
    await page.getByRole("button", { name: "Send" }).click();

    await expect(page.getByRole("button", { name: "Relax constraints" })).toBeVisible({ timeout: 15000 });
    await page.getByRole("button", { name: "Relax constraints" }).click();
    await expect(page.getByRole("button", { name: "Include related moods" })).toBeVisible({ timeout: 10000 });

    // Clicking stale Relax constraints button again surfaces stale error
    await page.getByRole("button", { name: "Relax constraints" }).first().click();
    await expect(page.getByRole("alert")).toContainText("stale");

    // Reduce requested count on fresh run_id -> completes goal and renders continuation track cards
    await page.getByRole("button", { name: "Reduce requested count" }).click();
    await expect(page.getByText(/Found 2 of 2 requested track\(s\)/)).toBeVisible({ timeout: 10000 });
    await expect(page.getByTestId("assistant-track-results").last()).toBeVisible();
  } finally {
    await electronApp.close();
    fs.rmSync(tmpBase, { recursive: true, force: true });
  }
});


test("Electron desktop E2E: inline mood approval card appears immediately and enables subsequent romantic search", async () => {
  const tmpBase = fs.mkdtempSync(path.join(os.tmpdir(), "musictrail-inline-e2e-"));
  const libRoot = path.join(tmpBase, "music");
  const userDataDir = path.join(tmpBase, "userdata");
  fs.mkdirSync(libRoot, { recursive: true });
  writePlayableWav(path.join(libRoot, "Track_Romantic.wav"), 330, 1.5);

  const frontendDir = path.resolve(__dirname, "..");
  const launchEnv: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) {
    if (k !== "ELECTRON_RUN_AS_NODE" && typeof v === "string") launchEnv[k] = v;
  }
  launchEnv.MUSICTRAIL_USER_DATA_DIR = userDataDir;
  launchEnv.MUSICTRAIL_USE_DIST = "1";

  const electronApp = await electron.launch({
    args: ["."],
    cwd: frontendDir,
    env: launchEnv,
  });

  try {
    const page = await electronApp.firstWindow();
    await expect(page.getByText("Backend Ready")).toBeVisible({ timeout: 15000 });

    await electronApp.evaluate(({ dialog }, targetRoot) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [targetRoot] });
    }, libRoot);

    await page.getByRole("button", { name: "Select Music Folder" }).first().click();
    await expect(page.getByText("Tracks (1)")).toBeVisible({ timeout: 15000 });

    const trackInfo = await page.evaluate(async (root) => {
      const res = await window.musictrail.getTracks({ rootPath: root });
      return res.tracks[0];
    }, libRoot);

    await electronApp.evaluate(({ ipcMain }, track) => {
      let approvedRomantic = false;
      ipcMain.removeHandler("musictrail:runAgentCommand");
      ipcMain.handle("musictrail:runAgentCommand", (_e, args) => {
        const cmd = String(args?.command || "").toLowerCase();
        if (cmd.includes("mark")) {
          return {
            thread_id: args.threadId || "default",
            run_id: "e2e-mood-run-1",
            provider: "groq",
            model: "openai/gpt-oss-20b",
            assistant_message: `Prepared mood update for '${track.title}' by ${track.artist}: Romantic. Please approve, modify, or reject this change.`,
            tracks: [],
            playlists: [],
            playback_command: null,
            selected_track_ids: [],
            playlist_proposal_request: null,
            pending_approval: {
              proposal_id: "e2e-prop-mood-1",
              operation_type: "update_track_mood",
              track_id: track.track_id,
              title: track.title,
              artist: track.artist,
              existing_moods: [],
              moods: ["Romantic"],
              consequences: "Updates SQLite mood classification as a human override; original audio files are not modified.",
            },
            clarification_options: [],
            clarification_actions: [],
            activity: {
              user_intent: "Mark Track_Romantic as romantic",
              selected_action: "update_track_mood",
              parameters: { title: track.title, moods: ["Romantic"] },
              goal_description: "Mark Track_Romantic as romantic",
              target_count: null,
              explanation: "Requesting approval",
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
          };
        }
        return {
          thread_id: args.threadId || "default",
          run_id: "e2e-mood-run-2",
          provider: "groq",
          model: "openai/gpt-oss-20b",
          assistant_message: approvedRomantic
            ? "Found 1 track(s) matching your mood request."
            : "No matching tracks found.",
          tracks: approvedRomantic ? [track] : [],
          playlists: [],
          playback_command: null,
          selected_track_ids: [],
          playlist_proposal_request: null,
          clarification_options: [],
          clarification_actions: [],
          activity: {
            user_intent: "Find romantic songs",
            selected_action: "search_by_mood",
            parameters: { mood: "Romantic" },
            goal_description: "Find romantic songs",
            target_count: 5,
            explanation: "Searching",
            requires_human_approval: false,
            action_status: "ready_for_preview",
            is_implemented: true,
            execution_status: approvedRomantic ? "completed" : "insufficient_results",
            iterations: 1,
            steps: [],
            observations: [],
            requested_count: 5,
            matched_count: approvedRomantic ? 1 : 0,
            remaining_count: approvedRomantic ? 0 : 5,
            goal_satisfied: approvedRomantic,
          },
        };
      });
      ipcMain.removeHandler("musictrail:resumeAgentRun");
      ipcMain.handle("musictrail:resumeAgentRun", async (_e, args) => {
        if (args.decision === "approve") {
          approvedRomantic = true;
        }
        return {
          thread_id: args.threadId,
          run_id: args.runId,
          execution_status: "completed",
          goal_satisfied: true,
          assistant_message: `Updated moods for '${track.title}' to Romantic.`,
        };
      });
    }, trackInfo);

    await page.getByRole("button", { name: "AI Assistant", exact: true }).click();
    await page.getByLabel("AI Command Input").fill("Mark Track_Romantic as romantic");
    await page.getByRole("button", { name: "Send" }).click();

    await expect(page.getByTestId("inline-approval-card")).toBeVisible({ timeout: 15000 });
    await page.getByTestId("inline-approval-card").getByRole("button", { name: "Approve" }).click();
    await expect(page.getByText(/Updated moods for 'Track_Romantic' to Romantic/)).toBeVisible({ timeout: 10000 });

    await page.getByLabel("AI Command Input").fill("Find romantic songs");
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.getByTestId("assistant-track-results").getByText(/Track_Romantic/)).toBeVisible({ timeout: 15000 });

    // Verify authorized download IPC bridge methods & Music Inbox UI
    const bridgeTypes = await page.evaluate(() => ({
      dl: typeof window.musictrail.downloadAuthorizedAudio,
      cancel: typeof window.musictrail.cancelAuthorizedDownload,
      status: typeof window.musictrail.getAuthorizedDownloadStatus,
    }));
    expect(bridgeTypes.dl).toBe("function");
    expect(bridgeTypes.cancel).toBe("function");
    expect(bridgeTypes.status).toBe("function");

    await page.getByRole("button", { name: "Music Inbox", exact: true }).click();
    await expect(page.getByTestId("authorized-download-panel")).toBeVisible({ timeout: 10000 });
    await page.getByLabel("Authorized audio URL").fill("https://www.youtube.com/watch?v=blocked");
    await page.getByLabel("Target filename").fill("blocked.mp3");
    await page.getByLabel("I confirm these recordings are authorized for download").check();
    await page.getByRole("button", { name: "Preview Download" }).click();
    await page.getByRole("button", { name: "Approve & Download" }).click();
    await expect(page.getByText(/Protected streaming domain/i)).toBeVisible({ timeout: 10000 });
  } finally {
    await electronApp.close();
    fs.rmSync(tmpBase, { recursive: true, force: true });
  }
});
