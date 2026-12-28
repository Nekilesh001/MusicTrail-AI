"""Schemas and constants for the Music Intelligence Engine."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

ANALYSIS_VERSION = 1

MOOD_CATEGORIES: tuple[str, ...] = (
    "Happy",
    "Sad",
    "Emotional",
    "Romantic",
    "Relaxing",
    "Energetic",
    "Melancholic",
    "Dreamy",
    "Dark",
    "Peaceful",
    "Nostalgic",
    "Intense",
    "Motivational",
    "Party",
    "Unknown",
)

ACTIVITY_TAGS: tuple[str, ...] = (
    "Late Night Drive",
    "Workout",
    "Study",
    "Travel",
    "Sleep",
    "Relaxation",
    "Party",
    "Morning",
    "Focus",
)


class MoodLabel(BaseModel):
    mood: str
    confidence: float = Field(ge=0.0, le=1.0)
    source: str


class ActivityLabel(BaseModel):
    activity: str
    confidence: float = Field(ge=0.0, le=1.0)
    source: str


class AudioFeaturesResult(BaseModel):
    track_id: str
    analysis_version: int = ANALYSIS_VERSION
    file_size: int = 0
    mtime_ns: int = 0
    analysis_status: Literal["completed", "failed", "pending", "skipped"] = "completed"
    error_message: str | None = None
    bpm: float | None = None
    rms_energy: float | None = None
    spectral_centroid: float | None = None
    spectral_rolloff: float | None = None
    onset_strength: float | None = None
    rhythmic_activity: float | None = None
    dynamic_range: float | None = None
    chroma_summary: list[float] = Field(default_factory=list)
    mfcc_summary: list[float] = Field(default_factory=list)
    valence_estimate: float | None = None
    arousal_estimate: float | None = None


class AnalysisProgress(BaseModel):
    library_id: int | None = None
    status: Literal["idle", "running", "paused", "cancelled", "completed", "failed"] = "idle"
    mode: str = "all"
    total_tracks: int = 0
    completed_count: int = 0
    cached_count: int = 0
    pending_count: int = 0
    failed_count: int = 0
    current_track_id: str | None = None
    current_track_title: str | None = None
    last_error: str | None = None


class RecommendationItem(BaseModel):
    track_id: str
    title: str
    artist: str
    album: str
    duration_sec: float
    moods: list[MoodLabel] = Field(default_factory=list)
    activities: list[ActivityLabel] = Field(default_factory=list)
    score: float
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    low_confidence: bool = False
    user_feedback: str | None = None


class TrackClassificationUpdate(BaseModel):
    moods: list[str] = Field(default_factory=list, max_length=15)
    excluded_moods: list[str] = Field(default_factory=list, max_length=15)
