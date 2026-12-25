# MusicTrail AI — Manual QA Checklist (Windows 11)

This document tracks the Windows 11 manual test cases (`MT-01` through `MT-11`), including the initial findings reported before stabilization and the re-test status.

| ID | Test Case | Initial Manual Result (Pre-Stabilization) | Root Cause / Stabilization Fix | Post-Stabilization Manual Re-Test |
|----|-----------|-------------------------------------------|--------------------------------|-----------------------------------|
| **MT-01** | Application launch | **PASS** | — | Pending manual re-test |
| **MT-02** | Folder picker | **PASS** | — | Pending manual re-test |
| **MT-03** | Music scanning | **PARTIAL** | Added `.ogg`/`.opus` open-codec support, `total_files_discovered` / `audio_files_discovered` / `permission_errors`, expandable scan report, and visible scanning spinner | Pending manual re-test |
| **MT-04** | Artist filtering | **NOT TESTED** | Added dedicated **Artists** sidebar view + **My Library** artist filter | Pending manual re-test |
| **MT-05** | Music playback | **PASS** | Upgraded to custom persistent player with queue, volume, mute, repeat, shuffle | Pending manual re-test |
| **MT-06** | Audio seeking | **FAIL** | Replaced `net.fetch` in `musictrail-media://` with Node `fetch` + explicit `206`/`Content-Range`/`Accept-Ranges` forwarding and custom seek slider | Pending manual re-test (verified in Playwright Electron E2E) |
| **MT-07** | Playlist preview | **NEEDS VERIFICATION** | Replaced clipped inline panel with accessible `PlaylistPreviewModal` (`role="dialog"`) with permanently visible action buttons | Pending manual re-test |
| **MT-08** | Playlist rejection | **BLOCKED** | Action buttons were clipped by `overflow: hidden` + flex shrinking in `.sidebar-stack`; modal keeps **Reject / Cancel** permanently visible | Pending manual re-test |
| **MT-09** | Playlist approval and creation | **BLOCKED** | Unblocked via modal dialog; supports 1+ songs and optional target count | Pending manual re-test |
| **MT-10** | Duplicate playlist handling | **BLOCKED** | Modal displays conflict warning and requires **Confirm replacing existing playlist** | Pending manual re-test |
| **MT-11** | Playlist persistence | **BLOCKED** | Verified across Electron restart in Playwright E2E; **Open Folder** added via restricted IPC | Pending manual re-test |
