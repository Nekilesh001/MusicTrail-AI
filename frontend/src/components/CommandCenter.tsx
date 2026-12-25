import { Sparkles } from "lucide-react";
import type { LLMDecisionPreview, LLMProviderName } from "../types";

interface CommandCenterProps {
  backendReady: boolean;
  activeProvider: LLMProviderName;
  activeModel: string;
  keyConfigured: boolean;
  connectionStatus: "untested" | "testing" | "connected" | "error";
  command: string;
  submitting: boolean;
  decision: LLMDecisionPreview | null;
  error: string | null;
  onCommandChange: (val: string) => void;
  onSubmit: () => void;
  onClear: () => void;
}

export function CommandCenter({
  backendReady,
  activeProvider,
  activeModel,
  keyConfigured,
  connectionStatus,
  command,
  submitting,
  decision,
  error,
  onCommandChange,
  onSubmit,
  onClear,
}: CommandCenterProps) {
  return (
    <section className="panel" data-testid="ai-command-center">
      <div className="panel-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Sparkles size={16} color="#8b5cf6" />
          <h2>AI Command Center</h2>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span className="status-pill ai">
            Provider: {activeProvider.toUpperCase()}
          </span>
          <span className="status-pill">
            Model: {activeModel || "Not set"}
          </span>
          <span
            className={`status-pill ${
              connectionStatus === "connected"
                ? "ready"
                : connectionStatus === "error" || !keyConfigured
                ? "error"
                : ""
            }`}
          >
            {connectionStatus === "connected"
              ? "Connected"
              : connectionStatus === "testing"
              ? "Testing..."
              : connectionStatus === "error"
              ? "Connection Error"
              : keyConfigured
              ? "Key Configured"
              : "Key Not Configured"}
          </span>
        </div>
      </div>

      <div className="card-body">
        <div className="filters-row" style={{ padding: 0, borderBottom: "none" }}>
          <input
            type="text"
            aria-label="AI Command Input"
            placeholder="Try: Find five songs by A. R. Rahman, or Create a playlist named Night Drive..."
            value={command}
            disabled={submitting}
            onChange={(e) => onCommandChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && command.trim() && !submitting) {
                onSubmit();
              }
            }}
          />
          <button
            className="ai-btn"
            disabled={!backendReady || !command.trim() || submitting}
            onClick={onSubmit}
          >
            {submitting ? "Analyzing..." : "Submit Command"}
          </button>
          <button
            disabled={submitting && !command && !decision && !error}
            onClick={onClear}
          >
            Clear
          </button>
        </div>

        {error && (
          <div className="banner error" style={{ margin: 0 }} role="alert">
            {error}
          </div>
        )}

        {decision && (
          <div className="banner" style={{ margin: 0 }} data-testid="decision-preview">
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
              <strong>Action Preview: {decision.selected_action}</strong>
              <span className="muted">
                {decision.requires_human_approval
                  ? "Human approval required before execution"
                  : "Read-only / non-destructive action"}
              </span>
            </div>

            {!decision.is_implemented && (
              <div className="banner warning" style={{ margin: "8px 0" }}>
                Planned action: <code>{decision.selected_action}</code> is recognized by the
                decision engine and scheduled for a future stage (not executed in Stage 2).
              </div>
            )}

            <div style={{ display: "grid", gap: 4, marginTop: 8 }}>
              <div>
                <span className="muted">Intent:</span> {decision.user_intent}
              </div>
              <div>
                <span className="muted">Goal:</span> {decision.goal_description}
              </div>
              {decision.target_count !== null && (
                <div>
                  <span className="muted">Target Count:</span> {decision.target_count}
                </div>
              )}
              <div>
                <span className="muted">Parameters:</span>{" "}
                <code>{JSON.stringify(decision.parameters)}</code>
              </div>
              <div>
                <span className="muted">Explanation:</span> {decision.explanation}
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
