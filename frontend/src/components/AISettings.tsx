import type { LLMProviderName, LLMStatus } from "../types";

interface AISettingsProps {
  llmStatus: LLMStatus | null;
  provider: LLMProviderName;
  model: string;
  testing: boolean;
  testMessage: { kind: "success" | "error"; text: string } | null;
  onProviderChange: (provider: LLMProviderName) => void;
  onModelChange: (model: string) => void;
  onTestConnection: () => void;
}

export function AISettings({
  llmStatus,
  provider,
  model,
  testing,
  testMessage,
  onProviderChange,
  onModelChange,
  onTestConnection,
}: AISettingsProps) {
  const providerInfo = llmStatus?.providers[provider];
  const isKeyConfigured = providerInfo?.key_configured ?? false;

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

        <label className="field-row">
          Model ID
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
          and are never exposed to the UI. Only your command and bounded metadata
          summaries are sent to the selected provider.
        </div>

        <button onClick={onTestConnection} disabled={testing}>
          {testing ? "Testing Connection..." : "Test Connection"}
        </button>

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
