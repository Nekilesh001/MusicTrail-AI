# MusicTrail AI — Music Intelligence Engine

## 1. Local Audio Feature Extraction (`backend/app/music_intelligence/audio_features.py`)

MusicTrail AI extracts local acoustic descriptors using **Librosa**, **SoundFile**, **NumPy**, and **SciPy** without sending raw audio or filesystem paths to any cloud service:

- **Representative Section Sampling**: For tracks longer than 45 seconds, up to three representative 15-second segments (15%, 45%, and 75% offsets) are loaded at 22,050 Hz mono to bound CPU and memory usage.
- **Extracted Descriptors**:
  - Estimated BPM (`librosa.beat.beat_track`)
  - RMS energy & dynamic range (95th minus 10th percentile RMS)
  - Spectral centroid & spectral rolloff
  - Onset strength & rhythmic activity (standard deviation of onset envelope)
  - 12-bin chroma summary & 13-bin MFCC summary
  - Heuristic valence and arousal estimates (`0.0` to `1.0`)
- **Important Honesty Note**: Heuristic valence and arousal estimates are lightweight mathematical approximations from tempo, brightness, and energy — they are **not** validated ML emotion predictions. Audio features alone do not establish human emotion.

## 2. Caching & Background Worker (`backend/app/music_intelligence/analysis_service.py`)

- Analysis runs in a background daemon thread with `start`, `pause`, `resume`, `cancel`, and `get_status`.
- Results are cached in `track_audio_features` keyed by `(track_id, file_size, mtime_ns, analysis_version)`. Unchanged files are skipped on subsequent runs; modified files are re-analyzed automatically.
- Corrupted or unreadable audio files are recorded with `analysis_status = "failed"` and a sanitized error message without crashing the application.

## 3. Hybrid Mood & Activity Classification (`backend/app/music_intelligence/mood_classifier.py`)

- Combines:
  1. Embedded metadata tags (`genre`, `mood`, `grouping`, `comment`, `album`) via Mutagen.
  2. Normalized local audio feature heuristics (`audio_heuristic`).
  3. Optional **opt-in** bounded batch LLM enrichment (`llm_enrichment`, max 10 sanitized metadata/numeric summaries per call — never raw audio, paths, or API keys).
  4. Explicit human mood labels and exclusions (`human`), which always take highest precedence and survive library rescans and re-analysis.
- Supports 15 mood categories (`Happy`, `Sad`, `Emotional`, `Romantic`, `Relaxing`, `Energetic`, `Melancholic`, `Dreamy`, `Dark`, `Peaceful`, `Nostalgic`, `Intense`, `Motivational`, `Party`, `Unknown`) and 9 contextual activity tags (`Late Night Drive`, `Workout`, `Study`, `Travel`, `Sleep`, `Relaxation`, `Party`, `Morning`, `Focus`).

## 4. Constraint-Aware Recommendation & Feedback (`backend/app/music_intelligence/recommendation.py`)

- **Hard Constraints** (never silently discarded): `artist`, `excluded_artists`, `language`, `rejected_track_ids`, human-excluded moods, and context-specific `not_a_match` feedback.
- **Soft Preferences**: Mood confidence (human labels receive a +0.25 precedence bonus), activity match, preferred genres, preferred artists, and `good_match`/`like` feedback.
- Confident matches (`score >= 0.25`) are separated from `low_confidence_suggestions`.
- Users can record `good_match`, `not_a_match`, edit track moods, or reset all learned preferences in Settings.


## Milestone B.1 Updates
- **Persistent Language Classification (`track_languages`, `CLASSIFICATION_VERSION = 2`)**: Priority `human` > `metadata` (embedded tag or non-Latin script) > `llm_enrichment` > `folder_hint` > `Unknown`. Never assumes ASCII characters mean English.
- **Synonym Normalization & Zero-Evidence Separation**: `MOOD_SYNONYMS` (`love` → `Romantic`, `heartbreak` → `Sad`, `chill` → `Relaxing`) and `ACTIVITY_SYNONYMS` (`night drive` → `Late Night Drive`), weighted `RELATED_MOODS`, and removal of the artificial 5% minimum score floor (`insufficient_evidence` separated from `strong_matches` and `related_suggestions`).
