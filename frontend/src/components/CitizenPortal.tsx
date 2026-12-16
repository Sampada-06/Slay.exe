import { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Mic,
  MicOff,
  RefreshCw,
  Send,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import {
  api,
  type AgentEvent,
  type ChatMessage,
  type GrievanceItem,
  type IntakeDraft,
} from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

type SpeechLang = "en-IN" | "hi-IN" | "mr-IN";

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
  onend: (() => void) | null;
}

export function CitizenPortal() {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      role: "assistant",
      content:
        "Namaste! Describe your grievance in English, हिंदी, or मराठी (type or tap the mic). I will prepare a structured draft for your confirmation before submission.",
    },
  ]);
  const [input, setInput] = useState("");
  const [speechLang, setSpeechLang] = useState<SpeechLang>("mr-IN");
  const [listening, setListening] = useState(false);
  const [sending, setSending] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [draft, setDraft] = useState<IntakeDraft | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);

  const [sseEvents, setSseEvents] = useState<AgentEvent[]>([]);
  const [activeCode, setActiveCode] = useState<string | null>(null);
  const [grievances, setGrievances] = useState<GrievanceItem[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [disputeTarget, setDisputeTarget] = useState<string | null>(null);
  const [disputeReason, setDisputeReason] = useState("");
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);

  async function refreshMyGrievances() {
    setLoadingList(true);
    try {
      const items = await api.listGrievances({ mine: true });
      setGrievances(items);
    } catch {
      // ignore transient errors
    } finally {
      setLoadingList(false);
    }
  }

  useEffect(() => {
    refreshMyGrievances();
    return () => {
      eventSourceRef.current?.close();
      recognitionRef.current?.stop();
    };
  }, []);

  function toggleVoiceInput() {
    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) {
      setChatError("Voice input is not supported in this browser. Try Chrome or Edge.");
      return;
    }
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    setChatError(null);
    const rec = new SpeechRec();
    rec.lang = speechLang;
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (ev) => {
      const transcript = ev.results[0]?.[0]?.transcript || "";
      setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
    };
    rec.onerror = (ev) => {
      setChatError(`Voice error: ${ev.error}`);
      setListening(false);
    };
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  }

  async function handleSendTurn(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || sending) return;

    const nextMessages: ChatMessage[] = [...messages, { role: "user", content: text }];
    setMessages(nextMessages);
    setInput("");
    setChatError(null);
    setSending(true);
    try {
      const res = await api.intakeTurn(nextMessages.filter((m, idx) => !(idx === 0 && m.role === "assistant")));
      setDraft(res.draft);
      setMessages((prev) => [...prev, { role: "assistant", content: res.draft.reply }]);
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Failed to reach Intake agent");
    } finally {
      setSending(false);
    }
  }

  function subscribeToSse(code: string) {
    eventSourceRef.current?.close();
    setSseEvents([]);
    setActiveCode(code);
    const es = new EventSource(`/api/grievances/${encodeURIComponent(code)}/events`);
    const handler = (ev: MessageEvent) => {
      try {
        const parsed = JSON.parse(ev.data) as AgentEvent;
        setSseEvents((prev) => [...prev, parsed]);
        if (parsed.event === "pipeline_finished" || parsed.event === "pipeline_failed") {
          es.close();
          refreshMyGrievances();
        }
      } catch {
        // ignore malformed chunk
      }
    };
    ["pipeline_started", "agent_started", "agent_finished", "pipeline_finished", "pipeline_failed"].forEach(
      (evt) => es.addEventListener(evt, handler)
    );
    es.onerror = () => {
      es.close();
    };
    eventSourceRef.current = es;
  }

  async function handleConfirmSubmit() {
    if (!draft || submitting) return;
    setSubmitting(true);
    setChatError(null);
    setActionMsg(null);
    try {
      const userComplaint = messages
        .filter((m) => m.role === "user")
        .map((m) => m.content)
        .join(" ");
      const created = await api.createGrievance({
        complaint_text: userComplaint || draft.description,
        language: draft.language,
        category_id: draft.category_id,
        broad_location_taluka: draft.broad_location_taluka,
        broad_location_locality: draft.broad_location_locality,
        urgency: draft.urgency,
        affected_population: draft.affected_population,
        sentiment: draft.sentiment,
        ai_summary: draft.description,
        confidence: draft.confidence,
        confirmed: true,
        run_async: false,
      });
      const code = created.grievance.grievance_code;
      setActionMsg(`Submitted ${code} — status: ${created.grievance.status} (${created.grievance.review_status_label})`);
      subscribeToSse(code);
      setDraft(null);
      await refreshMyGrievances();
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Submission failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleConfirmResolution(code: string) {
    setActionMsg(null);
    try {
      const res = await api.confirmResolution(code);
      setActionMsg(`${code} confirmed and moved to ${res.grievance.status}.`);
      await refreshMyGrievances();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Could not confirm");
    }
  }

  async function handleDisputeSubmit(code: string) {
    if (!disputeReason.trim()) return;
    setActionMsg(null);
    try {
      const res = await api.disputeResolution(code, disputeReason.trim());
      setActionMsg(`${code} disputed and automatically ${res.grievance.status} for human review.`);
      setDisputeTarget(null);
      setDisputeReason("");
      await refreshMyGrievances();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : "Could not dispute");
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      {/* Left: Conversational Intake Chat */}
      <div className="space-y-4 lg:col-span-7">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <div>
              <CardTitle className="text-lg">Citizen Grievance Assistant</CardTitle>
              <p className="text-xs text-muted-foreground">
                Speak or type in English, हिंदी, or मराठी. Nothing is submitted until you confirm.
              </p>
            </div>
            <select
              value={speechLang}
              onChange={(e) => setSpeechLang(e.target.value as SpeechLang)}
              aria-label="Voice language"
              className="rounded-md border border-input bg-background px-2 py-1 text-xs"
            >
              <option value="mr-IN">मराठी (Voice)</option>
              <option value="hi-IN">हिंदी (Voice)</option>
              <option value="en-IN">English (Voice)</option>
            </select>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="max-h-80 space-y-3 overflow-y-auto rounded-lg border border-border bg-muted/30 p-3">
              {messages.map((m, i) => (
                <motion.div
                  key={i}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-sm ${
                      m.role === "user"
                        ? "bg-primary text-primary-foreground"
                        : "border border-border bg-card text-foreground"
                    }`}
                  >
                    {m.content}
                  </div>
                </motion.div>
              ))}
              {sending && (
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Intake agent analyzing your message...
                </div>
              )}
            </div>

            {chatError && (
              <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                {chatError}
              </div>
            )}

            <form onSubmit={handleSendTurn} className="flex gap-2">
              <Button
                type="button"
                variant={listening ? "default" : "outline"}
                size="default"
                onClick={toggleVoiceInput}
                title="Voice input"
              >
                {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
              </Button>
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Describe your complaint and taluka/locality..."
                className="flex-1 rounded-md border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              />
              <Button type="submit" disabled={sending || !input.trim()}>
                <Send className="h-4 w-4" />
                Send
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* Live Structured Draft Confirmation Card */}
        {draft && (
          <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}>
            <Card className="border-primary/40">
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <Sparkles className="h-4 w-4 text-primary" />
                    Structured Draft (AI Estimate)
                  </CardTitle>
                  <Badge variant={draft.ready_for_confirmation ? "success" : "warning"}>
                    {draft.ready_for_confirmation ? "Ready for confirmation" : "Details needed"}
                  </Badge>
                </div>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div>
                    <span className="text-muted-foreground">Category:</span>{" "}
                    <span className="font-medium">
                      {draft.category_id ? `${draft.category_id} — ${draft.subcategory}` : "Unmatched (Human Review)"}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Taluka:</span>{" "}
                    <span className="font-medium">{draft.broad_location_taluka || "Not provided"}</span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Urgency / Sentiment:</span>{" "}
                    <span className="font-medium">
                      {draft.urgency} / {draft.sentiment}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">AI Confidence (Estimate):</span>{" "}
                    <span className="font-medium">{Math.round(draft.confidence * 100)}%</span>
                  </div>
                </div>
                <p className="rounded bg-muted/50 p-2 text-xs text-muted-foreground">{draft.description}</p>
                {draft.missing_details.length > 0 && (
                  <p className="text-xs text-amber-700">
                    Missing details: {draft.missing_details.join(", ")}
                  </p>
                )}
                <div className="flex items-center justify-between pt-1">
                  <span className="text-[11px] text-muted-foreground">
                    AI fields are estimates. Explicit confirmation is required to submit.
                  </span>
                  <Button size="sm" onClick={handleConfirmSubmit} disabled={submitting}>
                    {submitting ? "Submitting..." : "Confirm & Submit Grievance"}
                  </Button>
                </div>
              </CardContent>
            </Card>
          </motion.div>
        )}

        {/* Live SSE Agent Timeline */}
        {activeCode && sseEvents.length > 0 && (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-base">Live Agent Pipeline ({activeCode})</CardTitle>
            </CardHeader>
            <CardContent className="space-y-1.5 text-xs">
              {sseEvents
                .filter((e) => e.event === "agent_finished" || e.event === "pipeline_finished")
                .map((ev, idx) => (
                  <motion.div
                    key={idx}
                    initial={{ opacity: 0, x: -6 }}
                    animate={{ opacity: 1, x: 0 }}
                    className="flex items-start gap-2 rounded border border-border bg-muted/20 px-2.5 py-1.5"
                  >
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                    <div>
                      <span className="font-semibold uppercase text-foreground">{ev.agent}: </span>
                      <span className="text-muted-foreground">{ev.message}</span>
                    </div>
                  </motion.div>
                ))}
            </CardContent>
          </Card>
        )}
      </div>

      {/* Right: My Grievances Tracker */}
      <div className="space-y-4 lg:col-span-5">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <CardTitle className="text-lg">My Grievances</CardTitle>
            <Button variant="outline" size="sm" onClick={refreshMyGrievances} disabled={loadingList}>
              <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? "animate-spin" : ""}`} />
              Refresh
            </Button>
          </CardHeader>
          <CardContent className="space-y-3">
            {actionMsg && (
              <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                {actionMsg}
              </div>
            )}
            {grievances.length === 0 ? (
              <p className="text-sm text-muted-foreground">No grievances submitted yet.</p>
            ) : (
              grievances.map((g) => (
                <div key={g.grievance_code} className="space-y-2 rounded-lg border border-border p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="font-mono font-semibold">{g.grievance_code}</span>
                    <div className="flex flex-wrap gap-1">
                      <Badge variant={g.sensitive ? "destructive" : "default"}>{g.status}</Badge>
                      <Badge variant={g.awaiting_human_review ? "warning" : "secondary"}>
                        {g.review_status_label}
                      </Badge>
                    </div>
                  </div>
                  <p className="text-foreground">{g.complaint_text}</p>
                  <div className="flex flex-wrap gap-2 text-[11px] text-muted-foreground">
                    <span>Taluka: {g.broad_location_taluka || "N/A"}</span>
                    <span>Priority: {g.priority}</span>
                    {g.incident_code && <span>Incident: {g.incident_code}</span>}
                  </div>
                  {g.sensitive && (
                    <div className="flex items-center gap-1.5 rounded bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                      <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                      Sensitive / Identity-Hiding — kept in mandatory human review.
                    </div>
                  )}
                  {g.draft_resolution && (
                    <div className="whitespace-pre-line rounded bg-muted/50 p-2 text-[11px] text-foreground">
                      {g.draft_resolution}
                    </div>
                  )}
                  {g.status === "RESOLUTION_SUBMITTED" && (
                    <div className="space-y-2 pt-1">
                      <div className="flex gap-2">
                        <Button size="sm" onClick={() => handleConfirmResolution(g.grievance_code)}>
                          Confirm Resolution
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            setDisputeTarget(disputeTarget === g.grievance_code ? null : g.grievance_code)
                          }
                        >
                          <AlertTriangle className="h-3.5 w-3.5" />
                          Dispute &amp; Reopen
                        </Button>
                      </div>
                      {disputeTarget === g.grievance_code && (
                        <div className="flex gap-2">
                          <input
                            type="text"
                            value={disputeReason}
                            onChange={(e) => setDisputeReason(e.target.value)}
                            placeholder="Why is this unresolved?"
                            className="flex-1 rounded border border-input bg-background px-2 py-1 text-xs"
                          />
                          <Button size="sm" variant="secondary" onClick={() => handleDisputeSubmit(g.grievance_code)}>
                            Submit Dispute
                          </Button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
