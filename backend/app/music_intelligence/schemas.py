"""Schemas and constants for the Music Intelligence Engine."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

ANALYSIS_VERSION = 1
CLASSIFICATION_VERSION = 2

SUPPORTED_LANGUAGES: tuple[str, ...] = (
    "English",
    "Tamil",
    "Hindi",
    "Malayalam",
    "Telugu",
    "Kannada",
    "Japanese",
    "Korean",
    "Unknown",
)

LANGUAGE_CODE_MAP: dict[str, tuple[str, str]] = {
    "english": ("English", "en"),
    "en": ("English", "en"),
    "eng": ("English", "en"),
    "tamil": ("Tamil", "ta"),
    "ta": ("Tamil", "ta"),
    "tam": ("Tamil", "ta"),
    "hindi": ("Hindi", "hi"),
    "hi": ("Hindi", "hi"),
    "hin": ("Hindi", "hi"),
    "malayalam": ("Malayalam", "ml"),
    "ml": ("Malayalam", "ml"),
    "mal": ("Malayalam", "ml"),
    "telugu": ("Telugu", "te"),
    "te": ("Telugu", "te"),
    "tel": ("Telugu", "te"),
    "kannada": ("Kannada", "kn"),
    "kn": ("Kannada", "kn"),
    "kan": ("Kannada", "kn"),
    "japanese": ("Japanese", "ja"),
    "ja": ("Japanese", "ja"),
    "jpn": ("Japanese", "ja"),
    "korean": ("Korean", "ko"),
    "ko": ("Korean", "ko"),
    "kor": ("Korean", "ko"),
    "unknown": ("Unknown", "und"),
    "und": ("Unknown", "und"),
}

MOOD_SYNONYMS: dict[str, str] = {
    "love": "Romantic",
    "romance": "Romantic",
    "heartbreak": "Sad",
    "cry": "Sad",
    "sorrow": "Sad",
    "chill": "Relaxing",
    "mellow": "Relaxing",
    "calm": "Peaceful",
    "soothing": "Peaceful",
    "ambient": "Peaceful",
    "feel": "Emotional",
    "feels": "Emotional",
    "touching": "Emotional",
    "upbeat": "Happy",
    "cheerful": "Happy",
    "joy": "Happy",
    "hype": "Energetic",
    "energetic": "Energetic",
    "pump": "Energetic",
    "workout": "Energetic",
    "moody": "Melancholic",
    "gloom": "Melancholic",
    "ethereal": "Dreamy",
    "throwback": "Nostalgic",
    "retro": "Nostalgic",
    "aggressive": "Intense",
    "heavy": "Intense",
    "inspire": "Motivational",
    "inspiring": "Motivational",
    "dance": "Party",
    "club": "Party",
}

RELATED_MOODS: dict[str, list[tuple[str, float]]] = {
    "Romantic": [("Emotional", 0.65), ("Dreamy", 0.55)],
    "Emotional": [("Sad", 0.65), ("Melancholic", 0.60), ("Romantic", 0.55)],
    "Sad": [("Melancholic", 0.78), ("Emotional", 0.70)],
    "Melancholic": [("Sad", 0.75), ("Emotional", 0.65), ("Nostalgic", 0.55)],
    "Relaxing": [("Peaceful", 0.80), ("Dreamy", 0.60)],
    "Peaceful": [("Relaxing", 0.80), ("Dreamy", 0.55)],
    "Dreamy": [("Relaxing", 0.65), ("Nostalgic", 0.55)],
    "Happy": [("Motivational", 0.65), ("Party", 0.60), ("Energetic", 0.55)],
    "Energetic": [("Party", 0.75), ("Motivational", 0.70), ("Intense", 0.60)],
    "Intense": [("Dark", 0.70), ("Energetic", 0.65)],
    "Dark": [("Intense", 0.70), ("Melancholic", 0.55)],
    "Party": [("Energetic", 0.75), ("Happy", 0.65)],
    "Motivational": [("Energetic", 0.70), ("Happy", 0.65)],
    "Nostalgic": [("Melancholic", 0.60), ("Emotional", 0.55), ("Dreamy", 0.55)],
}

ACTIVITY_SYNONYMS: dict[str, str] = {
    "night drive": "Late Night Drive",
    "late-night drive": "Late Night Drive",
    "late night": "Late Night Drive",
    "driving": "Late Night Drive",
    "gym": "Workout",
    "exercise": "Workout",
    "running": "Workout",
    "reading": "Study",
    "coding": "Focus",
    "work": "Focus",
    "sleepy": "Sleep",
    "bedtime": "Sleep",
    "relax": "Relaxation",
    "chill": "Relaxation",
    "road trip": "Travel",
    "commute": "Travel",
    "morning": "Morning",
    "club": "Party",
}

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
    cloud_enriched_count: int = 0
    cloud_cached_count: int = 0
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


class TrackLanguageUpdate(BaseModel):
    language: str = Field(..., min_length=1, max_length=60)


class TrackEnrichmentItem(BaseModel):
    track_id: str
    language: str = "Unknown"
    primary_mood: str = "Unknown"
    secondary_moods: list[str] = Field(default_factory=list, max_length=4)
    genre: str | None = None
    activities: list[str] = Field(default_factory=list, max_length=3)
    evidence_summary: str = ""
