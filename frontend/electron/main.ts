import {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  protocol,
  shell,
  IpcMainInvokeEvent,
} from "electron";
import { ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

protocol.registerSchemesAsPrivileged([
  {
    scheme: "musictrail-media",
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      stream: true,
    },
  },
]);

interface BackendState {
  port: number;
  token: string;
  process: ChildProcessWithoutNullStreams | null;
  ready: boolean;
  error: string | null;
}

const backendState: BackendState = {
  port: 0,
  token: crypto.randomBytes(32).toString("hex"),
  process: null,
  ready: false,
  error: null,
};

let mainWindow: BrowserWindow | null = null;
const DEV_SERVER_URL = "http://127.0.0.1:5173";
const authorizedRoots = new Set<string>();

function getAuthorizedRootsFile(): string {
  return path.join(app.getPath("userData"), "authorized-roots.json");
}

function loadAuthorizedRoots(): void {
  try {
    const file = getAuthorizedRootsFile();
    if (!fs.existsSync(file)) return;
    const raw = JSON.parse(fs.readFileSync(file, "utf-8")) as unknown;
    if (Array.isArray(raw)) {
      for (const item of raw) {
        if (typeof item === "string" && item.trim()) {
          authorizedRoots.add(path.resolve(item));
        }
      }
    }
  } catch {
    // Ignore corrupt authorized-roots cache
  }
}

function authorizeRoot(folderPath: string): string {
  const resolved = path.resolve(folderPath);
  authorizedRoots.add(resolved);
  try {
    fs.mkdirSync(app.getPath("userData"), { recursive: true });
    fs.writeFileSync(
      getAuthorizedRootsFile(),
      JSON.stringify(Array.from(authorizedRoots), null, 2),
      "utf-8"
    );
  } catch {
    // Non-fatal persistence error
  }
  return resolved;
}

function requireAuthorizedRoot(rootPath: unknown): string {
  if (typeof rootPath !== "string" || !rootPath.trim()) {
    throw new Error("Invalid rootPath.");
  }
  const resolved = path.resolve(rootPath);
  if (!authorizedRoots.has(resolved)) {
    throw new Error("Library root is not authorized. Please select it with the folder picker.");
  }
  return resolved;
}

function isDevMode(): boolean {
  if (process.env.MUSICTRAIL_USE_DIST === "1") {
    return false;
  }
  return !app.isPackaged;
}

function validateSender(event: IpcMainInvokeEvent): void {
  const senderUrl = event.senderFrame?.url ?? "";
  if (isDevMode()) {
    if (senderUrl.startsWith(DEV_SERVER_URL)) {
      return;
    }
  } else if (senderUrl.startsWith("file://")) {
    return;
  }
  throw new Error(`Rejected IPC call from unexpected sender: ${senderUrl}`);
}

function resolvePythonExecutable(): string {
  const repoRoot = path.resolve(__dirname, "..", "..");
  const venvPython = path.join(repoRoot, ".venv", "Scripts", "python.exe");
  if (fs.existsSync(venvPython)) {
    return venvPython;
  }
  return "python";
}

