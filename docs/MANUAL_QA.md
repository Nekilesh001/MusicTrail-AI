# MusicTrail AI — Manual QA Checklist (Windows 11)

## Recent Manual Regression Run (RT-01 through RT-14)

| ID | Test Case | Result | Notes |
|----|-----------|--------|-------|
| **RT-01** | Application launch | **PASS** | — |
| **RT-02** | Music scanning | **PASS** | — |
| **RT-03** | Artist filtering | **PASS** | — |
| **RT-04** | Audio playback | **PASS** | — |
| **RT-05** | Audio seeking | **PASS** | — |
| **RT-06** | Next and previous | **PASS** | — |
| **RT-07** | Multiple track selection | **PASS** | — |
| **RT-08** | Playlist rejection messages | **Pending re-test** | Clarified messages distinguishing new cancellation vs. existing replacement cancellation (preserving existing playlist) |
| **RT-09** | Duplicate playlist behaviour | **Pending re-test** | Added clear duplicate conflict dialog & physical folder conflict protection |
| **RT-10** | M3U8 playlist creation | **PASS** | Preserved as Reference Playlist mode |
| **RT-11** | Physical playlist folder mode | **Pending manual test** | Implemented `Playlists/<Name>/` copy mode with disk-space check, integrity verification, and rescan exclusion |
| **RT-12** | Open physical playlist folder | **PASS** | — |
| **RT-13** | Playlist persistence | **PASS** | Both flat `.m3u8` and physical playlist folders persist across restart |
| **RT-14** | AI settings accessibility | **PASS** | Added dynamic Groq/NVIDIA `/models` discovery & preference saving |
| **RT-15** | AI command playback (`Play the first one`) | **Pending re-test** | Fixed with `playback_command.request_id`, explicit `audio.play()` promise + `/api/agent/playback-ack`; verified in Playwright E2E (`audio.paused === false`, `currentTime` advances) |
| **RT-16** | Memory retrieval (`What was the last artist...`) | **Pending re-test** | Added `recall_memory`, chronological `search_history`, and 1-retry JSON error recovery |
| **RT-17** | Insufficient results & mood ranking | **Pending re-test** | Added shortfall counts/options + metadata-assisted mood candidate ranking |

## Earlier Pre-Stabilization Findings (`MT-01` through `MT-11`)

- `MT-01` Launch: PASS | `MT-02` Folder picker: PASS | `MT-03` Scan: PARTIAL (fixed) | `MT-04` Artist filter: NOT TESTED (now RT-03 PASS) | `MT-05` Playback: PASS | `MT-06` Seeking: FAIL (now RT-05 PASS) | `MT-07` Preview: PASS | `MT-08` Reject: FAIL UI-blocking (moved to modal) | `MT-09` Approve: FAIL UI-blocking (moved to modal) | `MT-10` Duplicate: BLOCKED | `MT-11` Persistence: BLOCKED (now RT-13 PASS).


## Milestone A Manual Verification Checklist
- [ ] Open Settings -> **Music Analysis & Personalization** -> click **Analyze Library** and verify progress updates (`completed`, `cached`, `failed`).
- [ ] Open **My Library** -> filter by Mood (`Relaxing`, `Emotional`) and Activity (`Late Night Drive`), and click the Tag icon on a track to edit its moods.
- [ ] Run `"Find five relaxing songs for a late-night drive"` in **AI Assistant** -> verify recommendation cards show mood tags, confidence, reason, **Good match**, **Not a match**, and **Edit mood**.
- [ ] Request playlist creation -> verify **Pending Approval** persists across app restart -> click **Approve** once and verify the playlist is created on disk.
- [ ] Play a track, pause, and resume -> verify `recently_played` does not duplicate the resumed session.


## Milestone B Manual Verification Checklist
- [ ] **Voice**: Download/load local Faster-Whisper model, record English/Tamil voice command, edit transcription, and send to agent.
- [ ] **Bulk**: Paste `Song Title - Artist Name` lines or attach `.csv`/`.txt`, verify per-item status (`found_local`, `awaiting_clarification`).
- [ ] **Discover**: Search MusicBrainz for an artist/song, inspect Cover Art Archive artwork, related artists, and `Local Playable` vs `Online Metadata` badges.
- [ ] **Music Inbox & Organization**: Import audio files or monitor a folder, preview organization by Mood/Artist, approve, and test **Undo**.
- [ ] **Telegram (Optional)**: Set `TELEGRAM_BOT_TOKEN` & `TELEGRAM_ALLOWED_USER_IDS` in `.env`, send `/status`, `/pending`, `/approve <run_id>`.


## Milestone B.1 Manual Verification Checklist
- [ ] Search `"Find 5 emotional English songs"` on tracks without `"English"` in their filename after classifying/overriding language to `English`.
- [ ] Verify tracks with `Unknown` language are reported separately (`Include unknown-language tracks`) rather than silently matched or dropped.
- [ ] Click **Relax constraints** or **Change search criteria** in AI Assistant and verify original criteria are preserved without sending raw button text as an isolated prompt.
- [ ] Ask `"What mood is <partial title>?"`, `"Why did you recommend this song?"`, and `"Mark this song as romantic"` (approve/reject HITL).
- [ ] Click **Retry Failed** and **Reset Auto Classifications** in Settings and verify human overrides remain intact.
