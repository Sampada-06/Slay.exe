import { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  Bot,
  Camera,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  Database,
  FileText,
  Gauge,
  GitBranch,
  Inbox,
  Layers,
  Loader2,
  MessageSquareText,
  Mic,
  MicOff,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Volume2,
  VolumeX,
  X,
  Zap,
} from "lucide-react";
import {
  api,
  apiUrl,
  type AgentEvent,
  type ChatMessage,
  type GrievanceItem,
  type IntakeDraft,
} from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { Badge, statusBadgeVariant } from "@/components/ui/badge";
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
  userEmail?: string | null;
}

const QUICK_SUGGESTIONS = [
  "Pothole on road",
  "No water supply",
  "Garbage not collected",
];

// Ground-truth preview matching data/raw/grievance_category_master.csv
const CATEGORY_TO_DEPT: Record<string, string> = {
  C001: "Public Works Department (D001)",
  C002: "Public Works Department (D001)",
  C003: "Water Supply Department (D002)",
  C004: "Water Supply Department (D002)",
  C005: "Water Supply Department (D002)",
  C006: "Sanitation Department (D003)",
  C007: "Sanitation Department (D003)",
  C008: "Sanitation Department (D003)",
  C009: "Electricity Distribution Department (D005)",
  C010: "Electricity Distribution Department (D005)",
  C011: "Public Health Department (D004)",
  C012: "Public Health Department (D004)",
  C013: "Revenue Department (D006)",
  C014: "Revenue Department (D006)",
  C015: "Rural Development Department (D007)",
  C016: "Municipal Administration (D008)",
  C017: "District Women Support Cell (D017)",
  C018: "District Child Protection Unit (D018)",
  C019: "Social Justice Department (D010)",
  C020: "Education Department (D011)",
  C021: "Transport Department (D012)",
  C022: "Agriculture Department (D013)",
  C023: "Agriculture Department (D013)",
  C024: "Animal Husbandry Department (D014)",
  C025: "Food and Civil Supplies Department (D015)",
  C026: "Police / Public Safety Liaison (D016)",
  C027: "Disaster Management Cell (D019)",
  C028: "District Grievance Coordination Cell (D020)",
  C029: "District Grievance Coordination Cell (D020)",
  C030: "Public Health Department (D004)",
};

const PIPELINE_STEPS = [
  { key: "guardrails", label: "Security Guardrails", icon: ShieldAlert },
  { key: "intake", label: "Intake", icon: MessageSquareText },
  { key: "rag", label: "Memory / RAG", icon: Database },
  { key: "duplicate", label: "Duplicate check", icon: Layers },
  { key: "policy", label: "Policy gate", icon: ShieldCheck },
  { key: "routing", label: "Routing", icon: GitBranch },
  { key: "predictive", label: "Risk", icon: Gauge },
  { key: "action", label: "Action", icon: Zap },
] as const;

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

function timelineStageIndex(status: string): number {
  if (status === "SUBMITTED") return 0;
  if (["VALIDATION_PENDING", "ASSIGNED", "IN_PROGRESS", "ESCALATED", "DISPUTED", "REOPENED"].includes(status)) return 1;
  if (status === "RESOLUTION_SUBMITTED") return 2;
  if (status === "RESOLVED" || status === "CLOSED") return 3;
  return 0;
}

function formatCardDate(iso: string | null): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  } catch {
    return "";
  }
}

function citizenStatusChip(g: GrievanceItem): {
  label: string;
  variant: ReturnType<typeof statusBadgeVariant>;
  isSensitive?: boolean;
} {
  if ((g.sensitive || g.identity_hiding) && g.status !== "RESOLVED" && g.status !== "CLOSED") {
    return { label: "Awaiting human review", variant: "destructive", isSensitive: true };
  }
  switch (g.status) {
    case "RESOLUTION_SUBMITTED":
      return { label: "Ready to confirm", variant: "warning" };
    case "RESOLVED":
      return { label: "Resolved", variant: "success" };
    case "CLOSED":
      return { label: "Completed", variant: "success" };
    case "ESCALATED":
      return { label: "Escalated for review", variant: "destructive" };
    case "REOPENED":
    case "DISPUTED":
      return { label: "Reopened", variant: "purple" };
    case "ASSIGNED":
    case "IN_PROGRESS":
      return { label: "In progress", variant: "info" };
    default:
      return { label: "Submitted", variant: "neutral" };
  }
}

function friendlyStatusLine(g: GrievanceItem): string {
  const dept = g.department_name || "the assigned department";
  if ((g.sensitive || g.identity_hiding) && g.status !== "RESOLVED" && g.status !== "CLOSED") {
    return "Your confidential complaint is kept for human review by a senior officer.";
  }
  if (g.status === "RESOLUTION_SUBMITTED") {
    return `We've logged your complaint and sent it to ${dept}. A field visit is pending.`;
  }
  if (g.status === "RESOLVED") {
    return `${dept} marked this resolved. Please confirm if the issue is fixed.`;
  }
  if (g.status === "CLOSED") {
    return `Completed and closed with ${dept}.`;
  }
  if (g.status === "REOPENED" || g.status === "DISPUTED") {
    return `Reopened for officer review at ${dept}.`;
  }
  return `We've logged your complaint and sent it to ${dept}.`;
}

