import { useMemo, useState } from "react";
import { Activity, Pause, Play, RefreshCw, RotateCcw, Save, Square } from "lucide-react";
import type {
  AnalysisProgress,
  DiscoveredModel,
  LearnedPreference,
  LLMProviderName,
  LLMStatus,
} from "../types";

interface AISettingsProps {
  llmStatus: LLMStatus | null;
  provider: LLMProviderName;
  model: string;
  availableModels: DiscoveredModel[];
  fetchingModels: boolean;
  modelsError: string | null;
  testing: boolean;
  savingPrefs: boolean;
  testMessage: { kind: "success" | "error"; text: string } | null;
  onProviderChange: (provider: LLMProviderName) => void;
  onModelChange: (model: string) => void;
  onFetchModels: () => void;
  onSavePreferences: () => void;
  onTestConnection: () => void;
  rootPath?: string;
  analysisProgress?: AnalysisProgress | null;
  analysisStats?: {
    total_tracks: number;
    locally_analyzed: number;
    cloud_enriched: number;
    unknown_language: number;
    failed_tracks: number;
    remaining_tracks: number;
  } | null;
  cloudEnrichment?: boolean;
  learnedPrefs?: LearnedPreference[];
  onStartAnalysis?: (mode: "all" | "new" | "retry_failed" | "enrich_missing" | "force_all") => void;
  onPauseAnalysis?: () => void;
  onResumeAnalysis?: () => void;
  onCancelAnalysis?: () => void;
  onToggleCloudEnrichment?: (val: boolean) => void;
  onResetPreferences?: () => void;
  onResetAutoClassifications?: () => void;
}

