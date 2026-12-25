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

## Earlier Pre-Stabilization Findings (`MT-01` through `MT-11`)

- `MT-01` Launch: PASS | `MT-02` Folder picker: PASS | `MT-03` Scan: PARTIAL (fixed) | `MT-04` Artist filter: NOT TESTED (now RT-03 PASS) | `MT-05` Playback: PASS | `MT-06` Seeking: FAIL (now RT-05 PASS) | `MT-07` Preview: PASS | `MT-08` Reject: FAIL UI-blocking (moved to modal) | `MT-09` Approve: FAIL UI-blocking (moved to modal) | `MT-10` Duplicate: BLOCKED | `MT-11` Persistence: BLOCKED (now RT-13 PASS).