async function verifyBackendHealth(port: number, maxAttempts = 10): Promise<void> {
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/health`);
      if (response.ok) {
        const body = (await response.json()) as { status?: string };
        if (body.status === "ok") {
          return;
        }
      }
    } catch {
      // Retry until bounded limit
    }
    if (attempt < maxAttempts) {
      await new Promise((r) => setTimeout(r, 100));
    }
  }
  throw new Error("Backend failed health verification after startup.");
}

function startBackend(): Promise<void> {
  return new Promise((resolve, reject) => {
    const repoRoot = path.resolve(__dirname, "..", "..");
    const backendDir = path.join(repoRoot, "backend");
    const packagedBackendExe = app.isPackaged
      ? path.join(process.resourcesPath, "backend", "musictrail-backend.exe")
      : "";
    const usePackagedExe = Boolean(packagedBackendExe && fs.existsSync(packagedBackendExe));
    const command = usePackagedExe ? packagedBackendExe : resolvePythonExecutable();
    const args = usePackagedExe ? [] : ["-m", "app.main"];
    const spawnCwd = usePackagedExe ? path.dirname(packagedBackendExe) : backendDir;
    const dbPath = path.join(app.getPath("userData"), "musictrail.db");

    const child = spawn(command, args, {
      cwd: spawnCwd,
      env: {
        ...process.env,
        MUSICTRAIL_HOST: "127.0.0.1",
        MUSICTRAIL_PORT: "0",
        MUSICTRAIL_AUTH_TOKEN: backendState.token,
        MUSICTRAIL_DB_PATH: dbPath,
        PYTHONUNBUFFERED: "1",
      },
      stdio: ["pipe", "pipe", "pipe"],
    });

    backendState.process = child;
    let settled = false;
    let stdoutBuffer = "";

    const timeout = setTimeout(() => {
      if (!settled) {
        settled = true;
        backendState.error = "Timed out waiting for Python backend startup.";
        reject(new Error(backendState.error));
      }
    }, 15000);

    child.stdout.on("data", (chunk: Buffer) => {
      stdoutBuffer += chunk.toString("utf-8");
      const lines = stdoutBuffer.split(/\r?\n/);
      stdoutBuffer = lines.pop() ?? "";
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        try {
          const msg = JSON.parse(trimmed) as { port?: number; status?: string };
          if (msg.status === "ready" && typeof msg.port === "number" && msg.port > 0) {
            const boundPort = msg.port;
            backendState.port = boundPort;
            void verifyBackendHealth(boundPort)
              .then(() => {
                backendState.ready = true;
                backendState.error = null;
                if (!settled) {
                  settled = true;
                  clearTimeout(timeout);
                  resolve();
                }
              })
              .catch((err) => {
                backendState.ready = false;
                backendState.error = err instanceof Error ? err.message : String(err);
                if (!settled) {
                  settled = true;
                  clearTimeout(timeout);
                  reject(err);
                }
              });
          }
        } catch {
          // Ignore non-JSON log lines
        }
      }
    });

    child.stderr.on("data", (chunk: Buffer) => {
      const text = chunk.toString("utf-8").trim();
      if (text && !settled) {
        backendState.error = text;
      }
    });

    child.on("exit", (code) => {
      backendState.ready = false;
      backendState.process = null;
      if (!settled) {
        settled = true;
        clearTimeout(timeout);
        const message = `Backend exited prematurely with code ${code ?? "unknown"}`;
        backendState.error = message;
        reject(new Error(message));
      }
    });
  });
}

function stopBackend(): void {
  const proc = backendState.process;
  if (!proc) return;
  backendState.process = null;
  backendState.ready = false;
  try {
    proc.kill("SIGTERM");
  } catch {
    // Process may have already exited
  }
}

async function callBackend<T>(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  apiPath: string,
  body?: unknown
): Promise<T> {
  if (!backendState.ready || backendState.port <= 0) {
    throw new Error(backendState.error || "Backend is not ready.");
  }

  const url = `http://127.0.0.1:${backendState.port}${apiPath}`;
  const response = await fetch(url, {
    method,
    headers: {
      "Content-Type": "application/json",
      "X-Auth-Token": backendState.token,
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (!response.ok) {
    let detail = `Backend error (${response.status})`;
    try {
      const errJson = (await response.json()) as { detail?: string };
      if (errJson.detail) detail = errJson.detail;
    } catch {
      // fallback to status message
    }
    throw new Error(detail);
  }

  return (await response.json()) as T;
}

function registerIpcHandlers(): void {
  ipcMain.handle("musictrail:backendStatus", (event) => {
    validateSender(event);
    return {
      ready: backendState.ready,
      error: backendState.error,
    };
  });

  ipcMain.handle("musictrail:pickFolder", async (event) => {
    validateSender(event);
    if (!mainWindow) return null;
    const result = await dialog.showOpenDialog(mainWindow, {
      title: "Select Music Library Folder",
      properties: ["openDirectory"],
    });
    if (result.canceled || result.filePaths.length === 0) {
      return null;
    }
    return authorizeRoot(result.filePaths[0]);
  });

  ipcMain.handle("musictrail:scanLibrary", async (event, rootPath: unknown) => {
    validateSender(event);
    const authorized = requireAuthorizedRoot(rootPath);
    return callBackend("POST", "/api/library/scan", { root_path: authorized });
  });

  ipcMain.handle(
    "musictrail:getTracks",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid query arguments.");
      }
      const { rootPath, artist, search, mood, activity } = args as {
        rootPath?: unknown;
        artist?: unknown;
        search?: unknown;
        mood?: unknown;
        activity?: unknown;
      };
      const authorized = requireAuthorizedRoot(rootPath);
      const params = new URLSearchParams({ root_path: authorized });
      if (typeof artist === "string" && artist.trim()) {
        params.set("artist", artist.trim());
      }
      if (typeof search === "string" && search.trim()) {
        params.set("search", search.trim());
      }
      if (typeof mood === "string" && mood.trim()) {
        params.set("mood", mood.trim());
      }
      if (typeof activity === "string" && activity.trim()) {
        params.set("activity", activity.trim());
      }
      return callBackend("GET", `/api/library/tracks?${params.toString()}`);
    }
  );

  ipcMain.handle(
    "musictrail:previewPlaylist",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid preview arguments.");
      }
      const { rootPath, name, trackIds, targetCount, storageMode, includeM3u8, allowReplace } = args as {
        rootPath?: unknown;
        name?: unknown;
        trackIds?: unknown;
        targetCount?: unknown;
        storageMode?: unknown;
        includeM3u8?: unknown;
        allowReplace?: unknown;
      };
      const authorized = requireAuthorizedRoot(rootPath);
      if (typeof name !== "string" || !Array.isArray(trackIds)) {
        throw new Error("Invalid preview payload.");
      }
      return callBackend("POST", "/api/playlists/preview", {
        root_path: authorized,
        name,
        track_ids: trackIds.filter((id): id is string => typeof id === "string"),
        target_count: typeof targetCount === "number" ? targetCount : 5,
        storage_mode: storageMode === "physical_folder" ? "physical_folder" : "reference",
        include_m3u8: includeM3u8 !== false,
        allow_replace: allowReplace === true,
      });
    }
  );

  ipcMain.handle(
    "musictrail:rejectProposal",
    async (event, proposalId: unknown) => {
      validateSender(event);
      if (typeof proposalId !== "string" || !proposalId.trim()) {
        throw new Error("Invalid proposalId.");
      }
      return callBackend(
        "POST",
        `/api/playlists/proposals/${encodeURIComponent(proposalId.trim())}/reject`
      );
    }
  );

  ipcMain.handle(
    "musictrail:createPlaylist",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid playlist arguments.");
      }
      const { proposalId, rootPath, name, trackIds, storageMode, includeM3u8, approved, allowReplace } = args as {
        proposalId?: unknown;
        rootPath?: unknown;
        name?: unknown;
        trackIds?: unknown;
        storageMode?: unknown;
        includeM3u8?: unknown;
        approved?: unknown;
        allowReplace?: unknown;
      };
      const authorized = requireAuthorizedRoot(rootPath);
      if (
        typeof proposalId !== "string" ||
        !proposalId.trim() ||
        typeof name !== "string" ||
        !Array.isArray(trackIds) ||
        approved !== true
      ) {
        throw new Error("Explicit human approval and proposal ID are required.");
      }
      return callBackend("POST", "/api/playlists", {
        proposal_id: proposalId.trim(),
        root_path: authorized,
        name,
        track_ids: trackIds.filter((id): id is string => typeof id === "string"),
        storage_mode: storageMode === "physical_folder" ? "physical_folder" : "reference",
        include_m3u8: includeM3u8 !== false,
        approved: true,
        allow_replace: allowReplace === true,
      });
    }
  );

  ipcMain.handle("musictrail:getPlaylists", async (event, rootPath: unknown) => {
    validateSender(event);
    const authorized = requireAuthorizedRoot(rootPath);
    const params = new URLSearchParams({ root_path: authorized });
    return callBackend("GET", `/api/playlists?${params.toString()}`);
  });

  ipcMain.handle(
    "musictrail:getPlaylistEntries",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid playlist query.");
      }
      const { rootPath, name } = args as { rootPath?: unknown; name?: unknown };
      const authorized = requireAuthorizedRoot(rootPath);
      if (typeof name !== "string" || !name.trim()) {
        throw new Error("Invalid playlist name.");
      }
      const params = new URLSearchParams({ root_path: authorized });
      const encodedName = encodeURIComponent(name.trim());
      return callBackend("GET", `/api/playlists/${encodedName}?${params.toString()}`);
    }
  );

  ipcMain.handle(
    "musictrail:getLlmStatus",
    async (event, args: unknown) => {
      validateSender(event);
      const params = new URLSearchParams();
      if (args && typeof args === "object") {
        const { provider, model } = args as { provider?: unknown; model?: unknown };
        if (typeof provider === "string" && provider.trim()) {
          params.set("provider", provider.trim());
        }
        if (typeof model === "string" && model.trim()) {
          params.set("model", model.trim());
        }
      }
      const query = params.toString();
      return callBackend("GET", `/api/llm/status${query ? `?${query}` : ""}`);
    }
  );

  ipcMain.handle(
    "musictrail:getLlmModels",
    async (event, provider: unknown) => {
      validateSender(event);
      const params = new URLSearchParams();
      if (typeof provider === "string" && provider.trim()) {
        params.set("provider", provider.trim());
      }
      const query = params.toString();
      return callBackend("GET", `/api/llm/models${query ? `?${query}` : ""}`);
    }
  );

  ipcMain.handle(
    "musictrail:saveLlmPreferences",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid preferences payload.");
      }
      const { provider, model } = args as { provider?: unknown; model?: unknown };
      if (provider !== "groq" && provider !== "nvidia") {
        throw new Error("Invalid provider.");
      }
      return callBackend("POST", "/api/llm/preferences", {
        provider,
        model: typeof model === "string" ? model.trim() : "",
      });
    }
  );

  ipcMain.handle(
    "musictrail:testLlmConnection",
    async (event, args: unknown) => {
      validateSender(event);
      const body: { provider?: string; model?: string } = {};
      if (args && typeof args === "object") {
        const { provider, model } = args as { provider?: unknown; model?: unknown };
        if (typeof provider === "string" && provider.trim()) {
          body.provider = provider.trim();
        }
        if (typeof model === "string" && model.trim()) {
          body.model = model.trim();
        }
      }
      return callBackend("POST", "/api/llm/test-connection", body);
    }
  );

  ipcMain.handle(
    "musictrail:submitLlmCommand",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid command payload.");
      }
      const { command, rootPath, provider, model } = args as {
        command?: unknown;
        rootPath?: unknown;
        provider?: unknown;
        model?: unknown;
      };
      if (typeof command !== "string" || !command.trim()) {
        throw new Error("Command cannot be empty.");
      }
      let authorizedRoot: string | undefined;
      if (typeof rootPath === "string" && rootPath.trim()) {
        authorizedRoot = requireAuthorizedRoot(rootPath);
      }
      return callBackend("POST", "/api/llm/command", {
        command: command.trim(),
        root_path: authorizedRoot,
        provider: typeof provider === "string" && provider.trim() ? provider.trim() : undefined,
        model: typeof model === "string" && model.trim() ? model.trim() : undefined,
      });
    }
  );

  ipcMain.handle(
    "musictrail:runAgentCommand",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid agent command payload.");
      }
      const { command, rootPath, provider, model, threadId, inputType } = args as {
        command?: unknown;
        rootPath?: unknown;
        provider?: unknown;
        model?: unknown;
        threadId?: unknown;
        inputType?: unknown;
      };
      if (typeof command !== "string" || !command.trim()) {
        throw new Error("Command cannot be empty.");
      }
      let authorizedRoot: string | undefined;
      if (typeof rootPath === "string" && rootPath.trim()) {
        authorizedRoot = requireAuthorizedRoot(rootPath);
      }
      return callBackend("POST", "/api/agent/run", {
        command: command.trim(),
        root_path: authorizedRoot,
        provider: typeof provider === "string" && provider.trim() ? provider.trim() : undefined,
        model: typeof model === "string" && model.trim() ? model.trim() : undefined,
        thread_id: typeof threadId === "string" && threadId.trim() ? threadId.trim() : "default",
        input_type: typeof inputType === "string" && inputType.trim() ? inputType.trim() : "text",
      });
    }
  );

  ipcMain.handle(
    "musictrail:acknowledgePlayback",
    async (event, args: unknown) => {
      validateSender(event);
      if (!args || typeof args !== "object") {
        throw new Error("Invalid playback ack payload.");
      }
      const { threadId, requestId, status, track, error, playbackSessionId, isResume } = args as {
        threadId?: unknown;
        requestId?: unknown;
        status?: unknown;
        track?: unknown;
        error?: unknown;
        playbackSessionId?: unknown;
        isResume?: unknown;
      };
      if (typeof requestId !== "string" || !requestId.trim()) {
        throw new Error("Invalid playback requestId.");
      }
      if (status !== "playing" && status !== "paused" && status !== "failed") {
        throw new Error("Invalid playback status.");
      }
      return callBackend("POST", "/api/agent/playback-ack", {
        thread_id: typeof threadId === "string" && threadId.trim() ? threadId.trim() : "default",
        request_id: requestId.trim(),
        status,
        track: track && typeof track === "object" ? track : undefined,
        error: typeof error === "string" ? error : undefined,
        playback_session_id: typeof playbackSessionId === "string" ? playbackSessionId : undefined,
        is_resume: isResume === true,
      });
    }
  );

  ipcMain.handle("musictrail:startAnalysis", async (event, args: unknown) => {
    validateSender(event);
    const { rootPath, mode, trackId, cloudEnrichment } = (args || {}) as {
      rootPath?: unknown;
      mode?: unknown;
      trackId?: unknown;
      cloudEnrichment?: unknown;
    };
    const authorized = requireAuthorizedRoot(rootPath);
    const validModes = new Set(["all", "new", "track", "retry_failed", "enrich_missing", "force_all"]);
    return callBackend("POST", "/api/analysis/start", {
      root_path: authorized,
      mode: typeof mode === "string" && validModes.has(mode) ? mode : "all",
      track_id: typeof trackId === "string" ? trackId : undefined,
      cloud_enrichment: cloudEnrichment === true,
    });
  });

  ipcMain.handle("musictrail:pauseAnalysis", async (event) => {
    validateSender(event);
    return callBackend("POST", "/api/analysis/pause", {});
  });

  ipcMain.handle("musictrail:resumeAnalysis", async (event) => {
    validateSender(event);
    return callBackend("POST", "/api/analysis/resume", {});
  });

  ipcMain.handle("musictrail:cancelAnalysis", async (event) => {
    validateSender(event);
    return callBackend("POST", "/api/analysis/cancel", {});
  });

  ipcMain.handle("musictrail:getAnalysisStatus", async (event) => {
    validateSender(event);
    return callBackend("GET", "/api/analysis/status");
  });

  ipcMain.handle("musictrail:getAnalysisStats", async (event, rootPath: unknown) => {
    validateSender(event);
    const authorized = requireAuthorizedRoot(rootPath);
    return callBackend("GET", `/api/analysis/stats?root_path=${encodeURIComponent(authorized)}`);
  });

  ipcMain.handle("musictrail:updateTrackMoods", async (event, args: unknown) => {
    validateSender(event);
    const { trackId, moods, excludedMoods } = (args || {}) as {
      trackId?: unknown;
      moods?: unknown;
      excludedMoods?: unknown;
    };
    if (typeof trackId !== "string" || !trackId.trim()) {
      throw new Error("Invalid trackId.");
    }
    return callBackend("PUT", `/api/tracks/${encodeURIComponent(trackId.trim())}/moods`, {
      moods: Array.isArray(moods) ? moods.filter((m): m is string => typeof m === "string") : [],
      excluded_moods: Array.isArray(excludedMoods)
        ? excludedMoods.filter((m): m is string => typeof m === "string")
        : [],
    });
  });

  ipcMain.handle("musictrail:submitTrackFeedback", async (event, args: unknown) => {
    validateSender(event);
    const { trackId, feedbackType, contextMood, contextActivity, reason } = (args || {}) as {
      trackId?: unknown;
      feedbackType?: unknown;
      contextMood?: unknown;
      contextActivity?: unknown;
      reason?: unknown;
    };
    if (typeof trackId !== "string" || !trackId.trim() || typeof feedbackType !== "string") {
      throw new Error("Invalid track feedback payload.");
    }
    return callBackend("POST", "/api/tracks/feedback", {
      track_id: trackId.trim(),
      feedback_type: feedbackType,
      context_mood: typeof contextMood === "string" ? contextMood : undefined,
      context_activity: typeof contextActivity === "string" ? contextActivity : undefined,
      reason: typeof reason === "string" ? reason : undefined,
    });
  });

  ipcMain.handle("musictrail:getLearnedPreferences", async (event) => {
    validateSender(event);
    return callBackend("GET", "/api/preferences/learned");
  });

  ipcMain.handle("musictrail:addLearnedPreference", async (event, args: unknown) => {
    validateSender(event);
    const { prefType, value } = (args || {}) as { prefType?: unknown; value?: unknown };
    if (typeof prefType !== "string" || typeof value !== "string" || !value.trim()) {
      throw new Error("Invalid learned preference.");
    }
    return callBackend("POST", "/api/preferences/learned", { pref_type: prefType, value: value.trim() });
  });

  ipcMain.handle("musictrail:resetLearnedPreferences", async (event) => {
    validateSender(event);
    return callBackend("DELETE", "/api/preferences/learned");
  });

  ipcMain.handle("musictrail:listConversations", async (event) => {
    validateSender(event);
    return callBackend("GET", "/api/conversations");
  });

  ipcMain.handle("musictrail:createConversation", async (event, title?: unknown) => {
    validateSender(event);
    return callBackend("POST", "/api/conversations", {
      title: typeof title === "string" && title.trim() ? title.trim() : "New Conversation",
    });
  });

  ipcMain.handle("musictrail:activateConversation", async (event, threadId: unknown) => {
    validateSender(event);
    if (typeof threadId !== "string" || !threadId.trim()) throw new Error("Invalid threadId.");
    return callBackend("POST", `/api/conversations/${encodeURIComponent(threadId.trim())}/activate`, {});
  });

  ipcMain.handle("musictrail:renameConversation", async (event, args: unknown) => {
    validateSender(event);
    const { threadId, title } = (args || {}) as { threadId?: unknown; title?: unknown };
    if (typeof threadId !== "string" || typeof title !== "string" || !title.trim()) {
      throw new Error("Invalid rename arguments.");
    }
    return callBackend("PATCH", `/api/conversations/${encodeURIComponent(threadId.trim())}`, {
      title: title.trim(),
    });
  });

  ipcMain.handle("musictrail:deleteConversation", async (event, threadId: unknown) => {
    validateSender(event);
    if (typeof threadId !== "string" || !threadId.trim()) throw new Error("Invalid threadId.");
    return callBackend("DELETE", `/api/conversations/${encodeURIComponent(threadId.trim())}`);
  });

  ipcMain.handle("musictrail:getConversationState", async (event, threadId: unknown) => {
    validateSender(event);
    if (typeof threadId !== "string" || !threadId.trim()) throw new Error("Invalid threadId.");
    return callBackend("GET", `/api/conversations/${encodeURIComponent(threadId.trim())}/state`);
  });

  ipcMain.handle("musictrail:getPendingApprovals", async (event) => {
    validateSender(event);
    return callBackend("GET", "/api/agent/pending-approvals");
  });

  ipcMain.handle("musictrail:resumeAgentRun", async (event, args: unknown) => {
    validateSender(event);
    const { threadId, runId, decision, allowReplace, rejectedTrackIds, modifiedMoods, modifiedLanguage } = (args || {}) as {
      threadId?: unknown;
      runId?: unknown;
      decision?: unknown;
      allowReplace?: unknown;
      rejectedTrackIds?: unknown;
      modifiedMoods?: unknown;
      modifiedLanguage?: unknown;
    };
    if (typeof threadId !== "string" || typeof runId !== "string" || typeof decision !== "string") {
      throw new Error("Invalid agent resume payload.");
    }
    return callBackend("POST", "/api/agent/resume", {
      thread_id: threadId,
      run_id: runId,
      decision,
      allow_replace: allowReplace === true,
      rejected_track_ids: Array.isArray(rejectedTrackIds)
        ? rejectedTrackIds.filter((id): id is string => typeof id === "string")
        : [],
      modified_moods: Array.isArray(modifiedMoods)
        ? modifiedMoods.filter((m): m is string => typeof m === "string")
        : [],
      modified_language: typeof modifiedLanguage === "string" ? modifiedLanguage : undefined,
    });
  });

  ipcMain.handle("musictrail:getRecentlyPlayed", async (event, args?: unknown) => {
    validateSender(event);
    const { threadId, distinct } = (args || {}) as { threadId?: unknown; distinct?: unknown };
    const params = new URLSearchParams({
      thread_id: typeof threadId === "string" && threadId.trim() ? threadId.trim() : "default",
      distinct: distinct === false ? "false" : "true",
    });
    return callBackend("GET", `/api/agent/recently-played?${params.toString()}`);
  });

  ipcMain.handle("musictrail:pickAudioFiles", async (event) => {
    validateSender(event);
    const res = await dialog.showOpenDialog({
      properties: ["openFile", "multiSelections"],
      filters: [{ name: "Audio Files", extensions: ["mp3", "flac", "wav", "ogg", "opus"] }],
    });
    return res.canceled ? [] : res.filePaths;
  });

  ipcMain.handle("musictrail:createBulkBatch", async (event, args: unknown) => {
    validateSender(event);
    const { threadId, rawText, inputType, rootPath } = (args || {}) as {
      threadId?: unknown;
      rawText?: unknown;
      inputType?: unknown;
      rootPath?: unknown;
    };
    const authorizedRoot = typeof rootPath === "string" && rootPath.trim() ? requireAuthorizedRoot(rootPath) : undefined;
    return callBackend("POST", "/api/bulk/batches", {
      thread_id: typeof threadId === "string" && threadId.trim() ? threadId.trim() : "default",
      raw_text: typeof rawText === "string" ? rawText : "",
      input_type: inputType === "txt_import" || inputType === "csv_import" ? inputType : "bulk_text",
      root_path: authorizedRoot,
    });
  });

  ipcMain.handle("musictrail:listBulkBatches", async (event, threadId?: unknown) => {
    validateSender(event);
    const qs = typeof threadId === "string" && threadId.trim() ? `?thread_id=${encodeURIComponent(threadId.trim())}` : "";
    return callBackend("GET", `/api/bulk/batches${qs}`);
  });

  ipcMain.handle("musictrail:processBulkBatch", async (event, args: unknown) => {
    validateSender(event);
    const { batchId, rootPath } = (args || {}) as { batchId?: unknown; rootPath?: unknown };
    const authorized = requireAuthorizedRoot(rootPath);
    if (typeof batchId !== "string" || !batchId.trim()) throw new Error("Invalid batchId.");
    return callBackend("POST", `/api/bulk/batches/${encodeURIComponent(batchId.trim())}/process?root_path=${encodeURIComponent(authorized)}`, {});
  });

  ipcMain.handle("musictrail:updateBulkItem", async (event, args: unknown) => {
    validateSender(event);
    const { itemId, title, artist, status } = (args || {}) as {
      itemId?: unknown;
      title?: unknown;
      artist?: unknown;
      status?: unknown;
    };
    if (typeof itemId !== "string" || !itemId.trim()) throw new Error("Invalid itemId.");
    return callBackend("PATCH", `/api/bulk/items/${encodeURIComponent(itemId.trim())}`, {
      title: typeof title === "string" ? title : undefined,
      artist: typeof artist === "string" ? artist : undefined,
      status: typeof status === "string" ? status : undefined,
    });
  });

  ipcMain.handle("musictrail:deleteBulkItem", async (event, itemId: unknown) => {
    validateSender(event);
    if (typeof itemId !== "string" || !itemId.trim()) throw new Error("Invalid itemId.");
    return callBackend("DELETE", `/api/bulk/items/${encodeURIComponent(itemId.trim())}`);
  });

  ipcMain.handle("musictrail:getVoiceStatus", async (event) => {
    validateSender(event);
    return callBackend("GET", "/api/voice/status");
  });

  ipcMain.handle("musictrail:downloadVoiceModel", async (event, modelSize?: unknown) => {
    validateSender(event);
    return callBackend("POST", "/api/voice/download-model", {
      model_size: typeof modelSize === "string" ? modelSize : "small",
    });
  });

  ipcMain.handle("musictrail:transcribeVoice", async (event, args: unknown) => {
    validateSender(event);
    const { audioBase64, language } = (args || {}) as { audioBase64?: unknown; language?: unknown };
    if (typeof audioBase64 !== "string" || !audioBase64) throw new Error("Invalid audio payload.");
    return callBackend("POST", "/api/voice/transcribe", {
      audio_base64: audioBase64,
      language: typeof language === "string" ? language : undefined,
    });
  });

  ipcMain.handle("musictrail:discoverSearch", async (event, args: unknown) => {
    validateSender(event);
    const { title, artist, album, rootPath, limit } = (args || {}) as {
      title?: unknown;
      artist?: unknown;
      album?: unknown;
      rootPath?: unknown;
      limit?: unknown;
    };
    const params = new URLSearchParams();
    if (typeof title === "string" && title.trim()) params.set("title", title.trim());
    if (typeof artist === "string" && artist.trim()) params.set("artist", artist.trim());
    if (typeof album === "string" && album.trim()) params.set("album", album.trim());
    if (typeof rootPath === "string" && rootPath.trim()) params.set("root_path", requireAuthorizedRoot(rootPath));
    if (typeof limit === "number") params.set("limit", String(limit));
    return callBackend("GET", `/api/discover/search?${params.toString()}`);
  });

  ipcMain.handle("musictrail:discoverArtist", async (event, args: unknown) => {
    validateSender(event);
    const { name, mbid } = (args || {}) as { name?: unknown; mbid?: unknown };
    const params = new URLSearchParams();
    if (typeof name === "string" && name.trim()) params.set("name", name.trim());
    if (typeof mbid === "string" && mbid.trim()) params.set("mbid", mbid.trim());
    return callBackend("GET", `/api/discover/artist?${params.toString()}`);
  });

  ipcMain.handle("musictrail:listInbox", async (event, statusFilter?: unknown) => {
    validateSender(event);
    const qs = typeof statusFilter === "string" && statusFilter.trim() ? `?status=${encodeURIComponent(statusFilter.trim())}` : "";
    return callBackend("GET", `/api/inbox${qs}`);
  });

  ipcMain.handle("musictrail:importInboxFiles", async (event, args: unknown) => {
    validateSender(event);
    const { filePaths, rootPath } = (args || {}) as { filePaths?: unknown; rootPath?: unknown };
    if (!Array.isArray(filePaths) || filePaths.length === 0) throw new Error("No files provided.");
    const authorizedRoot = typeof rootPath === "string" && rootPath.trim() ? requireAuthorizedRoot(rootPath) : undefined;
    return callBackend("POST", "/api/inbox/import", {
      file_paths: filePaths.filter((p): p is string => typeof p === "string"),
      root_path: authorizedRoot,
    });
  });

  ipcMain.handle("musictrail:startInboxWatch", async (event, folderPath: unknown) => {
    validateSender(event);
    const authorized = requireAuthorizedRoot(folderPath);
    return callBackend("POST", "/api/inbox/watch/start", { folder_path: authorized });
  });

  ipcMain.handle("musictrail:stopInboxWatch", async (event) => {
    validateSender(event);
    return callBackend("POST", "/api/inbox/watch/stop", {});
  });

  ipcMain.handle("musictrail:registerExternalLink", async (event, args: unknown) => {
    validateSender(event);
    const { url, title } = (args || {}) as { url?: unknown; title?: unknown };
    if (typeof url !== "string" || !url.trim()) throw new Error("Invalid URL.");
    return callBackend("POST", "/api/inbox/external-link", {
      url: url.trim(),
      title: typeof title === "string" ? title : undefined,
    });
  });

  ipcMain.handle("musictrail:downloadAuthorizedAudio", async (event, args: unknown) => {
    validateSender(event);
    const { url, filename, rootPath, downloadId, sourceName, authorizationNote } = (args || {}) as {
      url?: unknown;
      filename?: unknown;
      rootPath?: unknown;
      downloadId?: unknown;
      sourceName?: unknown;
      authorizationNote?: unknown;
    };
    if (typeof url !== "string" || !url.trim()) throw new Error("Invalid download URL.");
    if (typeof filename !== "string" || !filename.trim()) throw new Error("Invalid filename.");
    const authorizedRoot =
      typeof rootPath === "string" && rootPath.trim() ? requireAuthorizedRoot(rootPath) : undefined;
    return callBackend("POST", "/api/inbox/download", {
      url: url.trim(),
      filename: filename.trim(),
      root_path: authorizedRoot,
      download_id: typeof downloadId === "string" ? downloadId : undefined,
      source_name: typeof sourceName === "string" ? sourceName : undefined,
      authorization_note: typeof authorizationNote === "string" ? authorizationNote : undefined,
    });
  });

  ipcMain.handle("musictrail:cancelAuthorizedDownload", async (event, downloadId: unknown) => {
    validateSender(event);
    if (typeof downloadId !== "string" || !downloadId.trim()) throw new Error("Invalid downloadId.");
    return callBackend("POST", "/api/inbox/download/cancel", { download_id: downloadId.trim() });
  });

  ipcMain.handle("musictrail:getAuthorizedDownloadStatus", async (event, downloadId: unknown) => {
    validateSender(event);
    if (typeof downloadId !== "string" || !downloadId.trim()) throw new Error("Invalid downloadId.");
    return callBackend("GET", `/api/inbox/download/status/${encodeURIComponent(downloadId.trim())}`);
  });

  ipcMain.handle("musictrail:previewOrganization", async (event, args: unknown) => {
    validateSender(event);
    const { inboxId, rootPath, strategy, storageMode, customPlaylist } = (args || {}) as {
      inboxId?: unknown;
      rootPath?: unknown;
      strategy?: unknown;
      storageMode?: unknown;
      customPlaylist?: unknown;
    };
    const authorized = requireAuthorizedRoot(rootPath);
    if (typeof inboxId !== "string" || !inboxId.trim()) throw new Error("Invalid inboxId.");
    return callBackend("POST", "/api/organize/preview", {
      inbox_id: inboxId.trim(),
      root_path: authorized,
      strategy: typeof strategy === "string" ? strategy : "artist",
      storage_mode: storageMode === "physical_folder" ? "physical_folder" : "reference",
      custom_playlist: typeof customPlaylist === "string" ? customPlaylist : undefined,
    });
  });

  ipcMain.handle("musictrail:applyOrganization", async (event, args: unknown) => {
    validateSender(event);
    const { opId, approved } = (args || {}) as { opId?: unknown; approved?: unknown };
    if (typeof opId !== "string" || !opId.trim() || typeof approved !== "boolean") {
      throw new Error("Invalid organization approval.");
    }
    return callBackend("POST", "/api/organize/apply", { op_id: opId.trim(), approved });
  });

  ipcMain.handle("musictrail:undoOrganization", async (event, opId: unknown) => {
    validateSender(event);
    if (typeof opId !== "string" || !opId.trim()) throw new Error("Invalid opId.");
    return callBackend("POST", "/api/organize/undo", { op_id: opId.trim() });
  });

  ipcMain.handle("musictrail:getOrganizationHistory", async (event) => {
    validateSender(event);
    return callBackend("GET", "/api/organize/history");
  });

  ipcMain.handle("musictrail:getTelegramStatus", async (event) => {
    validateSender(event);
    return callBackend("GET", "/api/telegram/status");
  });

  ipcMain.handle("musictrail:startTelegramPolling", async (event, rootPath?: unknown) => {
    validateSender(event);
    const qs = typeof rootPath === "string" && rootPath.trim()
      ? `?root_path=${encodeURIComponent(requireAuthorizedRoot(rootPath))}`
      : "";
    return callBackend("POST", `/api/telegram/poll/start${qs}`, {});
  });

  ipcMain.handle("musictrail:stopTelegramPolling", async (event) => {
    validateSender(event);
    return callBackend("POST", "/api/telegram/poll/stop", {});
  });

  ipcMain.handle("musictrail:continueAgentRun", async (event, args: unknown) => {
    validateSender(event);
    const { threadId, runId, action, updatedCriteria } = (args || {}) as {
      threadId?: unknown;
      runId?: unknown;
      action?: unknown;
      updatedCriteria?: unknown;
    };
    if (typeof threadId !== "string" || typeof runId !== "string" || typeof action !== "string") {
      throw new Error("Invalid continuation payload.");
    }
    return callBackend("POST", "/api/agent/continue", {
      thread_id: threadId,
      run_id: runId,
      action,
      updated_criteria: updatedCriteria && typeof updatedCriteria === "object" ? updatedCriteria : undefined,
    });
  });

  ipcMain.handle("musictrail:updateTrackLanguage", async (event, args: unknown) => {
    validateSender(event);
    const { trackId, language } = (args || {}) as { trackId?: unknown; language?: unknown };
    if (typeof trackId !== "string" || typeof language !== "string" || !language.trim()) {
      throw new Error("Invalid language update payload.");
    }
    return callBackend("PUT", `/api/tracks/${encodeURIComponent(trackId.trim())}/language`, {
      language: language.trim(),
    });
  });

  ipcMain.handle("musictrail:getTrackIntelligence", async (event, trackId: unknown) => {
    validateSender(event);
    if (typeof trackId !== "string" || !trackId.trim()) throw new Error("Invalid trackId.");
    return callBackend("GET", `/api/tracks/${encodeURIComponent(trackId.trim())}/intelligence`);
  });

  ipcMain.handle("musictrail:confirmTrackClassification", async (event, trackId: unknown) => {
    validateSender(event);
    if (typeof trackId !== "string" || !trackId.trim()) throw new Error("Invalid trackId.");
    return callBackend("POST", `/api/tracks/${encodeURIComponent(trackId.trim())}/confirm`, {});
  });

  ipcMain.handle("musictrail:undoTrackCorrection", async (event, trackId: unknown) => {
    validateSender(event);
    if (typeof trackId !== "string" || !trackId.trim()) throw new Error("Invalid trackId.");
    return callBackend("POST", `/api/tracks/${encodeURIComponent(trackId.trim())}/undo-correction`, {});
  });

  ipcMain.handle("musictrail:resetAutoClassifications", async (event, trackId?: unknown) => {
    validateSender(event);
    const qs = typeof trackId === "string" && trackId.trim() ? `?track_id=${encodeURIComponent(trackId.trim())}` : "";
    return callBackend("POST", `/api/intelligence/reset-auto${qs}`, {});
  });

  ipcMain.handle(
    "musictrail:openPlaylistsFolder",
    async (event, rootPath: unknown) => {
      validateSender(event);
      const authorized = requireAuthorizedRoot(rootPath);
      const playlistsDir = path.join(authorized, "Playlists");
      if (!fs.existsSync(playlistsDir)) {
        throw new Error("Playlists folder does not exist yet.");
      }
      const resolvedAuth = fs.realpathSync(authorized);
      const resolvedPlaylists = fs.realpathSync(playlistsDir);
      if (
        resolvedPlaylists !== resolvedAuth &&
        !resolvedPlaylists.startsWith(resolvedAuth + path.sep)
      ) {
        throw new Error("Playlists folder escapes authorized library root.");
      }
      const openErr = await shell.openPath(resolvedPlaylists);
      if (openErr) {
        throw new Error(openErr);
      }
      return true;
    }
  );
}

