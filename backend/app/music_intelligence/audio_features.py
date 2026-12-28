"""Local audio feature extraction using Librosa, SoundFile, NumPy, and SciPy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import librosa
import numpy as np
import soundfile as sf

from app.music_intelligence.schemas import ANALYSIS_VERSION, AudioFeaturesResult

SAMPLE_RATE = 22050
MAX_SECTION_SECONDS = 15.0


def _load_representative_audio(file_path: Path) -> tuple[np.ndarray, int]:
    """Load up to three representative 15s segments to bound CPU and memory."""
    try:
        info = sf.info(str(file_path))
        total_dur = float(info.duration) if info.frames and info.samplerate else 0.0
    except Exception:
        total_dur = 0.0

    if total_dur <= 0.0 or total_dur <= 45.0:
        y, sr = librosa.load(str(file_path), sr=SAMPLE_RATE, mono=True, duration=45.0)
        return y, int(sr)

    offsets = [
        max(0.0, total_dur * 0.15),
        max(0.0, total_dur * 0.45),
        max(0.0, total_dur * 0.75),
    ]
    segments: list[np.ndarray] = []
    for off in offsets:
        dur = min(MAX_SECTION_SECONDS, max(1.0, total_dur - off))
        seg, _ = librosa.load(str(file_path), sr=SAMPLE_RATE, mono=True, offset=off, duration=dur)
        if seg.size > 0:
            segments.append(seg)

    if not segments:
        y, sr = librosa.load(str(file_path), sr=SAMPLE_RATE, mono=True, duration=30.0)
        return y, int(sr)
    return np.concatenate(segments), SAMPLE_RATE


def _clamp01(value: float) -> float:
    return float(max(0.0, min(1.0, value)))


def extract_audio_features(
    *,
    track_id: str,
    file_path: Path,
    file_size: int,
    mtime_ns: int,
) -> AudioFeaturesResult:
    """Extract normalized audio descriptors and heuristic valence/arousal estimates."""
    try:
        y, sr = _load_representative_audio(file_path)
        if y is None or y.size == 0:
            return AudioFeaturesResult(
                track_id=track_id,
                analysis_version=ANALYSIS_VERSION,
                file_size=file_size,
                mtime_ns=mtime_ns,
                analysis_status="failed",
                error_message="Audio stream is empty or unreadable.",
            )

        rms = librosa.feature.rms(y=y)[0]
        rms_mean = float(np.mean(rms)) if rms.size else 0.0
        rms_p95 = float(np.percentile(rms, 95)) if rms.size else 0.0
        rms_p10 = float(np.percentile(rms, 10)) if rms.size else 0.0
        dynamic_range = float(max(0.0, rms_p95 - rms_p10))

        centroid = librosa.feature.spectral_centroid(y=y, sr=sr)[0]
        centroid_mean = float(np.mean(centroid)) if centroid.size else 0.0

        rolloff = librosa.feature.spectral_rolloff(y=y, sr=sr)[0]
        rolloff_mean = float(np.mean(rolloff)) if rolloff.size else 0.0

        onset_env = librosa.onset.onset_strength(y=y, sr=sr)
        onset_mean = float(np.mean(onset_env)) if onset_env.size else 0.0
        rhythmic_activity = float(np.std(onset_env)) if onset_env.size else 0.0

        try:
            tempo, _ = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr)
            bpm = float(np.asarray(tempo).reshape(-1)[0]) if np.size(tempo) else 0.0
        except Exception:
            bpm = 0.0

        # Short signals (<2048 samples) can fail STFT/chroma cleanly if not guarded
        if y.size >= 2048:
            chroma = librosa.feature.chroma_stft(y=y, sr=sr)
            chroma_summary = [round(float(v), 4) for v in np.mean(chroma, axis=1)]
            mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13)
            mfcc_summary = [round(float(v), 4) for v in np.mean(mfcc, axis=1)]
        else:
            chroma_summary = [0.0] * 12
            mfcc_summary = [0.0] * 13

        # Heuristic arousal/valence estimates (0..1), NOT validated ML emotion predictions.
        norm_rms = _clamp01(rms_mean / 0.18)
        norm_bpm = _clamp01((bpm - 55.0) / 110.0) if bpm > 0 else 0.35
        norm_onset = _clamp01(onset_mean / 2.8)
        norm_centroid = _clamp01((centroid_mean - 600.0) / 3200.0)

        arousal_estimate = round(
            _clamp01(0.40 * norm_rms + 0.35 * norm_bpm + 0.25 * norm_onset),
            4,
        )
        valence_estimate = round(
            _clamp01(0.45 * norm_centroid + 0.35 * norm_bpm + 0.20 * (1.0 - _clamp01(dynamic_range / 0.25))),
            4,
        )

        return AudioFeaturesResult(
            track_id=track_id,
            analysis_version=ANALYSIS_VERSION,
            file_size=file_size,
            mtime_ns=mtime_ns,
            analysis_status="completed",
            bpm=round(bpm, 2),
            rms_energy=round(rms_mean, 5),
            spectral_centroid=round(centroid_mean, 2),
            spectral_rolloff=round(rolloff_mean, 2),
            onset_strength=round(onset_mean, 4),
            rhythmic_activity=round(rhythmic_activity, 4),
            dynamic_range=round(dynamic_range, 5),
            chroma_summary=chroma_summary,
            mfcc_summary=mfcc_summary,
            valence_estimate=valence_estimate,
            arousal_estimate=arousal_estimate,
        )
    except Exception as exc:
        return AudioFeaturesResult(
            track_id=track_id,
            analysis_version=ANALYSIS_VERSION,
            file_size=file_size,
            mtime_ns=mtime_ns,
            analysis_status="failed",
            error_message=str(exc)[:240],
        )


def features_to_db_dict(features: AudioFeaturesResult, analyzed_at: str) -> dict[str, Any]:
    """Convert AudioFeaturesResult into the dict expected by upsert_track_audio_features."""
    import json

    return {
        "track_id": features.track_id,
        "analysis_version": features.analysis_version,
        "file_size": features.file_size,
        "mtime_ns": features.mtime_ns,
        "analysis_status": features.analysis_status,
        "error_message": features.error_message,
        "bpm": features.bpm,
        "rms_energy": features.rms_energy,
        "spectral_centroid": features.spectral_centroid,
        "spectral_rolloff": features.spectral_rolloff,
        "onset_strength": features.onset_strength,
        "rhythmic_activity": features.rhythmic_activity,
        "dynamic_range": features.dynamic_range,
        "chroma_summary_json": json.dumps(features.chroma_summary),
        "mfcc_summary_json": json.dumps(features.mfcc_summary),
        "valence_estimate": features.valence_estimate,
        "arousal_estimate": features.arousal_estimate,
        "analyzed_at": analyzed_at,
    }
