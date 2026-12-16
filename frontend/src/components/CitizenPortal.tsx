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
import { t, type UiLang } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CardSkeleton, ToastBanner, type ToastMessage } from "@/components/ui/toast";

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

interface CitizenPortalProps {
  lang: UiLang;
}

const CONSENT_PATTERNS: RegExp[] = [
  /^(?:yes|yeah|yep|ok|okay|sure|fine|agreed?|i agree|confirm(?:ed)?|submit|proceed|go ahead)\b/i,
  /\b(?:submit|confirm)\s+(?:this|it|the\s+(?:request|complaint|grievance|draft)|now|please)\b/i,
  /^(?:हां|हाँ|जी\s*हां|जी\s*हाँ|ठीक\s*है|मैं\s*सहमत|मैं\s*सहमति|पुष्टि|दर्ज\s*करें|सबमिट\s*करें)/,
  /(?:सबमिट\s*करें|दर्ज\s*करें|शिकायत\s*दर्ज)/,
  /^(?:होय|हो|हा|हाँ|मान्य|मी\s*सहमत|मी\s*संमती|पुष्टी|नोंदवा|सबमिट)/,
  /(?:सबमिट\s*करा|नोंदवा|तक्रार\s*नोंदवा|रिक्वेस्ट\s*ला\s*सबमिट|अर्ज\s*सबमिट)/,
];

function isConsentPhrase(text: string): boolean {
  const cleaned = text.trim().replace(/[.!?,।]+$/g, "").trim();
  if (!cleaned || cleaned.length > 80) return false;
  return CONSENT_PATTERNS.some((re) => re.test(cleaned));
}

