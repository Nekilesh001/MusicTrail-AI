"""Local Music Intelligence Engine for MusicTrail AI."""

from app.music_intelligence.analysis_service import MusicAnalysisService
from app.music_intelligence.mood_classifier import classify_track_hybrid, enrich_tracks_with_llm
from app.music_intelligence.recommendation import recommend_tracks
from app.music_intelligence.schemas import (
    ACTIVITY_TAGS,
    ANALYSIS_VERSION,
    MOOD_CATEGORIES,
    AnalysisProgress,
    RecommendationItem,
)

__all__ = [
    "ACTIVITY_TAGS",
    "ANALYSIS_VERSION",
    "AnalysisProgress",
    "MOOD_CATEGORIES",
    "MusicAnalysisService",
    "RecommendationItem",
    "classify_track_hybrid",
    "enrich_tracks_with_llm",
    "recommend_tracks",
]