function registerMediaProtocol(): void {
  protocol.handle("musictrail-media", async (request) => {
    if (!backendState.ready || backendState.port <= 0) {
      return new Response("Backend not ready", { status: 503 });
    }
    const url = new URL(request.url);
    if (url.hostname !== "track") {
      return new Response("Forbidden", { status: 403 });
    }
    const trackId = url.pathname.replace(/^\/+/, "");
    if (!/^[a-f0-9]{16,64}$/i.test(trackId)) {
      return new Response("Invalid track ID", { status: 400 });
    }

    const reqHeaders: Record<string, string> = {
      "X-Auth-Token": backendState.token,
    };
    const range = request.headers.get("range") || request.headers.get("Range");
    if (range) {
      reqHeaders["Range"] = range;
    }

    const upstream = await fetch(
      `http://127.0.0.1:${backendState.port}/api/tracks/${trackId}/stream`,
      {
        method: request.method || "GET",
        headers: reqHeaders,
      }
    );

    const outHeaders = new Headers();
    for (const key of [
      "content-type",
      "content-length",
      "content-range",
      "accept-ranges",
    ]) {
      const val = upstream.headers.get(key);
      if (val) {
        outHeaders.set(key, val);
      }
    }
    if (!outHeaders.has("accept-ranges")) {
      outHeaders.set("accept-ranges", "bytes");
    }

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: outHeaders,
    });
  });
}