export function CitizenPortal({ lang }: CitizenPortalProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    { role: "assistant", content: t(lang, "welcomeGreeting") },
  ]);
  const [input, setInput] = useState("");
  const [speechLang, setSpeechLang] = useState<SpeechLang>(
    lang === "mr" ? "mr-IN" : lang === "hi" ? "hi-IN" : "en-IN"
  );
  const [listening, setListening] = useState(false);
  const [sending, setSending] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [draft, setDraft] = useState<IntakeDraft | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const [lastFailedMessages, setLastFailedMessages] = useState<ChatMessage[] | null>(null);

  const [sseEvents, setSseEvents] = useState<AgentEvent[]>([]);
  const [activeCode, setActiveCode] = useState<string | null>(null);
  const [grievances, setGrievances] = useState<GrievanceItem[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [disputeTarget, setDisputeTarget] = useState<string | null>(null);
  const [disputeReason, setDisputeReason] = useState("");
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastMessage | null>(null);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);

  useEffect(() => {
    setSpeechLang(lang === "mr" ? "mr-IN" : lang === "hi" ? "hi-IN" : "en-IN");
    setMessages((prev) =>
      prev.length === 1 && prev[0].role === "assistant"
        ? [{ role: "assistant", content: t(lang, "welcomeGreeting") }]
        : prev
    );
  }, [lang]);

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

  async function sendConversationToIntake(nextMessages: ChatMessage[]) {
    setChatError(null);
    setLastFailedMessages(null);
    setSending(true);
    try {
      const res = await api.intakeTurn(nextMessages.filter((m, idx) => !(idx === 0 && m.role === "assistant")));
      setDraft(res.draft);
      setMessages((prev) => [...prev, { role: "assistant", content: res.draft.reply }]);
    } catch {
      const friendly = t(lang, "assistantBusy");
      setChatError(friendly);
      setLastFailedMessages(nextMessages);
      setToast({ kind: "error", text: friendly });
    } finally {
      setSending(false);
    }
  }

  async function handleSendTurn(e: React.FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || sending) return;

    const nextMessages: ChatMessage[] = [...messages, { role: "user", content: text }];
    setMessages(nextMessages);
    setInput("");

    // If a draft is already displayed and citizen types a consent phrase, point to the Confirm button without calling LLM again
    if (draft && isConsentPhrase(text)) {
      setChatError(null);
      setLastFailedMessages(null);
      setMessages((prev) => [...prev, { role: "assistant", content: t(lang, "consentPointToConfirm") }]);
      return;
    }

    await sendConversationToIntake(nextMessages);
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
      const msg = `Submitted ${code} — status: ${created.grievance.status} (${created.grievance.review_status_label})`;
      setActionMsg(msg);
      setToast({ kind: "success", text: msg });
      subscribeToSse(code);
      setDraft(null);
      setMessages([{ role: "assistant", content: t(lang, "welcomeGreeting") }]);
      await refreshMyGrievances();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Submission failed";
      setChatError(msg);
      setToast({ kind: "error", text: msg });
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
    <div className="grid min-w-0 gap-5 lg:grid-cols-12">
      {/* Left: Conversational Intake Chat */}
      <div className="min-w-0 space-y-4 lg:col-span-7">
        <Card>
          <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-3">
            <div className="min-w-0">
              <CardTitle className="text-lg">{t(lang, "assistantTitle")}</CardTitle>
              <p className="text-xs text-muted-foreground">{t(lang, "assistantSubtitle")}</p>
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
            <div className="max-h-72 space-y-3 overflow-y-auto rounded-lg border border-border bg-muted/30 p-3">
              {messages.map((m, i) => (
                <motion.div
                  key={i}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-[88%] break-words rounded-2xl px-3.5 py-2 text-sm ${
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
                  {t(lang, "analyzing")}
                </div>
              )}
            </div>

            {chatError && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
                <span>{chatError}</span>
                {lastFailedMessages && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={sending}
                    onClick={() => sendConversationToIntake(lastFailedMessages)}
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    {t(lang, "retryMessage")}
                  </Button>
                )}
              </div>
            )}

            <form onSubmit={handleSendTurn} className="flex min-w-0 gap-2">
              <Button
                type="button"
                variant={listening ? "default" : "outline"}
                size="default"
                onClick={toggleVoiceInput}
                title="Voice input"
                className="shrink-0 px-3"
              >
                {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
              </Button>
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={t(lang, "inputPlaceholder")}
                className="min-w-0 flex-1 rounded-md border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
              />
              <Button
                type="submit"
                disabled={sending || !input.trim()}
                className="shrink-0"
                aria-label={t(lang, "send")}
                title={t(lang, "send")}
              >
                <Send className="h-4 w-4" />
                <span className="hidden sm:inline">{t(lang, "send")}</span>
              </Button>
            </form>
          </CardContent>
        </Card>

        {/* Live Structured Draft Confirmation Card */}
        {draft && (
          <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}>
            <Card className="border-primary/40">
              <CardHeader className="pb-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <Sparkles className="h-4 w-4 text-primary" />
                    {t(lang, "draftTitle")}
                  </CardTitle>
                  <Badge variant={draft.ready_for_confirmation ? "success" : "warning"}>
                    {draft.ready_for_confirmation ? t(lang, "readyConfirm") : t(lang, "detailsNeeded")}
                  </Badge>
                </div>
              </CardHeader>
              <CardContent className="space-y-3 text-sm">
                <div className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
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
                <p className="break-words rounded bg-muted/50 p-2 text-xs text-muted-foreground">
                  {draft.description}
                </p>
                {draft.missing_details.length > 0 && (
                  <p className="text-xs text-amber-700">
                    Missing details: {draft.missing_details.join(", ")}
                  </p>
                )}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <span className="text-[11px] text-muted-foreground">
                    AI fields are estimates. Explicit confirmation is required to submit.
                  </span>
                  <Button size="sm" onClick={handleConfirmSubmit} disabled={submitting}>
                    {submitting ? t(lang, "submitting") : t(lang, "confirmSubmit")}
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
              <CardTitle className="text-base">
                {t(lang, "livePipeline")} ({activeCode})
              </CardTitle>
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
                    <div className="min-w-0 break-words">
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
      <div className="min-w-0 space-y-4 lg:col-span-5">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <CardTitle className="text-lg">{t(lang, "myGrievances")}</CardTitle>
            <Button variant="outline" size="sm" onClick={refreshMyGrievances} disabled={loadingList}>
              <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? "animate-spin" : ""}`} />
              {t(lang, "refresh")}
            </Button>
          </CardHeader>
          <CardContent className="space-y-3">
            {actionMsg && (
              <div className="break-words rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
                {actionMsg}
              </div>
            )}
            {loadingList && grievances.length === 0 ? (
              <CardSkeleton rows={3} />
            ) : grievances.length === 0 ? (
              <div className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
                {t(lang, "noGrievances")}
              </div>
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
                  <p className="break-words text-foreground">{g.complaint_text}</p>
                  <div className="flex flex-wrap gap-2 text-[11px] text-muted-foreground">
                    <span>Taluka: {g.broad_location_taluka || "N/A"}</span>
                    <span>Priority: {g.priority}</span>
                    {g.incident_code && <span>Incident: {g.incident_code}</span>}
                  </div>
                  {g.sensitive && (
                    <div className="flex items-center gap-1.5 rounded bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                      <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                      {t(lang, "sensitiveNotice")}
                    </div>
                  )}
                  {(g.resolution_text || g.draft_resolution) && (
                    <div className="whitespace-pre-line break-words rounded bg-muted/50 p-2 text-[11px] text-foreground">
                      {g.resolution_text || g.draft_resolution}
                    </div>
                  )}
                  {(g.status === "RESOLUTION_SUBMITTED" || g.status === "RESOLVED") && (
                    <div className="space-y-2 pt-1">
                      <div className="flex flex-wrap gap-2">
                        <Button size="sm" onClick={() => handleConfirmResolution(g.grievance_code)}>
                          {t(lang, "confirmResolution")}
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() =>
                            setDisputeTarget(disputeTarget === g.grievance_code ? null : g.grievance_code)
                          }
                        >
                          <AlertTriangle className="h-3.5 w-3.5" />
                          {t(lang, "disputeReopen")}
                        </Button>
                      </div>
                      {disputeTarget === g.grievance_code && (
                        <div className="flex flex-wrap gap-2">
                          <input
                            type="text"
                            value={disputeReason}
                            onChange={(e) => setDisputeReason(e.target.value)}
                            placeholder="Why is this unresolved?"
                            className="min-w-0 flex-1 rounded border border-input bg-background px-2 py-1 text-xs"
                          />
                          <Button size="sm" variant="secondary" onClick={() => handleDisputeSubmit(g.grievance_code)}>
                            {t(lang, "submitDispute")}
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
      <ToastBanner toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