export function CitizenPortal({ lang, userEmail }: CitizenPortalProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    { role: "assistant", content: t(lang, "welcomeGreeting") },
  ]);
  const [input, setInput] = useState("");
  const [speechLang, setSpeechLang] = useState<SpeechLang>(
    lang === "mr" ? "mr-IN" : lang === "hi" ? "hi-IN" : "en-IN"
  );
  const [speakingIdx, setSpeakingIdx] = useState<number | null>(null);
  const [beforePhoto, setBeforePhoto] = useState<{ name: string; dataUrl: string } | null>(null);
  const [citizenEmail, setCitizenEmail] = useState<string>(() => {
    if (userEmail) return userEmail;
    try {
      return localStorage.getItem("complain_solver_citizen_email") || "";
    } catch {
      return "";
    }
  });

  useEffect(() => {
    if (userEmail && !citizenEmail) {
      setCitizenEmail(userEmail);
    }
  }, [userEmail]);
  const [photoPromptDismissed, setPhotoPromptDismissed] = useState(false);
  const [cardPhotos, setCardPhotos] = useState<Record<string, { filename: string; data_url: string } | null>>({});
  const photoInputRef = useRef<HTMLInputElement | null>(null);

  function handleSelectBeforePhoto(file: File | null) {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setToast({ kind: "error", text: "Please choose an image file (JPG, PNG, or WEBP)." });
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const rawUrl = String(reader.result || "");
      // Gently compress/resize large phone photos so submit & Vercel proxy stay super fast
      const img = new Image();
      img.onload = () => {
        const maxW = 1024;
        const scale = img.width > maxW ? maxW / img.width : 1;
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(img.width * scale));
        canvas.height = Math.max(1, Math.round(img.height * scale));
        const ctx = canvas.getContext("2d");
        if (ctx) {
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          const compressed = canvas.toDataURL("image/jpeg", 0.78);
          setBeforePhoto({ name: file.name.replace(/\.[^.]+$/, ".jpg"), dataUrl: compressed });
        } else {
          setBeforePhoto({ name: file.name, dataUrl: rawUrl });
        }
        setPhotoPromptDismissed(true);
        setToast({ kind: "success", text: `Photo "${file.name}" attached to your complaint draft.` });
      };
      img.onerror = () => {
        setBeforePhoto({ name: file.name, dataUrl: rawUrl });
        setPhotoPromptDismissed(true);
      };
      img.src = rawUrl;
    };
    reader.onerror = () => setToast({ kind: "error", text: "Could not read image file." });
    reader.readAsDataURL(file);
  }

  function handleToggleCard(code: string) {
    const willOpen = !expandedCodes[code];
    toggleExpand(code);
    if (willOpen && !(code in cardPhotos)) {
      api
        .getBeforePhoto(code)
        .then((res) => {
          setCardPhotos((prev) => ({
            ...prev,
            [code]: res.before_photo
              ? { filename: res.before_photo.filename, data_url: res.before_photo.data_url }
              : null,
          }));
        })
        .catch(() => {
          setCardPhotos((prev) => ({ ...prev, [code]: null }));
        });
    }
  }

  function handleNoPhotoClick() {
    setPhotoPromptDismissed(true);
    setMessages((prev) => [
      ...prev,
      { role: "user", content: "No photo" },
      {
        role: "assistant",
        content: "No worries! Photos are completely optional — you can go ahead and confirm your complaint.",
      },
    ]);
  }

  useEffect(() => {
    return () => {
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  function pickBestVoice(voices: SpeechSynthesisVoice[], targetLang: string, hasDevanagari: boolean): SpeechSynthesisVoice | null {
    const low = targetLang.toLowerCase();
    const prefix = low.slice(0, 2);
    // 1. Exact match (e.g. mr-IN, hi-IN, en-IN)
    const exact =
      voices.find((v) => v.lang.toLowerCase() === low && v.name.toLowerCase().includes("google")) ||
      voices.find((v) => v.lang.toLowerCase() === low);
    if (exact) return exact;
    // 2. Same language prefix (e.g. mr, hi, en)
    const sameLang = voices.find((v) => v.lang.toLowerCase().startsWith(prefix));
    if (sameLang) return sameLang;
    // 3. Devanagari fallback: Marathi & Hindi share Devanagari script, so hi-IN reads Marathi cleanly when no mr-IN voice is installed
    if (hasDevanagari) {
      const devanagariFallback =
        voices.find((v) => v.lang.toLowerCase().startsWith("hi")) ||
        voices.find((v) => v.lang.toLowerCase().startsWith("mr"));
      if (devanagariFallback) return devanagariFallback;
    }
    return null;
  }

  function handleSpeakMessage(index: number, text: string) {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      setToast({ kind: "error", text: "Audio playback is not supported in this browser." });
      return;
    }
    const synth = window.speechSynthesis;
    synth.cancel();
    if (speakingIdx === index) {
      setSpeakingIdx(null);
      return;
    }

    const hasDevanagari = /[\u0900-\u097F]/.test(text);
    const desiredLang = hasDevanagari
      ? speechLang === "mr-IN" || lang === "mr"
        ? "mr-IN"
        : "hi-IN"
      : speechLang;

    const speakWithVoices = () => {
      const voices = synth.getVoices();
      const matchedVoice = pickBestVoice(voices, desiredLang, hasDevanagari);
      if (hasDevanagari && !matchedVoice) {
        setSpeakingIdx(null);
        setToast({
          kind: "error",
          text: "No Marathi/Hindi voice is installed in this browser. Try Microsoft Edge (built-in Hindi & Marathi voices) or install a Hindi/Marathi speech pack.",
        });
        return;
      }

      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = matchedVoice ? matchedVoice.lang : desiredLang;
      if (matchedVoice) utter.voice = matchedVoice;
      utter.rate = 0.95;
      utter.onend = () => setSpeakingIdx(null);
      utter.onerror = () => {
        setSpeakingIdx(null);
        setToast({
          kind: "error",
          text: "Could not play audio for this language in the current browser.",
        });
      };
      setSpeakingIdx(index);
      synth.resume();
      synth.speak(utter);
    };

    if (synth.getVoices().length === 0) {
      const onVoices = () => {
        synth.removeEventListener("voiceschanged", onVoices);
        speakWithVoices();
      };
      synth.addEventListener("voiceschanged", onVoices);
      // Safety fallback in case voiceschanged never fires
      setTimeout(() => {
        synth.removeEventListener("voiceschanged", onVoices);
        if (synth.getVoices().length > 0) speakWithVoices();
      }, 600);
      return;
    }

    speakWithVoices();
  }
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
  const [missingFieldDrafts, setMissingFieldDrafts] = useState<Record<string, Record<string, string>>>({});
  const [savedServerDraft, setSavedServerDraft] = useState<{
    id: number;
    messages: ChatMessage[];
    draft: IntakeDraft | null;
    urgency: string;
    reminder_count: number;
  } | null>(null);
  const [pendingOfflinePayload, setPendingOfflinePayload] = useState<Record<string, unknown> | null>(() => {
    try {
      const raw = localStorage.getItem("complain_solver_pending_submission");
      return raw ? (JSON.parse(raw) as Record<string, unknown>) : null;
    } catch {
      return null;
    }
  });
  const [isOffline, setIsOffline] = useState(typeof navigator !== "undefined" ? !navigator.onLine : false);
  const [expandedCodes, setExpandedCodes] = useState<Record<string, boolean>>({});
  const [showCompleted, setShowCompleted] = useState(false);
  const [toast, setToast] = useState<ToastMessage | null>(null);

  async function handleSubmitMissingFields(code: string) {
    const vals = missingFieldDrafts[code] || {};
    if (Object.values(vals).every((v) => !v.trim())) return;
    try {
      await api.submitMissingFields(code, vals);
      setToast({ kind: "success", text: `Updated details on ${code} (same case ID kept).` });
      setMissingFieldDrafts((prev) => {
        const next = { ...prev };
        delete next[code];
        return next;
      });
      await refreshMyGrievances();
    } catch (err) {
      console.error("Missing field submit error:", err);
      setToast({ kind: "error", text: "Could not save additional details. Please try again." });
    }
  }

  function toggleExpand(code: string) {
    setExpandedCodes((prev) => ({ ...prev, [code]: !prev[code] }));
  }

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setSpeechLang(lang === "mr" ? "mr-IN" : lang === "hi" ? "hi-IN" : "en-IN");
    setMessages((prev) =>
      prev.length === 1 && prev[0].role === "assistant"
        ? [{ role: "assistant", content: t(lang, "welcomeGreeting") }]
        : prev
    );
  }, [lang]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function refreshMyGrievances() {
    setLoadingList(true);
    try {
      const items = await api.listGrievances({ mine: true });
      setGrievances(items);
    } catch (err) {
      console.error("Failed to fetch grievances:", err);
    } finally {
      setLoadingList(false);
    }
  }

  async function handleSaveDraftLater() {
    try {
      await api.saveCurrentDraft(messages, draft, draft?.urgency || "MEDIUM");
      setToast({ kind: "success", text: "Draft saved! You can safely close this tab and resume anytime." });
      const res = await api.getCurrentDraft();
      setSavedServerDraft(res.draft);
    } catch (err) {
      console.error("Save draft error:", err);
      setToast({ kind: "error", text: "Could not save draft right now." });
    }
  }

  function handleResumeSavedDraft() {
    if (!savedServerDraft) return;
    if (savedServerDraft.messages?.length) {
      setMessages(savedServerDraft.messages);
    }
    if (savedServerDraft.draft) {
      setDraft(savedServerDraft.draft);
    }
    setToast({ kind: "success", text: "Resumed your saved draft." });
  }

  async function handleDiscardSavedDraft() {
    try {
      await api.discardCurrentDraft();
      setSavedServerDraft(null);
      setToast({ kind: "success", text: "Saved draft discarded." });
    } catch (err) {
      console.error("Discard draft error:", err);
    }
  }

  async function retryPendingOfflineSubmission(payloadOverride?: Record<string, unknown>) {
    const payload = payloadOverride || pendingOfflinePayload;
    if (!payload) return;
    try {
      const created = await api.createGrievance(payload as Parameters<typeof api.createGrievance>[0]);
      localStorage.removeItem("complain_solver_pending_submission");
      setPendingOfflinePayload(null);
      const code = created.grievance.grievance_code;
      setToast({
        kind: "success",
        text: created.idempotent_replay
          ? `Reconnected: already submitted as ${code} (no duplicate created).`
          : `Reconnected and submitted ${code}!`,
      });
      await api.discardCurrentDraft().catch(() => {});
      setSavedServerDraft(null);
      subscribeToSse(code);
      await refreshMyGrievances();
    } catch (err) {
      console.error("Offline retry failed:", err);
      setToast({ kind: "error", text: "Still offline — submission kept safely queued for retry." });
    }
  }

  useEffect(() => {
    refreshMyGrievances();
    api
      .getCurrentDraft()
      .then((res) => setSavedServerDraft(res.draft))
      .catch(() => {});

    const onOnline = () => {
      setIsOffline(false);
      const raw = localStorage.getItem("complain_solver_pending_submission");
      if (raw) {
        try {
          retryPendingOfflineSubmission(JSON.parse(raw) as Record<string, unknown>);
        } catch {
          // ignore corrupt localStorage
        }
      }
    };
    const onOffline = () => setIsOffline(true);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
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
      console.error("SpeechRecognition error:", ev.error);
      setChatError("Voice capture did not succeed. Please try again or type your message.");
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
    } catch (err) {
      console.error("Intake API error:", err);
      const friendly = t(lang, "assistantBusy");
      setChatError(friendly);
      setLastFailedMessages(nextMessages);
      setToast({ kind: "error", text: friendly });
    } finally {
      setSending(false);
    }
  }

  async function submitUserText(rawText: string) {
    const text = rawText.trim();
    if (!text || sending) return;

    const nextMessages: ChatMessage[] = [...messages, { role: "user", content: text }];
    setMessages(nextMessages);
    setInput("");

    if (draft && isConsentPhrase(text)) {
      setChatError(null);
      setLastFailedMessages(null);
      setMessages((prev) => [...prev, { role: "assistant", content: t(lang, "consentPointToConfirm") }]);
      return;
    }

    if (
      draft &&
      !beforePhoto &&
      !photoPromptDismissed &&
      /^(no|nope|nah|nahi|no photo|नाही|नहीं)\b/i.test(text.trim())
    ) {
      setPhotoPromptDismissed(true);
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: "No worries! Photos are completely optional — you can go ahead and confirm your complaint.",
        },
      ]);
      return;
    }

    await sendConversationToIntake(nextMessages);
  }

  async function handleSendTurn(e: React.FormEvent) {
    e.preventDefault();
    await submitUserText(input);
  }

  function subscribeToSse(code: string) {
    eventSourceRef.current?.close();
    setSseEvents([]);
    setActiveCode(code);
    let stopped = false;
    let pollTimer: number | undefined;
    let attempts = 0;

    const finishFromDetail = (g: GrievanceItem) => {
      stopped = true;
      if (pollTimer !== undefined) window.clearTimeout(pollTimer);
      es.close();
      const now = new Date().toISOString();
      const synthetic: AgentEvent[] = [
        { event: "agent_finished", agent: "guardrails", grievance_code: code, timestamp: now, message: g.security_flagged ? "Unauthorized instruction blocked; genuine complaint proceeded." : "Checked input safely." },
        { event: "agent_finished", agent: "intake", grievance_code: code, timestamp: now, message: `Category ${g.category_id || "—"}, Taluka ${g.broad_location_taluka || "missing"}.` },
        { event: "agent_finished", agent: "rag", grievance_code: code, timestamp: now, message: "Completed precedent lookup." },
        { event: "agent_finished", agent: "duplicate", grievance_code: code, timestamp: now, message: g.incident_code ? `Grouped under ${g.incident_code}.` : "Unique complaint." },
        { event: "agent_finished", agent: "policy", grievance_code: code, timestamp: now, message: g.policy_decision || "Reviewed." },
        { event: "agent_finished", agent: "routing", grievance_code: code, timestamp: now, message: g.department_name || g.department_id || "Human triage queue." },
        { event: "agent_finished", agent: "predictive", grievance_code: code, timestamp: now, message: g.breach_risk_score !== null ? `Risk ${Math.round(g.breach_risk_score * 100)}%.` : "Estimated." },
        { event: "agent_finished", agent: "action", grievance_code: code, timestamp: now, message: `Final status: ${g.status}.` },
      ];
      setSseEvents((prev) => {
        const doneKeys = new Set(prev.filter((e) => e.event === "agent_finished").map((e) => e.agent));
        return [...prev, ...synthetic.filter((s) => !doneKeys.has(s.agent))];
      });
      void refreshMyGrievances();
    };

    const pollOnce = () => {
      if (stopped) return;
      attempts += 1;
      api
        .getGrievanceDetail(code)
        .then((res) => {
          if (stopped) return;
          const g = res.grievance;
          if (
            g.ai_status === "COMPLETED" ||
            g.ai_status === "FAILED" ||
            g.status !== "SUBMITTED" ||
            Boolean(g.policy_decision)
          ) {
            finishFromDetail(g);
            return;
          }
          if (attempts < 20) {
            pollTimer = window.setTimeout(pollOnce, 2500);
          }
        })
        .catch(() => {
          if (!stopped && attempts < 20) {
            pollTimer = window.setTimeout(pollOnce, 3000);
          }
        });
    };

    const es = new EventSource(apiUrl(`/api/grievances/${encodeURIComponent(code)}/events`));
    const handler = (ev: MessageEvent) => {
      try {
        const parsed = JSON.parse(ev.data) as AgentEvent;
        setSseEvents((prev) => [...prev, parsed]);
        if (parsed.event === "pipeline_finished" || parsed.event === "pipeline_failed") {
          stopped = true;
          if (pollTimer !== undefined) window.clearTimeout(pollTimer);
          es.close();
          void refreshMyGrievances();
        }
      } catch (err) {
        console.error("SSE parse error:", err);
      }
    };
    ["pipeline_started", "agent_started", "agent_finished", "pipeline_finished", "pipeline_failed"].forEach(
      (evt) => es.addEventListener(evt, handler)
    );
    es.onerror = () => {
      es.close();
      if (!stopped) pollTimer = window.setTimeout(pollOnce, 1000);
    };
    eventSourceRef.current = es;
    // Safety polling fallback in case a proxy (like Vercel) buffers/drops SSE
    pollTimer = window.setTimeout(pollOnce, 3000);
  }

  async function handleConfirmSubmit() {
    if (!draft || submitting) return;
    if (!draft.broad_location_taluka?.trim()) {
      setToast({
        kind: "error",
        text: "Please enter your Taluka / District before submitting your complaint.",
      });
      return;
    }
    setSubmitting(true);
    setChatError(null);
    const userComplaint = messages
      .filter((m) => m.role === "user")
      .map((m) => m.content)
      .join(" ");
    const reqId =
      typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID()
        : `req-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const payload = {
      complaint_text: userComplaint || draft.description,
      language: draft.language,
      category_id: draft.category_id,
      broad_location_taluka: draft.broad_location_taluka,
      broad_location_locality: draft.broad_location_locality,
      urgency: draft.urgency,
      affected_population: draft.affected_population,
      sentiment: draft.sentiment,
      ai_summary: draft.description,
      citizen_email: citizenEmail.trim() || undefined,
      confidence: draft.confidence,
      confirmed: true,
      run_async: true,
      client_request_id: reqId,
    };

    if (!navigator.onLine) {
      localStorage.setItem("complain_solver_pending_submission", JSON.stringify(payload));
      setPendingOfflinePayload(payload);
      setToast({
        kind: "error",
        text: "Offline — complaint saved locally with an idempotency ID. It will submit once reconnected.",
      });
      setSubmitting(false);
      return;
    }

    try {
      const created = await api.createGrievance(payload);
      localStorage.removeItem("complain_solver_pending_submission");
      setPendingOfflinePayload(null);
      setSavedServerDraft(null);
      const code = created.grievance.grievance_code;
      const attached = beforePhoto;

      // Immediately clear draft & show live pipeline (do not block on background photo/draft cleanup!)
      subscribeToSse(code);
      setDraft(null);
      setBeforePhoto(null);
      setPhotoPromptDismissed(false);
      setMessages([{ role: "assistant", content: t(lang, "welcomeGreeting") }]);

      const msg = created.idempotent_replay
        ? `Already submitted as ${code} (no duplicate created).`
        : `Submitted ${code} — processing live!`;
      setToast({ kind: "success", text: msg });

      // Upload attached photo & clear server draft in parallel in background
      void api.discardCurrentDraft().catch(() => {});
      if (attached) {
        setCardPhotos((prev) => ({ ...prev, [code]: { filename: attached.name, data_url: attached.dataUrl } }));
        void api.uploadBeforePhoto(code, attached.dataUrl, attached.name).catch((err) => {
          console.error("Background before-photo upload failed:", err);
        });
      }
      await refreshMyGrievances();
    } catch (err) {
      console.error("Submission error:", err);
      // Queue locally with same client_request_id so retrying never creates a duplicate!
      localStorage.setItem("complain_solver_pending_submission", JSON.stringify(payload));
      setPendingOfflinePayload(payload);
      const friendly =
        "Connection dropped — your submission is safely queued and will retry cleanly with no duplicates.";
      setChatError(friendly);
      setToast({ kind: "error", text: friendly });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleConfirmResolution(code: string) {
    try {
      const res = await api.confirmResolution(code);
      setToast({ kind: "success", text: `${code} confirmed (${res.grievance.status}).` });
      await refreshMyGrievances();
    } catch (err) {
      console.error("Confirm resolution error:", err);
      setToast({ kind: "error", text: "Could not confirm resolution. Please try again." });
    }
  }

  async function handleDisputeSubmit(code: string) {
    if (!disputeReason.trim()) return;
    try {
      const res = await api.disputeResolution(code, disputeReason.trim());
      setToast({ kind: "success", text: `${code} disputed and moved to ${res.grievance.status}.` });
      setDisputeTarget(null);
      setDisputeReason("");
      await refreshMyGrievances();
    } catch (err) {
      console.error("Dispute error:", err);
      setToast({ kind: "error", text: "Could not submit dispute. Please try again." });
    }
  }

  function getStepState(agentKey: string): { state: "waiting" | "running" | "done"; message: string | null } {
    const finished = [...sseEvents].reverse().find((e) => e.agent === agentKey && e.event === "agent_finished");
    if (finished) return { state: "done", message: finished.message };
    const started = [...sseEvents].reverse().find((e) => e.agent === agentKey && e.event === "agent_started");
    if (started) return { state: "running", message: started.message };
    return { state: "waiting", message: null };
  }

  const isEmptyChat = messages.length === 1 && messages[0].role === "assistant";

  return (
    <div className="grid min-w-0 items-start gap-6 lg:grid-cols-12">
      {/* LEFT (~60%): Tall Viewport Chat Panel */}
      <div className="min-w-0 lg:col-span-7">
        <Card className="flex flex-col overflow-hidden border-slate-200/90 shadow-md shadow-indigo-950/5 lg:h-[calc(100vh-6.5rem)] lg:min-h-[560px]">
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-gradient-to-r from-indigo-50/80 via-white to-teal-50/70 px-5 py-3.5">
            <div className="flex min-w-0 items-center gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-indigo-800 text-white shadow-sm">
                <Bot className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <CardTitle className="truncate text-base">{t(lang, "assistantTitle")}</CardTitle>
                <p className="truncate text-xs text-slate-600">{t(lang, "assistantSubtitle")}</p>
              </div>
            </div>
            <select
              value={speechLang}
              onChange={(e) => setSpeechLang(e.target.value as SpeechLang)}
              aria-label="Voice language"
              className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-sm focus:border-indigo-600 focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
            >
              <option value="mr-IN">मराठी (Voice)</option>
              <option value="hi-IN">हिंदी (Voice)</option>
              <option value="en-IN">English (Voice)</option>
            </select>
          </CardHeader>

          {/* Messages Scroll Area */}
          <div className="flex-1 space-y-3.5 overflow-y-auto bg-slate-50/50 px-4 py-4 sm:px-5">
            {messages.map((m, i) => (
              <motion.div
                key={i}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.2 }}
                className={`flex items-end gap-2 ${m.role === "user" ? "justify-end" : "justify-start"}`}
              >
                {m.role === "assistant" && (
                  <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-teal-600/15 text-teal-700">
                    <Bot className="h-4 w-4" />
                  </div>
                )}
                <div className={`flex max-w-[82%] flex-col ${m.role === "user" ? "items-end" : "items-start"} gap-1`}>
                  <div
                    className={`break-words px-4 py-2.5 text-sm leading-relaxed shadow-sm ${
                      m.role === "user"
                        ? "rounded-2xl rounded-br-sm bg-indigo-800 text-white"
                        : "rounded-2xl rounded-bl-sm border border-slate-200/80 bg-white text-slate-800"
                    }`}
                  >
                    {m.content}
                  </div>
                  {m.role === "assistant" && (
                    <button
                      type="button"
                      onClick={() => handleSpeakMessage(i, m.content)}
                      aria-label={speakingIdx === i ? "Stop reading message" : "Listen to message"}
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium transition-colors ${
                        speakingIdx === i
                          ? "bg-indigo-100 text-indigo-800"
                          : "text-slate-500 hover:bg-slate-200/70 hover:text-slate-800"
                      }`}
                    >
                      {speakingIdx === i ? (
                        <>
                          <VolumeX className="h-3 w-3" />
                          Stop
                        </>
                      ) : (
                        <>
                          <Volume2 className="h-3 w-3" />
                          Listen
                        </>
                      )}
                    </button>
                  )}
                </div>
              </motion.div>
            ))}

            {/* Quick-suggestion chips on empty state */}
            {isEmptyChat && !sending && (
              <div className="flex flex-wrap gap-2 pl-9 pt-1">
                {QUICK_SUGGESTIONS.map((chip) => (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => setInput(chip)}
                    className="rounded-full border border-indigo-200 bg-white px-3 py-1.5 text-xs font-medium text-indigo-800 shadow-sm transition-colors hover:border-indigo-400 hover:bg-indigo-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600"
                  >
                    {chip}
                  </button>
                ))}
              </div>
            )}

            {/* Optional friendly photo prompt once draft exists */}
            {draft && !beforePhoto && !photoPromptDismissed && !sending && (
              <div className="ml-9 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-indigo-100 bg-indigo-50/70 px-3.5 py-2.5 text-xs text-indigo-950">
                <span>Do you have a photo of the problem? <span className="text-indigo-700/80">(Optional)</span></span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => photoInputRef.current?.click()}
                    className="inline-flex items-center gap-1 rounded-full bg-indigo-700 px-3 py-1 text-[11px] font-semibold text-white hover:bg-indigo-800"
                  >
                    <Camera className="h-3 w-3" />
                    Upload photo
                  </button>
                  <button
                    type="button"
                    onClick={handleNoPhotoClick}
                    className="rounded-full border border-indigo-200 bg-white px-3 py-1 text-[11px] font-medium text-indigo-800 hover:bg-indigo-100"
                  >
                    No photo
                  </button>
                </div>
              </div>
            )}

            {/* Typing Indicator */}
            {sending && (
              <div className="flex items-center gap-2 pl-9 text-xs text-slate-600">
                <div className="inline-flex items-center gap-1 rounded-2xl border border-slate-200 bg-white px-3.5 py-2 shadow-sm">
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-600 [animation-delay:-0.3s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-600 [animation-delay:-0.15s]" />
                  <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-600" />
                  <span className="ml-2 text-slate-600">{t(lang, "analyzing")}</span>
                </div>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          {/* Friendly Dismissible Error Banner */}
          {chatError && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800">
              <span className="font-medium">{chatError}</span>
              <div className="flex items-center gap-1.5">
                {lastFailedMessages && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={sending}
                    onClick={() => sendConversationToIntake(lastFailedMessages)}
                    className="h-7 rounded-lg border-red-300 bg-white text-xs text-red-800 hover:bg-red-100"
                  >
                    <RefreshCw className="h-3 w-3" />
                    {t(lang, "retryMessage")}
                  </Button>
                )}
                <button
                  type="button"
                  onClick={() => setChatError(null)}
                  aria-label="Dismiss error"
                  className="rounded p-1 text-red-700 hover:bg-red-100"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          {/* Shared hidden file input for both chat bar and draft card */}
          <input
            ref={photoInputRef}
            type="file"
            accept="image/*"
            onChange={(e) => {
              handleSelectBeforePhoto(e.target.files?.[0] || null);
              e.target.value = "";
            }}
            className="hidden"
          />

          {/* Attached photo preview above chat bar (synced with Draft card) */}
          {beforePhoto && (
            <div className="flex items-center justify-between gap-2 border-t border-slate-100 bg-indigo-50/50 px-4 py-2 text-xs">
              <div className="flex min-w-0 items-center gap-2">
                <img
                  src={beforePhoto.dataUrl}
                  alt="Attached before photo"
                  className="h-9 w-9 rounded-lg object-cover ring-1 ring-slate-200"
                />
                <span className="truncate font-medium text-slate-800">
                  Before photo attached: {beforePhoto.name}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setBeforePhoto(null)}
                aria-label="Remove attached photo"
                className="rounded p-1 text-slate-500 hover:bg-white hover:text-red-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}

          {/* Fixed Bottom Input Bar with Prominent Mic & Camera Buttons */}
          <form
            onSubmit={handleSendTurn}
            className="flex min-w-0 items-center gap-2 border-t border-slate-200/80 bg-white px-4 py-3"
          >
            <button
              type="button"
              onClick={() => photoInputRef.current?.click()}
              aria-label="Attach optional before photo"
              title="Attach photo (optional)"
              className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full border shadow-sm transition-colors ${
                beforePhoto
                  ? "border-teal-300 bg-teal-50 text-teal-700"
                  : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 hover:text-indigo-700"
              }`}
            >
              <Camera className="h-4 w-4" />
            </button>

            <div className="relative shrink-0">
              {listening && (
                <span className="pointer-events-none absolute inset-0 animate-ping rounded-full bg-teal-400/60" />
              )}
              <button
                type="button"
                onClick={toggleVoiceInput}
                aria-label={listening ? "Stop voice recording" : "Start voice input"}
                title={listening ? "Stop listening" : "Tap to speak"}
                className={`relative flex h-11 w-11 items-center justify-center rounded-full shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  listening
                    ? "bg-teal-600 text-white"
                    : "border border-indigo-200 bg-indigo-50 text-indigo-800 hover:bg-indigo-100"
                }`}
              >
                {listening ? <MicOff className="h-5 w-5" /> : <Mic className="h-5 w-5" />}
              </button>
            </div>

            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={t(lang, "inputPlaceholder")}
              className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50/70 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-600/20"
            />

            <Button
              type="submit"
              disabled={sending || !input.trim()}
              aria-label={t(lang, "send")}
              title={t(lang, "send")}
              className="h-11 shrink-0 rounded-xl bg-indigo-800 px-4 font-semibold text-white hover:bg-indigo-900"
            >
              <Send className="h-4 w-4" />
              <span className="hidden sm:inline">{t(lang, "send")}</span>
            </Button>
          </form>
        </Card>
      </div>

      {/* RIGHT (~40%): Sticky Column (Draft Card -> Live Pipeline Stepper -> My Grievances) */}
      <div className="min-w-0 space-y-5 lg:sticky lg:top-20 lg:col-span-5">
        {/* 1. Structured Draft Card (Always Visible) */}
        <Card className={draft ? "border-indigo-300 shadow-md shadow-indigo-950/5" : "border-slate-200/80"}>
          <CardHeader className="pb-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="flex items-center gap-2 text-base">
                <Sparkles className="h-4 w-4 text-indigo-700" />
                {t(lang, "draftTitle")}
              </CardTitle>
              {draft ? (
                <Badge variant={draft.ready_for_confirmation ? "success" : "warning"}>
                  {draft.ready_for_confirmation ? t(lang, "readyConfirm") : t(lang, "detailsNeeded")}
                </Badge>
              ) : (
                <Badge variant="neutral">Waiting</Badge>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-3.5 text-xs">
            {!draft ? (
              <div className="space-y-3">
                {pendingOfflinePayload && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-amber-50 p-3 text-amber-950 ring-1 ring-amber-200">
                    <span className="font-medium">
                      {isOffline ? "Offline — submission queued locally." : "Pending submission ready to retry (no duplicates)."}
                    </span>
                    <Button
                      size="sm"
                      onClick={() => retryPendingOfflineSubmission()}
                      className="h-7 rounded-lg bg-amber-700 text-[11px] text-white hover:bg-amber-800"
                    >
                      Retry Submit
                    </Button>
                  </div>
                )}
                {savedServerDraft && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-indigo-50/70 p-3 text-indigo-950 ring-1 ring-indigo-200">
                    <span className="font-medium">
                      Unfinished draft saved ({savedServerDraft.urgency})
                    </span>
                    <div className="flex gap-1.5">
                      <Button size="sm" onClick={handleResumeSavedDraft} className="h-7 rounded-lg bg-indigo-800 text-[11px] text-white">
                        Resume
                      </Button>
                      <Button size="sm" variant="outline" onClick={handleDiscardSavedDraft} className="h-7 rounded-lg text-[11px]">
                        Discard
                      </Button>
                    </div>
                  </div>
                )}
                <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/60 px-4 py-6 text-center">
                  <FileText className="mb-2 h-7 w-7 text-slate-400" />
                  <p className="text-xs font-medium text-slate-600">
                    Start chatting or tap a suggestion to build your structured grievance draft.
                  </p>
                </div>
              </div>
            ) : (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[11px] text-slate-500">
                    {isOffline ? "Offline mode active" : "Need a break? Save and resume anytime."}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={handleSaveDraftLater}
                    className="h-7 rounded-lg text-[11px]"
                  >
                    Save Draft
                  </Button>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="default">
                    {draft.category_id ? `${draft.category_id} · ${draft.subcategory}` : "Unmatched (Human Review)"}
                  </Badge>
                  <Badge variant="secondary">
                    AI Confidence: {Math.round(draft.confidence * 100)}%
                  </Badge>
                  <Badge variant="outline">{draft.sentiment}</Badge>
                </div>

                {/* Auto-assigned Department preview based on master category sheet */}
                <div className="flex items-center justify-between gap-2 rounded-xl bg-teal-50/70 px-3 py-2 text-xs ring-1 ring-teal-200/70">
                  <span className="inline-flex items-center gap-1.5 font-medium text-teal-900">
                    <GitBranch className="h-3.5 w-3.5 shrink-0 text-teal-700" />
                    Assigned Department
                  </span>
                  <span className="truncate font-semibold text-teal-950">
                    {draft.category_id && CATEGORY_TO_DEPT[draft.category_id]
                      ? CATEGORY_TO_DEPT[draft.category_id]
                      : "Human Triage (to be assigned)"}
                  </span>
                </div>

                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <div className="space-y-1">
                    <label className="text-[11px] font-semibold text-slate-600">
                      Taluka / District <span className="text-red-600">*</span>
                    </label>
                    <input
                      type="text"
                      required
                      value={draft.broad_location_taluka || ""}
                      onChange={(e) =>
                        setDraft({ ...draft, broad_location_taluka: e.target.value || null })
                      }
                      placeholder="e.g. Nanded, Bhokar, Degloor"
                      className={`w-full rounded-lg border px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-600 focus:bg-white focus:outline-none ${
                        draft.broad_location_taluka?.trim()
                          ? "border-slate-200 bg-slate-50/60"
                          : "border-amber-400 bg-amber-50/60"
                      }`}
                    />
                    {!draft.broad_location_taluka?.trim() && (
                      <p className="text-[10px] font-medium text-amber-800">
                        Required before submitting so your complaint routes to the right department.
                      </p>
                    )}
                  </div>
                  <div className="space-y-1">
                    <label className="text-[11px] font-semibold text-slate-600">Locality</label>
                    <input
                      type="text"
                      value={draft.broad_location_locality || ""}
                      onChange={(e) =>
                        setDraft({ ...draft, broad_location_locality: e.target.value || null })
                      }
                      placeholder="Town / Ward / Street"
                      className="w-full rounded-lg border border-slate-200 bg-slate-50/60 px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-600 focus:bg-white focus:outline-none"
                    />
                  </div>
                </div>

                <div className="space-y-1">
                  <label className="text-[11px] font-semibold text-slate-600">Summary (Editable)</label>
                  <textarea
                    rows={2}
                    value={draft.description}
                    onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                    className="w-full rounded-lg border border-slate-200 bg-slate-50/60 px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-600 focus:bg-white focus:outline-none"
                  />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="flex items-center gap-2 text-[11px] font-semibold text-slate-600">
                    Urgency:
                    <select
                      value={draft.urgency}
                      onChange={(e) =>
                        setDraft({ ...draft, urgency: e.target.value as IntakeDraft["urgency"] })
                      }
                      className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-800"
                    >
                      <option value="LOW">LOW</option>
                      <option value="MEDIUM">MEDIUM</option>
                      <option value="HIGH">HIGH</option>
                      <option value="CRITICAL">CRITICAL</option>
                    </select>
                  </label>
                  {draft.missing_details.length > 0 && (
                    <span className="text-[11px] font-medium text-amber-700">
                      Missing: {draft.missing_details.join(", ")}
                    </span>
                  )}
                </div>

                {/* Optional Email for confirmation copy & status notifications */}
                <div className="space-y-1">
                  <label className="text-[11px] font-semibold text-slate-600">
                    Email for confirmation &amp; updates (optional)
                  </label>
                  <input
                    type="email"
                    value={citizenEmail}
                    onChange={(e) => {
                      const val = e.target.value;
                      setCitizenEmail(val);
                      try {
                        localStorage.setItem("complain_solver_citizen_email", val);
                      } catch {
                        // ignore storage errors
                      }
                    }}
                    placeholder="you@gmail.com (receive copy of your form & updates)"
                    className="w-full rounded-lg border border-slate-200 bg-slate-50/60 px-2.5 py-1.5 text-xs text-slate-900 focus:border-indigo-600 focus:bg-white focus:outline-none"
                  />
                </div>

                {/* 2-way synced optional Before Photo inside Draft card */}
                <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/60 p-2.5">
                  {beforePhoto ? (
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <img
                          src={beforePhoto.dataUrl}
                          alt="Before photo preview"
                          className="h-10 w-10 rounded-lg object-cover ring-1 ring-slate-200"
                        />
                        <div className="min-w-0">
                          <p className="truncate text-xs font-semibold text-slate-800">{beforePhoto.name}</p>
                          <p className="text-[10px] text-emerald-700">Synced with chat · optional</p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setBeforePhoto(null)}
                        className="rounded-lg px-2 py-1 text-[11px] font-medium text-slate-500 hover:bg-white hover:text-red-600"
                      >
                        Remove
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => photoInputRef.current?.click()}
                      className="flex w-full items-center justify-center gap-2 py-1 text-xs font-medium text-slate-600 hover:text-indigo-700"
                    >
                      <Camera className="h-4 w-4" />
                      Add Before Photo (Optional)
                    </button>
                  )}
                </div>

                <Button
                  onClick={handleConfirmSubmit}
                  disabled={submitting || !draft.broad_location_taluka?.trim()}
                  className="h-10 w-full rounded-xl bg-indigo-800 font-semibold text-white hover:bg-indigo-900 disabled:opacity-50"
                >
                  {submitting ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      {t(lang, "submitting")}
                    </>
                  ) : (
                    t(lang, "confirmSubmit")
                  )}
                </Button>
                <p className="text-center text-[11px] text-slate-500">
                  AI fields are estimates. Explicit confirmation is required before submission.
                </p>
              </motion.div>
            )}
          </CardContent>
        </Card>

        {/* 2. Live Agent Pipeline Vertical Stepper */}
        {activeCode && (
          <Card className="border-teal-200/80 shadow-sm">
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-base">{t(lang, "livePipeline")}</CardTitle>
                <Badge variant="secondary" className="font-mono">
                  {activeCode}
                </Badge>
              </div>
            </CardHeader>
            <CardContent className="space-y-2.5 text-xs">
              {PIPELINE_STEPS.map((step) => {
                const { state, message } = getStepState(step.key);
                const Icon = step.icon;
                return (
                  <motion.div
                    key={step.key}
                    initial={{ opacity: 0.7 }}
                    animate={{ opacity: 1 }}
                    className={`flex items-start gap-3 rounded-xl border px-3 py-2 transition-colors ${
                      state === "done"
                        ? "border-emerald-200 bg-emerald-50/40"
                        : state === "running"
                        ? "border-indigo-200 bg-indigo-50/50"
                        : "border-slate-100 bg-slate-50/40"
                    }`}
                  >
                    <div className="mt-0.5 shrink-0">
                      {state === "done" ? (
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      ) : state === "running" ? (
                        <Loader2 className="h-4 w-4 animate-spin text-indigo-700" />
                      ) : (
                        <Circle className="h-4 w-4 text-slate-300" />
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                        <Icon className="h-3.5 w-3.5 text-indigo-700" />
                        <span>{step.label}</span>
                      </div>
                      {message && (
                        <p className="mt-0.5 break-words text-[11px] leading-snug text-slate-600">
                          {message}
                        </p>
                      )}
                    </div>
                  </motion.div>
                );
              })}
            </CardContent>
          </Card>
        )}

        {/* 3. My Grievances (Decluttered, Collapsed by Default, Completed Grouped) */}
        <Card className="border-slate-200/70 shadow-sm">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <CardTitle className="text-base">{t(lang, "myGrievances")}</CardTitle>
            <Button
              variant="outline"
              size="sm"
              onClick={refreshMyGrievances}
              disabled={loadingList}
              className="h-8 rounded-lg text-xs"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingList ? "animate-spin" : ""}`} />
              {t(lang, "refresh")}
            </Button>
          </CardHeader>
          <CardContent className="space-y-3">
            {loadingList && grievances.length === 0 ? (
              <CardSkeleton rows={3} />
            ) : grievances.length === 0 ? (
              <div className="flex flex-col items-center justify-center rounded-2xl bg-slate-50/70 px-4 py-8 text-center">
                <Inbox className="mb-2 h-7 w-7 text-slate-400" />
                <p className="text-xs font-medium text-slate-600">{t(lang, "noGrievances")}</p>
              </div>
            ) : (() => {
              const activeGrievances = grievances.filter((g) => g.status !== "CLOSED");
              const completedGrievances = grievances.filter((g) => g.status === "CLOSED");

              const renderGrievanceCard = (g: GrievanceItem) => {
                const isExpanded = Boolean(expandedCodes[g.grievance_code]);
                const chip = citizenStatusChip(g);
                const stage = timelineStageIndex(g.status);
                const needsAction = g.status === "RESOLUTION_SUBMITTED" || g.status === "RESOLVED";
                const shortTitle = g.ai_summary || g.complaint_text;
                const dateLabel = formatCardDate(g.created_at);
                const deptLabel = g.department_name || (g.department_id ? `Dept ${g.department_id}` : "Assigned soon");

                return (
                  <div
                    key={g.grievance_code}
                    className="space-y-2.5 rounded-2xl bg-slate-50/70 p-4 text-xs transition-colors hover:bg-slate-50"
                  >
                    {/* Level 1 & 2: Whole top section is clickable to open complaint + photo */}
                    <div
                      role="button"
                      tabIndex={0}
                      onClick={() => handleToggleCard(g.grievance_code)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          handleToggleCard(g.grievance_code);
                        }
                      }}
                      className="cursor-pointer space-y-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 rounded-xl"
                    >
                      <div className="flex items-start justify-between gap-2.5">
                        <p className="line-clamp-1 min-w-0 flex-1 text-sm font-semibold text-slate-900">
                          {shortTitle}
                        </p>
                        <Badge variant={chip.variant} className="shrink-0">
                          {chip.isSensitive && <ShieldAlert className="h-3 w-3" />}
                          {chip.label}
                        </Badge>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                        <span className="flex min-w-0 flex-wrap items-center gap-1.5">
                          <span className="truncate">
                            {deptLabel}
                            {dateLabel ? ` · ${dateLabel}` : ""}
                          </span>
                          {g.incident_code && (
                            <span className="inline-flex shrink-0 items-center rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-indigo-700 ring-1 ring-indigo-200/70">
                              Duplicate group · {g.incident_code}
                            </span>
                          )}
                          {g.worker_status === "OFFERED" && (
                            <span className="inline-flex shrink-0 items-center rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800 ring-1 ring-amber-200/70">
                              Worker assignment in progress
                            </span>
                          )}
                          {g.worker_status === "ACCEPTED" && (
                            <span className="inline-flex shrink-0 items-center rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 ring-1 ring-emerald-200/70">
                              Worker assigned{g.worker_name ? `: ${g.worker_name}` : ""}
                            </span>
                          )}
                        </span>
                        <span className="inline-flex items-center gap-1 font-semibold text-indigo-700">
                          {isExpanded ? "Hide details" : "View details"}
                          {isExpanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                        </span>
                      </div>
                    </div>

                    {/* Live Schema Update Prompt: ask ONLY for missing required fields without restarting */}
                    {(g.missing_schema_prompts || []).length > 0 && (
                      <div className="space-y-2 rounded-xl bg-amber-50/80 p-3 ring-1 ring-amber-200/70">
                        <p className="text-[11px] font-semibold text-amber-950">
                          Additional detail needed ({g.policy_version || "updated policy"} — same case ID)
                        </p>
                        {(g.missing_schema_prompts || []).map((f) => (
                          <div key={f.field_key} className="space-y-1">
                            <label className="text-[11px] text-amber-900">{f.prompt_question}</label>
                            <input
                              type="text"
                              value={missingFieldDrafts[g.grievance_code]?.[f.field_key] || ""}
                              onChange={(e) =>
                                setMissingFieldDrafts((prev) => ({
                                  ...prev,
                                  [g.grievance_code]: {
                                    ...(prev[g.grievance_code] || {}),
                                    [f.field_key]: e.target.value,
                                  },
                                }))
                              }
                              placeholder={f.label}
                              className="w-full rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs focus:border-indigo-600 focus:outline-none"
                            />
                          </div>
                        ))}
                        <Button
                          size="sm"
                          onClick={() => handleSubmitMissingFields(g.grievance_code)}
                          className="h-8 rounded-lg bg-amber-700 text-xs font-semibold text-white hover:bg-amber-800"
                        >
                          Save Details
                        </Button>
                      </div>
                    )}

                    {/* Action button(s) ONLY when citizen action is needed */}
                    {needsAction && (
                      <div className="space-y-2 pt-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <Button
                            size="sm"
                            onClick={() => handleConfirmResolution(g.grievance_code)}
                            className="h-8 rounded-xl bg-emerald-600 px-3.5 text-xs font-semibold text-white hover:bg-emerald-700"
                          >
                            {t(lang, "confirmResolution")}
                          </Button>
                          <button
                            type="button"
                            onClick={() =>
                              setDisputeTarget(disputeTarget === g.grievance_code ? null : g.grievance_code)
                            }
                            className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-200/60 hover:text-slate-900"
                          >
                            <AlertTriangle className="h-3 w-3" />
                            {t(lang, "disputeReopen")}
                          </button>
                        </div>

                        {disputeTarget === g.grievance_code && (
                          <div className="flex flex-wrap gap-2 pt-1">
                            <input
                              type="text"
                              value={disputeReason}
                              onChange={(e) => setDisputeReason(e.target.value)}
                              placeholder="Tell us what is still unresolved..."
                              className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs focus:border-indigo-600 focus:outline-none"
                            />
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => handleDisputeSubmit(g.grievance_code)}
                              className="h-8 rounded-xl text-xs"
                            >
                              {t(lang, "submitDispute")}
                            </Button>
                          </div>
                        )}
                      </div>
                    )}

                    {/* Expanded Details: Compact timeline, friendly update, AI draft/precedents & IDs */}
                    {isExpanded && (
                      <div className="space-y-3 border-t border-slate-200/70 pt-3">
                        {/* Compact Step Timeline (only when expanded) */}
                        <div className="grid grid-cols-4 gap-1.5 text-[10px] font-medium">
                          {["Submitted", "In Review", "Update Ready", "Completed"].map((label, idx) => (
                            <div key={label} className="space-y-1">
                              <div
                                className={`h-1.5 rounded-full ${
                                  idx <= stage ? "bg-indigo-600" : "bg-slate-200"
                                }`}
                              />
                              <span className={idx <= stage ? "text-indigo-900" : "text-slate-400"}>
                                {label}
                              </span>
                            </div>
                          ))}
                        </div>

                        <p className="text-xs leading-relaxed text-slate-700">
                          {friendlyStatusLine(g)}
                        </p>

                        <div className="rounded-xl bg-white p-3 text-[11px] text-slate-700 shadow-sm">
                          <p className="font-semibold text-slate-900">Your complaint</p>
                          <p className="mt-1 break-words leading-relaxed">{g.complaint_text}</p>
                          {cardPhotos[g.grievance_code] && (
                            <div className="mt-2.5">
                              <p className="mb-1 text-[10px] font-semibold text-slate-500">Attached before photo</p>
                              <a
                                href={cardPhotos[g.grievance_code]!.data_url}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-block"
                              >
                                <img
                                  src={cardPhotos[g.grievance_code]!.data_url}
                                  alt={cardPhotos[g.grievance_code]!.filename}
                                  className="max-h-40 rounded-lg object-cover ring-1 ring-slate-200 transition-opacity hover:opacity-90"
                                />
                              </a>
                            </div>
                          )}
                        </div>

                        {g.sensitive && (
                          <div className="flex items-center gap-1.5 rounded-xl bg-rose-50 px-3 py-2 text-[11px] font-medium text-rose-800">
                            <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                            {t(lang, "sensitiveNotice")}
                          </div>
                        )}

                        {(g.resolution_text || g.draft_resolution) && (
                          <div className="whitespace-pre-line break-words rounded-xl bg-white p-3 text-[11px] leading-relaxed text-slate-600 shadow-sm">
                            {g.resolution_text || g.draft_resolution}
                          </div>
                        )}

                        <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-500">
                          <span className="font-mono">Ref: {g.grievance_code}</span>
                          {g.broad_location_taluka && <span>Taluka: {g.broad_location_taluka}</span>}
                          {g.incident_code && <span className="font-mono">Group: {g.incident_code}</span>}
                        </div>
                      </div>
                    )}
                  </div>
                );
              };

              return (
                <div className="space-y-3">
                  {activeGrievances.length === 0 ? (
                    <p className="py-2 text-center text-xs text-slate-500">No active grievances right now.</p>
                  ) : (
                    activeGrievances.map(renderGrievanceCard)
                  )}

                  {completedGrievances.length > 0 && (
                    <div className="pt-1">
                      <button
                        type="button"
                        onClick={() => setShowCompleted((v) => !v)}
                        aria-expanded={showCompleted}
                        className="flex w-full items-center justify-between rounded-xl bg-slate-100/80 px-3.5 py-2.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-100"
                      >
                        <span className="inline-flex items-center gap-1.5">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                          Completed ({completedGrievances.length})
                        </span>
                        {showCompleted ? (
                          <ChevronUp className="h-4 w-4 text-slate-500" />
                        ) : (
                          <ChevronDown className="h-4 w-4 text-slate-500" />
                        )}
                      </button>

                      {showCompleted && (
                        <div className="mt-2.5 space-y-2.5">
                          {completedGrievances.map(renderGrievanceCard)}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })()}
          </CardContent>
        </Card>
      </div>

      <ToastBanner toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