function createWindow(): void {
  const preloadPath = path.join(__dirname, "preload.js");
  if (!fs.existsSync(preloadPath)) {
    console.error(`Preload script missing at: ${preloadPath}`);
  }

  mainWindow = new BrowserWindow({
    width: 1220,
    height: 820,
    minWidth: 960,
    minHeight: 640,
    backgroundColor: "#0f1117",
    title: "MusicTrail AI",
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  mainWindow.webContents.on("will-navigate", (event, targetUrl) => {
    if (isDevMode() && targetUrl.startsWith(DEV_SERVER_URL)) {
      return;
    }
    if (!isDevMode() && targetUrl.startsWith("file://")) {
      return;
    }
    event.preventDefault();
  });

  if (isDevMode()) {
    void mainWindow.loadURL(DEV_SERVER_URL);
  } else {
    void mainWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  }

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

if (process.env.MUSICTRAIL_USER_DATA_DIR) {
  app.setPath("userData", process.env.MUSICTRAIL_USER_DATA_DIR);
}

app.whenReady().then(async () => {
  loadAuthorizedRoots();
  registerMediaProtocol();
  registerIpcHandlers();
  try {
    await startBackend();
  } catch (err) {
    console.error("Failed to start Python backend:", err);
  }
  createWindow();
});

app.on("before-quit", () => {
  stopBackend();
});

app.on("window-all-closed", () => {
  stopBackend();
  if (process.platform !== "darwin") {
    app.quit();
  }
});
