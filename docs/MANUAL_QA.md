# MusicTrail AI — Manual QA Checklist (Windows 11)

This document tracks the Windows 11 manual test cases (`MT-01` through `MT-11`), including the confirmed Windows 11 screenshot findings and the post-stabilization re-test status.

| ID | Test Case | Confirmed Manual Result (Pre-Stabilization) | Root Cause / Stabilization Fix | Post-Stabilization Manual Re-Test |
|----|-----------|---------------------------------------------|--------------------------------|-----------------------------------|
| **MT-01** | Application launch | **PASS** | — | Pending manual re-test |
| **MT-02** | Folder picker | **PASS** | — | Pending manual re-test |
| **MT-03** | Music scanning | **PARTIAL** | Added `.ogg`/`.opus` open-codec support, `total_files_discovered` / `audio_files_discovered` / `permission_errors`, expandable scan report, and visible scanning spinner | Pending manual re-test |
| **MT-04** | Artist filtering | **NOT TESTED** | Added dedicated **Artists** sidebar view + **My Library** artist filter | Pending manual re-test |
| **MT-05** | Music playback | **PASS** | Upgraded to custom persistent player with queue, volume, mute, repeat, shuffle | Pending manual re-test |
| **MT-06** | Audio seeking | **FAIL** | Replaced `net.fetch` in `musictrail-media://` with Node `fetch` + explicit `206`/`Content-Range`/`Accept-Ranges` forwarding and custom seek slider | Pending manual re-test (verified in Playwright Electron E2E) |
| **MT-07** | Playlist preview | **PASS** (confirmed in 1920x1080 Windows 11 screenshot: 5/5 tracks preview generated) | Moved preview into dedicated `PlaylistPreviewModal` (`role="dialog"`) | Pending manual re-test of modal |
| **MT-08** | Playlist rejection | **FAIL (Confirmed UI-blocking defect)** — Approve/Reject clipped below fold in inline `.panel` | Moved into `PlaylistPreviewModal` with independent track-list scrolling and permanently visible footer | Pending manual re-test |
| **MT-09** | Playlist approval and creation | **FAIL (Confirmed UI-blocking defect)** — Approve/Reject clipped below fold in inline `.panel` | Moved into `PlaylistPreviewModal` with permanently visible **Approve & Create .m3u8** button (verified for 1, 5, 10, 50, 100 tracks in E2E) | Pending manual re-test |
| **MT-10** | Duplicate playlist handling | **BLOCKED** (by MT-08/09 clipping) | Modal displays conflict warning and requires **Confirm replacing existing playlist** | Pending manual re-test |
| **MT-11** | Playlist persistence | **BLOCKED** (by MT-08/09 clipping) | Verified across Electron restart in Playwright E2E; **Open Folder** added via restricted IPC | Pending manual re-test |
| **AI-01** | AI Settings (`Test Connection`) | **FAIL (Confirmed UI-blocking defect)** — clipped at bottom of right sidebar when preview expanded | Moved AI Settings to dedicated **Settings** page in left sidebar | Pending manual re-test |
