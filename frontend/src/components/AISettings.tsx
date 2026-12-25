import { useMemo, useState } from "react";
import { RefreshCw, Save } from "lucide-react";
import type { DiscoveredModel, LLMProviderName, LLMStatus } from "../types";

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
    </section>
  );
}
