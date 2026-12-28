import { useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronRight,
  FileText,
  ListChecks,
  ListPlus,
  MessageSquarePlus,
  Mic,
  Play,
  Sparkles,
  Square,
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
    decision: "approve" | "reject" | "modify" | "cancel" | "alternatives",
    options?: { modifiedMoods?: string[]; modifiedLanguage?: string }
  ) => void;
  resolvingApprovalIds?: Set<string>;
  resolvedApprovalIds?: Set<string>;
  onTrackFeedback?: (
    track: TrackItem,
    feedbackType: "good_match" | "not_a_match",
    contextMood?: string
  ) => void;
  onEditTrackMoods?: (track: TrackItem, moods: string[]) => void;
  rootPath?: string;
  onStop?: () => void;
  onOpenSettings?: () => void;
  onContinueAction?: (args: {
    threadId: string;
    runId: string;
    action:
      | "relax_constraints"
      | "change_search_criteria"
      | "accept_available_results"
      | "include_related_moods"
      | "include_unknown_language"
      | "drop_language"
      | "reduce_count"
      | "cancel_request";
    updatedCriteria?: Record<string, unknown>;
  }) => void;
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
  resolvingApprovalIds = new Set(),
  resolvedApprovalIds = new Set(),
  onTrackFeedback,
  onEditTrackMoods,
  rootPath = "",
  onStop,
  onOpenSettings,
  onContinueAction,
}: CommandCenterProps) {
  const [expandedActivityIds, setExpandedActivityIds] = useState<Set<string>>(
    new Set()
  );
  const [editingCriteriaRunId, setEditingCriteriaRunId] = useState<string | null>(null);
  const [criteriaMood, setCriteriaMood] = useState("");
  const [criteriaLang, setCriteriaLang] = useState("");
  const [criteriaArtist, setCriteriaArtist] = useState("");
  const [modifyingApprovalRunId, setModifyingApprovalRunId] = useState<string | null>(null);
  const [modifyDraftValue, setModifyDraftValue] = useState("");
  const [recording, setRecording] = useState(false);
  const [voiceLang, setVoiceLang] = useState("auto");
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const [showBulkPanel, setShowBulkPanel] = useState(false);
  const [bulkText, setBulkText] = useState("");
  const [bulkBatch, setBulkBatch] = useState<Record<string, unknown> | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const startVoiceRecording = async () => {
    setVoiceNote(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setVoiceNote("Microphone capture is unavailable in this environment.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        const buf = await blob.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let binary = "";
        for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
        const b64 = btoa(binary);
        try {
          const res = await window.musictrail.transcribeVoice?.({ audioBase64: b64, language: voiceLang });
          if (res?.text) {
            onCommandChange(res.text);
            setVoiceNote(`Transcribed (${res.language}) — review or edit before sending.`);
          }
        } catch (err) {
          setVoiceNote(err instanceof Error ? err.message : "Local transcription failed.");
        }
      };
      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch {
      setVoiceNote("Microphone permission denied or unavailable.");
    }
  };

  const stopVoiceRecording = (cancel = false) => {
    const rec = mediaRecorderRef.current;
    if (!rec) return;
    if (cancel) {
      rec.onstop = null;
      rec.stream.getTracks().forEach((t) => t.stop());
      setVoiceNote("Recording cancelled.");
    }
    rec.stop();
    mediaRecorderRef.current = null;
    setRecording(false);
  };

  const handleBulkSubmit = async (raw: string, inputType: "bulk_text" | "txt_import" | "csv_import") => {
    if (!raw.trim()) return;
    try {
      const res = await window.musictrail.createBulkBatch?.({
        threadId: activeThreadId,
        rawText: raw,
        inputType,
        rootPath: rootPath || undefined,
      });
      if (res?.batch) setBulkBatch(res.batch);
    } catch (err) {
      setVoiceNote(err instanceof Error ? err.message : "Bulk import failed.");
    }
  };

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
            {pendingApprovals.map((pa) => {
              const p = pa.pending_approval;
              const isBusy = resolvingApprovalIds.has(pa.run_id);
              const isDone = resolvedApprovalIds.has(pa.run_id);
              return (
                <div key={pa.run_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", padding: "4px 0" }}>
                  <div>
                    <strong>Pending Approval:</strong> {pa.current_goal || pa.original_goal}
                    {p?.title && (
                      <div className="muted">
                        Song: {p.title} ({p.artist || "Unknown Artist"})
                        {p.moods?.length ? ` • Proposed moods: ${p.moods.join(", ")}` : ""}
                        {p.language ? ` • Proposed language: ${p.language}` : ""}
                      </div>
                    )}
                  </div>
                  <div className="button-row">
                    <button
                      type="button"
                      className="primary"
                      disabled={isBusy || isDone}
                      onClick={() => onResumeApproval(pa, "approve")}
                    >
                      <Check size={13} />
                      <span>{isBusy ? "Applying..." : "Approve"}</span>
                    </button>
                    <button
                      type="button"
                      disabled={isBusy || isDone}
                      onClick={() => onResumeApproval(pa, "reject")}
                    >
                      Reject
                    </button>
                  </div>
                </div>
              );
            })}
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

                  {res && ((res.clarification_actions && res.clarification_actions.length > 0) || res.clarification_options.length > 0) && (
                    <div style={{ marginTop: 8 }}>
                      <div className="button-row" style={{ flexWrap: "wrap" }}>
                        {(res.clarification_actions && res.clarification_actions.length > 0
                          ? res.clarification_actions
                          : res.clarification_options.map((opt) => ({
                              action: opt.toLowerCase().includes("settings") || opt.toLowerCase().includes("analyze")
                                ? "analyze_library"
                                : opt.toLowerCase().includes("change")
                                ? "change_search_criteria"
                                : opt.toLowerCase().includes("relax")
                                ? "relax_constraints"
                                : opt.toLowerCase().includes("unknown")
                                ? "include_unknown_language"
                                : opt.toLowerCase().includes("accept")
                                ? "accept_available_results"
                                : opt.toLowerCase().includes("cancel")
                                ? "cancel_request"
                                : "include_related_moods",
                              label: opt,
                            }))
                        ).map((ca) => (
                          <button
                            key={`${ca.action}-${ca.label}`}
                            type="button"
                            disabled={submitting}
                            onClick={() => {
                              if (ca.action === "analyze_library") {
                                onOpenSettings?.();
                                return;
                              }
                              if (ca.action === "change_search_criteria") {
                                setEditingCriteriaRunId(res.run_id);
                                setCriteriaMood(String(res.activity.parameters.mood || ""));
                                setCriteriaLang(String(res.activity.parameters.language || ""));
                                setCriteriaArtist(String(res.activity.parameters.artist || ""));
                                return;
                              }
                              if (onContinueAction) {
                                onContinueAction({
                                  threadId: res.thread_id,
                                  runId: res.run_id,
                                  action: ca.action as
                                    | "relax_constraints"
                                    | "change_search_criteria"
                                    | "accept_available_results"
                                    | "include_related_moods"
                                    | "include_unknown_language"
                                    | "drop_language"
                                    | "reduce_count"
                                    | "cancel_request",
                                });
                              } else {
                                onSubmit(ca.label);
                              }
                            }}
                          >
                            {ca.label}
                          </button>
                        ))}
                      </div>
                      {editingCriteriaRunId === res.run_id && onContinueAction && (
                        <div className="filters-row" style={{ marginTop: 8, padding: 0, borderBottom: "none" }}>
                          <input
                            type="text"
                            placeholder="Mood (e.g. Relaxing)"
                            value={criteriaMood}
                            onChange={(e) => setCriteriaMood(e.target.value)}
                          />
                          <input
                            type="text"
                            placeholder="Language (e.g. English)"
                            value={criteriaLang}
                            onChange={(e) => setCriteriaLang(e.target.value)}
                          />
                          <input
                            type="text"
                            placeholder="Artist (optional)"
                            value={criteriaArtist}
                            onChange={(e) => setCriteriaArtist(e.target.value)}
                          />
                          <button
                            type="button"
                            className="primary"
                            onClick={() => {
                              onContinueAction({
                                threadId: res.thread_id,
                                runId: res.run_id,
                                action: "change_search_criteria",
                                updatedCriteria: {
                                  mood: criteriaMood.trim() || null,
                                  language: criteriaLang.trim() || null,
                                  artist: criteriaArtist.trim() || null,
                                },
                              });
                              setEditingCriteriaRunId(null);
                            }}
                          >
                            Apply Criteria
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  {res && res.pending_approval && onResumeApproval && (
                    <div
                      className="banner"
                      style={{ marginTop: 10, border: "1px solid var(--ai-accent, #8b5cf6)" }}
                      data-testid="inline-approval-card"
                    >
                      {(() => {
                        const ap = res.pending_approval!;
                        const isBusy = resolvingApprovalIds.has(res.run_id);
                        const isDone = resolvedApprovalIds.has(res.run_id);
                        const runObj: PendingApprovalRun = {
                          run_id: res.run_id,
                          thread_id: res.thread_id,
                          original_goal: res.activity.goal_description,
                          current_goal: res.activity.goal_description,
                          execution_status: res.activity.execution_status,
                          iteration_count: res.activity.iterations,
                          pending_approval: ap,
                          updated_at: new Date().toISOString(),
                        };
                        return (
                          <>
                            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                              <strong>Approval Required ({ap.operation_type.replace(/_/g, " ")})</strong>
                              {isDone && <span className="status-pill ready">Resolved</span>}
                            </div>
                            {ap.title && (
                              <div className="muted" style={{ marginTop: 4 }}>
                                <strong>Track:</strong> {ap.title} — {ap.artist || "Unknown Artist"}
                              </div>
                            )}
                            {ap.playlist_name && (
                              <div className="muted" style={{ marginTop: 4 }}>
                                <strong>Playlist:</strong> {ap.playlist_name} ({ap.track_ids?.length ?? 0} track(s), mode: {ap.storage_mode || "reference"})
                                {ap.destination ? ` • Destination: ${ap.destination}` : ""}
                              </div>
                            )}
                            {typeof ap.existing_count === "number" && (
                              <div className="muted">
                                <strong>Append Summary:</strong> {ap.existing_count} existing + {ap.newly_added_count ?? 0} new = {ap.final_count ?? ap.track_ids?.length ?? 0} total
                                {ap.skipped_duplicates && ap.skipped_duplicates.length > 0
                                  ? ` (skipped ${ap.skipped_duplicates.length} duplicate(s))`
                                  : ""}
                              </div>
                            )}
                            {ap.existing_moods && (
                              <div className="muted">
                                <strong>Existing moods:</strong> {ap.existing_moods.length > 0 ? ap.existing_moods.join(", ") : "None"}
                              </div>
                            )}
                            {ap.moods && (
                              <div className="muted">
                                <strong>Proposed moods:</strong> {ap.moods.join(", ")}
                              </div>
                            )}
                            {ap.existing_language && (
                              <div className="muted">
                                <strong>Existing language:</strong> {ap.existing_language}
                              </div>
                            )}
                            {ap.language && (
                              <div className="muted">
                                <strong>Proposed language:</strong> {ap.language}
                              </div>
                            )}
                            {ap.consequences && (
                              <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                                {ap.consequences}
                              </div>
                            )}

                            {modifyingApprovalRunId === res.run_id && (
                              <div className="filters-row" style={{ marginTop: 8, padding: 0, borderBottom: "none" }}>
                                <input
                                  type="text"
                                  aria-label="Modify proposed value"
                                  placeholder={ap.operation_type === "update_track_language" ? "Enter language" : "Comma-separated moods"}
                                  value={modifyDraftValue}
                                  onChange={(e) => setModifyDraftValue(e.target.value)}
                                />
                                <button
                                  type="button"
                                  className="primary"
                                  disabled={isBusy || isDone || !modifyDraftValue.trim()}
                                  onClick={() => {
                                    if (ap.operation_type === "update_track_language") {
                                      onResumeApproval(runObj, "modify", { modifiedLanguage: modifyDraftValue.trim() });
                                    } else {
                                      onResumeApproval(runObj, "modify", {
                                        modifiedMoods: modifyDraftValue.split(",").map((s) => s.trim()).filter(Boolean),
                                      });
                                    }
                                    setModifyingApprovalRunId(null);
                                  }}
                                >
                                  Apply Modified
                                </button>
                              </div>
                            )}

                            <div className="button-row" style={{ marginTop: 8 }}>
                              <button
                                type="button"
                                className="primary"
                                disabled={isBusy || isDone}
                                onClick={() => onResumeApproval(runObj, "approve")}
                              >
                                <Check size={13} />
                                <span>{isBusy ? "Applying..." : "Approve"}</span>
                              </button>
                              {(ap.operation_type === "update_track_mood" || ap.operation_type === "update_track_language") && (
                                <button
                                  type="button"
                                  disabled={isBusy || isDone}
                                  onClick={() => {
                                    setModifyingApprovalRunId(res.run_id);
                                    setModifyDraftValue(
                                      ap.operation_type === "update_track_language"
                                        ? ap.language || ""
                                        : (ap.moods || []).join(", ")
                                    );
                                  }}
                                >
                                  Modify
                                </button>
                              )}
                              <button
                                type="button"
                                disabled={isBusy || isDone}
                                onClick={() => onResumeApproval(runObj, "reject")}
                              >
                                Reject
                              </button>
                            </div>
                          </>
                        );
                      })()}
                    </div>
                  )}

                  {res && res.online_candidates && res.online_candidates.length > 0 && (
                    <div
                      style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: 6,
                        marginTop: 10,
                      }}
                      data-testid="assistant-online-candidates"
                    >
                      {res.online_candidates.map((cand, idx) => (
                        <div key={`${cand.mbid || cand.title}-${idx}`} className="list-item">
                          <div style={{ display: "flex", gap: 10, alignItems: "center", minWidth: 0 }}>
                            {cand.artwork_url && (
                              <img
                                src={cand.artwork_url}
                                alt={`${cand.title} cover`}
                                style={{ width: 40, height: 40, borderRadius: 4, objectFit: "cover" }}
                              />
                            )}
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontWeight: 500 }}>
                                {idx + 1}. {cand.title}
                              </div>
                              <div className="muted">
                                {cand.artist}
                                {cand.album ? ` • ${cand.album}` : ""}
                                {cand.duration_sec ? ` • ${formatDuration(cand.duration_sec)}` : ""}
                                {cand.mbid ? ` • ID: ${cand.mbid.slice(0, 8)}` : ""}
                              </div>
                              <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                                <span className="status-pill" style={{ fontSize: 10, padding: "1px 6px" }}>
                                  Source: {cand.source}
                                </span>
                                <span
                                  className={`status-pill ${cand.local_track_id ? "ready" : ""}`}
                                  style={{ fontSize: 10, padding: "1px 6px" }}
                                >
                                  {cand.local_track_id ? "Local Playable" : "Online Metadata Only"}
                                </span>
                                <span className="status-pill" style={{ fontSize: 10, padding: "1px 6px" }}>
                                  {cand.authorized_download_url ? "Authorized Download Available" : "No Direct Download"}
                                </span>
                              </div>
                            </div>
                          </div>
                          <div className="button-row" style={{ flexWrap: "wrap" }}>
                            {cand.local_track_id && (
                              <button
                                type="button"
                                onClick={() => {
                                  const localItem: TrackItem = {
                                    track_id: cand.local_track_id!,
                                    library_id: 0,
                                    rel_path: "",
                                    title: cand.title,
                                    artist: cand.artist,
                                    album: cand.album || "",
                                    duration_sec: cand.duration_sec || 0,
                                    fmt: "",
                                    file_size: 0,
                                    mtime_ns: 0,
                                  };
                                  onPlayTrack(localItem, [localItem]);
                                }}
                              >
                                <Play size={13} />
                                <span>Play Local</span>
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => onSubmit(`Select ${cand.title} by ${cand.artist}`)}
                            >
                              Select
                            </button>
                          </div>
                        </div>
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
                                {typeof track.score === "number" && track.score > 0
                                  ? ` • Relevance ${track.score.toFixed(2)}`
                                  : ""}
                                {typeof track.confidence === "number" && track.confidence > 0
                                  ? ` • Class. conf. ${Math.round(track.confidence * 100)}%`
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
        {voiceNote && (
          <div className="banner" style={{ margin: 0 }} role="status">
            {voiceNote}
          </div>
        )}

        {showBulkPanel && (
          <div className="banner" style={{ display: "flex", flexDirection: "column", gap: 8 }} data-testid="bulk-input-panel">
            <strong>Bulk Song Requests (Song Title - Artist Name, one per line)</strong>
            <textarea
              rows={4}
              aria-label="Bulk song requests"
              placeholder={"Munbe Vaa - A. R. Rahman\n505 - Arctic Monkeys"}
              value={bulkText}
              onChange={(e) => setBulkText(e.target.value)}
            />
            <div className="button-row">
              <button
                type="button"
                className="primary"
                onClick={() => void handleBulkSubmit(bulkText, "bulk_text")}
              >
                Process Bulk Batch
              </button>
              <button type="button" onClick={() => setShowBulkPanel(false)}>
                Close
              </button>
            </div>
            {bulkBatch && Array.isArray(bulkBatch.items) && (
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {(bulkBatch.items as Array<Record<string, unknown>>).map((bi) => (
                  <div key={String(bi.item_id)} className="list-item">
                    <span>
                      {String(bi.title)} {bi.artist ? `— ${String(bi.artist)}` : ""}
                    </span>
                    <span className="status-pill">{String(bi.status)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        <div className="filters-row" style={{ padding: 0, borderBottom: "none", flexWrap: "wrap" }}>
          <input
            type="file"
            ref={fileInputRef}
            accept=".txt,.csv"
            style={{ display: "none" }}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              const isCsv = file.name.toLowerCase().endsWith(".csv");
              void file.text().then((txt) => {
                setShowBulkPanel(true);
                setBulkText(txt);
                return handleBulkSubmit(txt, isCsv ? "csv_import" : "txt_import");
              });
              e.target.value = "";
            }}
          />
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
          <select
            aria-label="Voice language"
            value={voiceLang}
            onChange={(e) => setVoiceLang(e.target.value)}
            style={{ maxWidth: 140 }}
          >
            <option value="auto">Auto (EN/TA)</option>
            <option value="en">English</option>
            <option value="ta">Tamil</option>
          </select>
          {!recording ? (
            <button type="button" title="Start voice recording" aria-label="Voice input" onClick={() => void startVoiceRecording()}>
              <Mic size={14} />
            </button>
          ) : (
            <>
              <button type="button" className="primary" onClick={() => stopVoiceRecording(false)}>
                Stop Rec
              </button>
              <button type="button" onClick={() => stopVoiceRecording(true)}>
                Cancel Rec
              </button>
            </>
          )}
          <button type="button" title="Attach TXT/CSV" aria-label="Attach bulk file" onClick={() => fileInputRef.current?.click()}>
            <FileText size={14} />
          </button>
          <button type="button" title="Bulk song requests" aria-label="Bulk input" onClick={() => setShowBulkPanel((v) => !v)}>
            <ListChecks size={14} />
          </button>
          <button
            className="ai-btn"
            disabled={!backendReady || !command.trim() || submitting}
            onClick={() => onSubmit()}
          >
            {submitting ? "Running..." : "Send"}
          </button>
          {submitting && onStop && (
            <button type="button" onClick={onStop}>
              <Square size={13} />
              <span>Stop</span>
            </button>
          )}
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