export function AISettings({
  llmStatus,
  provider,
  model,
  availableModels,
  fetchingModels,
  modelsError,
  testing,
  savingPrefs,
  testMessage,
  onProviderChange,
  onModelChange,
  onFetchModels,
  onSavePreferences,
  onTestConnection,
  rootPath = "",
  analysisProgress = null,
  analysisStats = null,
  cloudEnrichment = false,
  learnedPrefs = [],
  onStartAnalysis,
  onPauseAnalysis,
  onResumeAnalysis,
  onCancelAnalysis,
  onToggleCloudEnrichment,
  onResetPreferences,
  onResetAutoClassifications,
}: AISettingsProps) {
  const [modelSearch, setModelSearch] = useState("");
  const providerInfo = llmStatus?.providers[provider];
  const isKeyConfigured = providerInfo?.key_configured ?? false;

  const filteredModels = useMemo(() => {
    const q = modelSearch.trim().toLowerCase();
    if (!q) return availableModels;
    return availableModels.filter((m) => m.id.toLowerCase().includes(q));
  }, [availableModels, modelSearch]);

  return (
    <section className="panel" data-testid="ai-settings">
      <div className="panel-header">
        <h2>AI Settings</h2>
        <span className={`status-pill ${isKeyConfigured ? "ready" : "error"}`}>
          {isKeyConfigured ? "API Key Configured" : "API Key Missing"}
        </span>
      </div>

      <div className="card-body">
        <label className="field-row">
          LLM Provider
          <select
            aria-label="LLM Provider"
            value={provider}
            onChange={(e) => onProviderChange(e.target.value as LLMProviderName)}
          >
            <option value="groq">Groq</option>
            <option value="nvidia">NVIDIA</option>
          </select>
        </label>

        <div className="button-row">
          <button
            type="button"
            onClick={onFetchModels}
            disabled={fetchingModels || !isKeyConfigured}
          >
            <RefreshCw size={14} className={fetchingModels ? "spin" : ""} />
            <span>
              {fetchingModels
                ? "Fetching Models..."
                : availableModels.length > 0
                ? "Refresh Models"
                : "Fetch Available Models"}
            </span>
          </button>
          <span className="muted">
            Configured model: <code>{model || "None"}</code>
          </span>
        </div>

        {modelsError && (
          <div className="banner error" role="alert">
            {modelsError}
          </div>
        )}

        {availableModels.length > 0 && (
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 8,
              padding: 10,
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--surface-elevated)",
            }}
          >
            <label className="field-row">
              Filter Discovered Models ({filteredModels.length})
              <input
                type="text"
                aria-label="Filter Models"
                placeholder="Search model ID..."
                value={modelSearch}
                onChange={(e) => setModelSearch(e.target.value)}
              />
            </label>
            <label className="field-row">
              Select Discovered Model
              <select
                aria-label="Discovered Model Select"
                value={
                  availableModels.some((m) => m.id === model) ? model : ""
                }
                onChange={(e) => {
                  if (e.target.value) onModelChange(e.target.value);
                }}
              >
                <option value="">-- Choose a discovered model --</option>
                {filteredModels.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.id}
                    {m.is_chat_candidate ? "" : " (non-chat / audio)"}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}

        <label className="field-row">
          Model ID (Manual Fallback or Selected)
          <input
            type="text"
            aria-label="Model ID"
            placeholder="Configured in .env or enter model ID"
            value={model}
            onChange={(e) => onModelChange(e.target.value)}
          />
        </label>

        <div className="muted">
          Credentials are read from local <code>.env</code> or environment variables
          and are never exposed to the UI. Test Connection verifies structured JSON
          compatibility for the selected model.
        </div>

        <div className="button-row">
          <button
            type="button"
            onClick={onSavePreferences}
            disabled={savingPrefs}
          >
            <Save size={14} />
            <span>{savingPrefs ? "Saving..." : "Save Preferences"}</span>
          </button>
          <button type="button" onClick={onTestConnection} disabled={testing}>
            {testing ? "Testing Connection..." : "Test Connection"}
          </button>
        </div>

        {testMessage && (
          <div
            className={`banner ${testMessage.kind}`}
            style={{ margin: 0 }}
            role="status"
          >
            {testMessage.text}
          </div>
        )}
      </div>

      {onStartAnalysis && (
        <div
          className="card-body"
          style={{ marginTop: 18, paddingTop: 16, borderTop: "1px solid var(--border)" }}
          data-testid="music-analysis-settings"
        >
          <div className="panel-header" style={{ padding: 0, marginBottom: 8 }}>
            <h3 style={{ display: "flex", alignItems: "center", gap: 6, margin: 0 }}>
              <Activity size={16} />
              <span>Music Analysis &amp; Personalization</span>
            </h3>
            {analysisProgress && (
              <span className="status-pill">
                {analysisProgress.status.toUpperCase()}
              </span>
            )}
          </div>

          <div className="muted">
            Extracts local audio descriptors (BPM, energy, spectral centroid, dynamic range)
            to power mood search. Audio files are never sent to the cloud.
          </div>

          <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <input
              type="checkbox"
              checked={cloudEnrichment}
              onChange={(e) => onToggleCloudEnrichment?.(e.target.checked)}
            />
            <span>Opt-in: Enrich mood tags with bounded LLM metadata batches</span>
          </label>

          <div className="button-row">
            <button
              type="button"
              className="primary"
              disabled={!rootPath || analysisProgress?.status === "running"}
              onClick={() => onStartAnalysis("all")}
            >
              <Play size={14} />
              <span>Analyze Library</span>
            </button>
            <button
              type="button"
              disabled={!rootPath || analysisProgress?.status === "running"}
              onClick={() => onStartAnalysis("new")}
            >
              <span>Analyze New Songs</span>
            </button>
            <button
              type="button"
              disabled={!rootPath || analysisProgress?.status === "running"}
              onClick={() => onStartAnalysis("enrich_missing")}
            >
              <span>Enrich Missing Info</span>
            </button>
            <button
              type="button"
              disabled={!rootPath || analysisProgress?.status === "running"}
              onClick={() => onStartAnalysis("retry_failed")}
            >
              <span>Retry Failed</span>
            </button>
            <button
              type="button"
              disabled={!rootPath || analysisProgress?.status === "running"}
              onClick={() => onStartAnalysis("force_all")}
            >
              <span>Force Full Reanalysis</span>
            </button>
            {analysisProgress?.status === "running" && onPauseAnalysis && (
              <button type="button" onClick={onPauseAnalysis}>
                <Pause size={14} />
                <span>Pause</span>
              </button>
            )}
            {analysisProgress?.status === "paused" && onResumeAnalysis && (
              <button type="button" onClick={onResumeAnalysis}>
                <Play size={14} />
                <span>Resume</span>
              </button>
            )}
            {(analysisProgress?.status === "running" || analysisProgress?.status === "paused") &&
              onCancelAnalysis && (
                <button type="button" onClick={onCancelAnalysis}>
                  <Square size={14} />
                  <span>Cancel</span>
                </button>
              )}
          </div>

          {analysisStats && (
            <div className="muted" data-testid="analysis-stats">
              Total: {analysisStats.total_tracks} · Local: {analysisStats.locally_analyzed} · Cloud: {analysisStats.cloud_enriched} · Unknown lang: {analysisStats.unknown_language} · Failed: {analysisStats.failed_tracks} · Remaining: {analysisStats.remaining_tracks}
            </div>
          )}

          {analysisProgress && analysisProgress.total_tracks > 0 && (
            <div className="muted" role="status">
              Local analysis: {analysisProgress.completed_count} / {analysisProgress.total_tracks} completed
              {" · "}
              {analysisProgress.cached_count} local cached
              {" · "}
              {analysisProgress.pending_count} pending
              {" · "}
              {analysisProgress.failed_count} failed
              {(typeof analysisProgress.cloud_enriched_count === "number" ||
                typeof analysisProgress.cloud_cached_count === "number") && (
                <>
                  {" | "}
                  Cloud enrichment: {analysisProgress.cloud_enriched_count ?? 0} enriched
                  {" · "}
                  {analysisProgress.cloud_cached_count ?? 0} cloud cached
                </>
              )}
              {analysisProgress.current_track_title
                ? ` — Analyzing: ${analysisProgress.current_track_title}`
                : ""}
            </div>
          )}

          {onResetPreferences && (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
              <div className="button-row">
                <span className="muted">
                  Long-term preferences ({learnedPrefs.length} saved)
                </span>
                <button type="button" onClick={onResetPreferences}>
                  <RotateCcw size={14} />
                  <span>Reset Learned Preferences</span>
                </button>
                {onResetAutoClassifications && (
                  <button type="button" onClick={onResetAutoClassifications}>
                    <span>Reset Auto Classifications</span>
                  </button>
                )}
              </div>
              {learnedPrefs.length > 0 && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {learnedPrefs.map((p) => (
                    <span key={`${p.pref_type}-${p.value}`} className="status-pill">
                      {p.pref_type.replace(/_/g, " ")}: {p.value}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
