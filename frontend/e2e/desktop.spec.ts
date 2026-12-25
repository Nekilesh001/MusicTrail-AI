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
    await page.getByRole("button", { name: "Reject / Cancel" }).click();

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
