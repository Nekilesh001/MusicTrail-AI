import { useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronRight,
  ListPlus,
  MessageSquarePlus,
  Play,
  Sparkles,
  Tag,
  ThumbsDown,
  ThumbsUp,
  Trash2,
} from "lucide-react";
import type {
  AgentRunResult,
  ConversationItem,
  LLMProviderName,
  PendingApprovalRun,
  TrackItem,
} from "../types";

function formatDuration(sec: number): string {
  const total = Math.max(0, Math.round(sec));
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${rem.toString().padStart(2, "0")}`;
}

export interface AssistantChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  result?: AgentRunResult;
}

interface CommandCenterProps {
  backendReady: boolean;
  activeProvider: LLMProviderName;
  activeModel: string;
  keyConfigured: boolean;
  connectionStatus: "untested" | "testing" | "connected" | "error";
  command: string;
  submitting: boolean;
  messages: AssistantChatMessage[];
  selectedTrackIds: Set<string>;
  error: string | null;
  onCommandChange: (val: string) => void;
  onSubmit: (overrideCommand?: string) => void;
  onClear: () => void;
  onPlayTrack: (track: TrackItem, queue: TrackItem[]) => void;
  onAddTrackToPlaylist: (trackId: string) => void;
  onOpenPlaylist: (name: string) => void;
  conversations?: ConversationItem[];
  activeThreadId?: string;
  pendingApprovals?: PendingApprovalRun[];
  onNewConversation?: () => void;
  onSelectConversation?: (threadId: string) => void;
  onDeleteConversation?: (threadId: string) => void;
  onResumeApproval?: (
    run: PendingApprovalRun,
    decision: "approve" | "reject" | "cancel" | "alternatives"
  ) => void;
  onTrackFeedback?: (
    track: TrackItem,
    feedbackType: "good_match" | "not_a_match",
    contextMood?: string
  ) => void;
  onEditTrackMoods?: (track: TrackItem, moods: string[]) => void;
}

export function CommandCenter({
  backendReady,
  activeProvider,
  activeModel,
  keyConfigured,
  connectionStatus,
  command,
  submitting,
  messages,
  selectedTrackIds,
  error,
  onCommandChange,
  onSubmit,
  onClear,
  onPlayTrack,
  onAddTrackToPlaylist,
  onOpenPlaylist,
  conversations = [],
  activeThreadId = "default",
  pendingApprovals = [],
  onNewConversation,
  onSelectConversation,
  onDeleteConversation,
  onResumeApproval,
  onTrackFeedback,
  onEditTrackMoods,
}: CommandCenterProps) {
  const [expandedActivityIds, setExpandedActivityIds] = useState<Set<string>>(
    new Set()
  );

  const toggleActivity = (id: string) => {
    setExpandedActivityIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  return (
    <section className="panel" data-testid="ai-command-center">
      <div className="panel-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Sparkles size={16} color="#8b5cf6" />
          <h2>AI Assistant</h2>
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
        {onNewConversation && (
          <div
            className="button-row"
            style={{ justifyContent: "space-between", flexWrap: "wrap", paddingBottom: 8, borderBottom: "1px solid var(--border)" }}
            data-testid="conversation-bar"
          >
            <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              <button type="button" onClick={onNewConversation}>
                <MessageSquarePlus size={14} />
                <span>New Chat</span>
              </button>
              {conversations.length > 0 && onSelectConversation && (
                <select
                  aria-label="Conversation history"
                  value={activeThreadId}
                  onChange={(e) => onSelectConversation(e.target.value)}
                >
                  {conversations.map((c) => (
                    <option key={c.thread_id} value={c.thread_id}>
                      {c.title}
                    </option>
                  ))}
                </select>
              )}
              {conversations.length > 1 && onDeleteConversation && (
                <button
                  type="button"
                  title="Delete conversation"
                  aria-label="Delete conversation"
                  onClick={() => onDeleteConversation(activeThreadId)}
                >
                  <Trash2 size={13} />
                </button>
              )}
            </div>
            {pendingApprovals.length > 0 && (
              <span className="status-pill ai">
                {pendingApprovals.length} Pending Approval(s)
              </span>
            )}
          </div>
        )}

        {pendingApprovals.length > 0 && onResumeApproval && (
          <div className="banner" style={{ border: "1px solid var(--ai-accent, #8b5cf6)" }} data-testid="pending-approvals-banner">
            {pendingApprovals.map((pa) => (
              <div key={pa.run_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <div>
                  <strong>Pending Approval:</strong> {pa.current_goal || pa.original_goal}
                </div>
                <div className="button-row">
                  <button type="button" className="primary" onClick={() => onResumeApproval(pa, "approve")}>
                    <Check size={13} />
                    <span>Approve</span>
                  </button>
                  <button type="button" onClick={() => onResumeApproval(pa, "reject")}>
                    Reject
                  </button>
                  <button type="button" onClick={() => onResumeApproval(pa, "alternatives")}>
                    Alternatives
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
        {messages.length === 0 ? (
          <div className="banner">
            <strong>Ask MusicTrail AI</strong>
            <div className="muted" style={{ marginTop: 4 }}>
              Try: &ldquo;Find me Arctic Monkeys songs&rdquo;, &ldquo;Play the first one&rdquo;,
              &ldquo;What was the last artist I searched for?&rdquo;, or
              &ldquo;Find five relaxing English songs&rdquo;.
            </div>
          </div>
        ) : (
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 10,
              maxHeight: "52vh",
              overflowY: "auto",
              paddingRight: 4,
            }}
            data-testid="assistant-messages"
          >
            {messages.map((msg) => {
              const res = msg.result;
              const isExpanded = expandedActivityIds.has(msg.id);
              const steps = res?.activity.steps ?? [];
              return (
                <div
                  key={msg.id}
                  className="banner"
                  style={{
                    borderColor:
                      msg.role === "user"
                        ? "rgba(139, 92, 246, 0.4)"
                        : res?.activity.execution_status === "playback_failed"
                        ? "rgba(239, 68, 68, 0.5)"
                        : "var(--border)",
                    background:
                      msg.role === "user"
                        ? "rgba(139, 92, 246, 0.08)"
                        : "var(--surface-elevated)",
                  }}
                >
                  <div className="muted" style={{ marginBottom: 4 }}>
                    {msg.role === "user" ? "You" : "MusicTrail AI"}
                  </div>
                  <div style={{ fontSize: 13.5 }}>{msg.text}</div>

                  {res?.activity.execution_status === "playback_failed" &&
                    res.playback_command?.track && (
                      <div className="button-row" style={{ marginTop: 8 }}>
                        <button
                          type="button"
                          className="primary"
                          onClick={() =>
                            onPlayTrack(
                              {
                                ...(res.playback_command!.track as TrackItem),
                                library_id: 0,
                                rel_path: "",
                                album: "",
                                duration_sec: 0,
                                fmt: "",
                                file_size: 0,
                                mtime_ns: 0,
                              },
                              []
                            )
                          }
                        >
                          <Play size={13} />
                          <span>Play Manually</span>
                        </button>
                      </div>
                    )}

                  {res && res.clarification_options.length > 0 && (
                    <div className="button-row" style={{ marginTop: 8 }}>
                      {res.clarification_options.map((opt) => (
                        <button
                          key={opt}
                          type="button"
                          disabled={submitting}
                          onClick={() => onSubmit(opt)}
                        >
                          {opt}
                        </button>
                      ))}
                    </div>
                  )}

                  {res && res.tracks.length > 0 && (
                    <div
                      style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: 6,
                        marginTop: 10,
                      }}
                      data-testid="assistant-track-results"
                    >
                      {res.tracks.map((track, idx) => {
                        const isSelected = selectedTrackIds.has(track.track_id);
                        return (
                          <div key={track.track_id} className="list-item">
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontWeight: 500 }}>
                                {idx + 1}. {track.title}
                              </div>
                              <div className="muted">
                                {track.artist} • {track.album} •{" "}
                                {formatDuration(track.duration_sec)}
                                {typeof track.confidence === "number"
                                  ? ` • ${Math.round(track.confidence * 100)}% match`
                                  : ""}
                              </div>
                              {track.reason && (
                                <div className="muted" style={{ fontSize: 12 }}>
                                  {track.reason}
                                </div>
                              )}
                              {track.moods && track.moods.length > 0 && (
                                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                                  {track.moods.slice(0, 3).map((m) => (
                                    <span key={m.mood} className="status-pill" style={{ fontSize: 10, padding: "1px 6px" }}>
                                      {m.mood}
                                    </span>
                                  ))}
                                </div>
                              )}
                            </div>
                            <div className="button-row" style={{ flexWrap: "wrap" }}>
                              <button
                                type="button"
                                aria-label={`Play ${track.title}`}
                                onClick={() => onPlayTrack(track, res.tracks)}
                              >
                                <Play size={13} />
                                <span>Play</span>
                              </button>
                              <button
                                type="button"
                                className={isSelected ? "primary" : ""}
                                onClick={() => onAddTrackToPlaylist(track.track_id)}
                              >
                                <ListPlus size={13} />
                                <span>
                                  {isSelected ? "Selected" : "Add to Playlist"}
                                </span>
                              </button>
                              {onTrackFeedback && (
                                <>
                                  <button
                                    type="button"
                                    title="Good match"
                                    aria-label={`Good match ${track.title}`}
                                    onClick={() => onTrackFeedback(track, "good_match")}
                                  >
                                    <ThumbsUp size={13} />
                                  </button>
                                  <button
                                    type="button"
                                    title="Not a match"
                                    aria-label={`Not a match ${track.title}`}
                                    onClick={() => onTrackFeedback(track, "not_a_match")}
                                  >
                                    <ThumbsDown size={13} />
                                  </button>
                                </>
                              )}
                              {onEditTrackMoods && (
                                <button
                                  type="button"
                                  title="Edit mood"
                                  aria-label={`Edit mood ${track.title}`}
                                  onClick={() => {
                                    const next = window.prompt(
                                      `Enter comma-separated moods for "${track.title}":`,
                                      (track.moods || []).map((m) => m.mood).join(", ")
                                    );
                                    if (next !== null) {
                                      onEditTrackMoods(
                                        track,
                                        next.split(",").map((s) => s.trim()).filter(Boolean)
                                      );
                                    }
                                  }}
                                >
                                  <Tag size={13} />
                                </button>
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {res && res.playlists.length > 0 && (
                    <div
                      style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: 6,
                        marginTop: 10,
                      }}
                    >
                      {res.playlists.map((pl) => (
                        <div key={pl.name} className="list-item">
                          <div>
                            <div style={{ fontWeight: 500 }}>{pl.name}</div>
                            <div className="muted">{pl.rel_path}</div>
                          </div>
                          <button
                            type="button"
                            onClick={() => onOpenPlaylist(pl.name)}
                          >
                            Open
                          </button>
                        </div>
                      ))}
                    </div>
                  )}

                  {res && (
                    <div style={{ marginTop: 10 }} data-testid="agent-activity-container">
                      <button
                        type="button"
                        onClick={() => toggleActivity(msg.id)}
                        aria-expanded={isExpanded}
                      >
                        {isExpanded ? (
                          <ChevronDown size={14} />
                        ) : (
                          <ChevronRight size={14} />
                        )}
                        <span>
                          Agent Activity ({res.activity.selected_action} •{" "}
                          {res.activity.execution_status})
                        </span>
                      </button>

                      {isExpanded && (
                        <div
                          className="banner"
                          style={{ marginTop: 8, display: "grid", gap: 6 }}
                          data-testid="agent-activity-details"
                        >
                          <div>
                            <span className="muted">Goal Progress:</span>{" "}
                            {res.activity.goal_satisfied ? "Satisfied" : "Pending / Unmet"}{" "}
                            ({res.activity.iterations} model decision(s)) —{" "}
                            {res.activity.goal_description}
                          </div>
                          {res.activity.requested_count !== null && (
                            <div className="muted">
                              Requested: {res.activity.requested_count} • Matched:{" "}
                              {res.activity.matched_count ?? 0} • Remaining:{" "}
                              {res.activity.remaining_count ?? 0}
                            </div>
                          )}
                          {steps.length > 0 ? (
                            steps.map((step) => (
                              <div
                                key={`step-${step.iteration}-${step.tool}`}
                                className="list-item"
                                style={{ flexDirection: "column", alignItems: "flex-start" }}
                              >
                                <div>
                                  <strong>
                                    Step {step.iteration}: {step.tool}
                                  </strong>{" "}
                                  <span className="muted">
                                    ({step.status}, {step.result_count} result(s))
                                  </span>
                                </div>
                                <div>{step.outcome}</div>
                                <div className="muted">
                                  Parameters:{" "}
                                  {Object.keys(step.parameters).length > 0
                                    ? Object.entries(step.parameters)
                                        .map(([k, v]) => `${k}=${String(v)}`)
                                        .join(", ")
                                    : "none"}
                                </div>
                              </div>
                            ))
                          ) : (
                            <div className="muted">
                              {res.activity.observations.join(" ")}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {error && (
          <div className="banner error" style={{ margin: 0 }} role="alert">
            {error}
          </div>
        )}

        <div className="filters-row" style={{ padding: 0, borderBottom: "none" }}>
          <input
            type="text"
            aria-label="AI Command Input"
            placeholder="Try: Find me Arctic Monkeys songs, or Play the first one..."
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
            onClick={() => onSubmit()}
          >
            {submitting ? "Running..." : "Send"}
          </button>
          <button
            disabled={submitting && !command && messages.length === 0 && !error}
            onClick={onClear}
          >
            Clear
          </button>
        </div>
      </div>
    </section>
  );
}
