import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  AlertOctagon,
  Bot,
  Clock,
  ExternalLink,
  GitBranch,
  Inbox,
  Layers,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  UserCheck,
  X,
} from "lucide-react";
import {
  api,
  type DashboardStats,
  type GrievanceDetailResponse,
  type GrievanceItem,
  type IncidentGroup,
} from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { Badge, statusBadgeVariant } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CardSkeleton, ToastBanner, type ToastMessage } from "@/components/ui/toast";

const TRANSITION_OPTIONS: Record<string, string[]> = {
  SUBMITTED: ["VALIDATION_PENDING", "ASSIGNED", "ESCALATED"],
  VALIDATION_PENDING: ["ASSIGNED", "IN_PROGRESS", "ESCALATED"],
  ASSIGNED: ["IN_PROGRESS", "RESOLUTION_SUBMITTED", "ESCALATED"],
  IN_PROGRESS: ["RESOLUTION_SUBMITTED", "RESOLVED", "ESCALATED"],
  RESOLUTION_SUBMITTED: ["ESCALATED"],
  ESCALATED: ["ASSIGNED", "IN_PROGRESS", "RESOLUTION_SUBMITTED", "RESOLVED"],
  REOPENED: ["ASSIGNED", "IN_PROGRESS", "ESCALATED", "RESOLUTION_SUBMITTED"],
  RESOLVED: ["CLOSED"],
};

interface OfficerDashboardProps {
  lang: UiLang;
}

function riskBadgeVariant(score: number | null) {
  if (score === null) return "neutral" as const;
  if (score >= 0.7) return "destructive" as const;
  if (score >= 0.45) return "warning" as const;
  return "success" as const;
}

export function OfficerDashboard({ lang }: OfficerDashboardProps) {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [items, setItems] = useState<GrievanceItem[]>([]);
  const [incidents, setIncidents] = useState<IncidentGroup[]>([]);
  const [subView, setSubView] = useState<"QUEUE" | "INCIDENTS">("QUEUE");
  const [filter, setFilter] = useState<"ALL" | "SENSITIVE" | "ESCALATED" | "REOPENED">("ALL");
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [detail, setDetail] = useState<GrievanceDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [scanMsg, setScanMsg] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastMessage | null>(null);

  const [nextStatus, setNextStatus] = useState("IN_PROGRESS");
  const [reason, setReason] = useState("");
  const [resolutionText, setResolutionText] = useState("");
  const [updateMsg, setUpdateMsg] = useState<string | null>(null);

  async function loadDashboard() {
    setLoading(true);
    try {
      const [s, list, incs] = await Promise.all([
        api.dashboardStats(),
        api.listGrievances(
          filter === "SENSITIVE"
            ? { sensitive: true }
            : filter === "ESCALATED"
            ? { status: "ESCALATED" }
            : filter === "REOPENED"
            ? { status: "REOPENED" }
            : undefined
        ),
        api.listIncidents(),
      ]);
      setStats(s);
      setItems(list);
      setIncidents(incs);
    } catch (err) {
      console.error("Dashboard load error:", err);
      setToast({ kind: "error", text: "Could not load officer dashboard. Please refresh." });
    } finally {
      setLoading(false);
    }
  }

  async function loadDetail(code: string) {
    setSelectedCode(code);
    setUpdateMsg(null);
    try {
      const d = await api.getGrievanceDetail(code);
      setDetail(d);
      const options = TRANSITION_OPTIONS[d.grievance.status] || [];
      setNextStatus(options[0] || "IN_PROGRESS");
    } catch (err) {
      console.error("Detail load error:", err);
      setToast({ kind: "error", text: "Could not load grievance details." });
    }
  }

  useEffect(() => {
    loadDashboard();
  }, [filter]);

  async function handleRunSlaScan() {
    setScanMsg(null);
    try {
      const res = await api.runSlaScan(24.0);
      const msg =
        res.escalated_count > 0
          ? `Pre-breach SLA scan escalated ${res.escalated_count} case(s).`
          : "Pre-breach SLA scan complete: no new cases near deadline.";
      setScanMsg(msg);
      setToast({ kind: "success", text: msg });
      await loadDashboard();
    } catch (err) {
      console.error("SLA scan error:", err);
      setToast({ kind: "error", text: "SLA scan could not complete." });
    }
  }

  async function handleRetryAi(code: string) {
    setUpdateMsg(null);
    try {
      const res = await api.retryGrievanceAi(code);
      const msg = `Retried AI for ${code}: ai_status=${res.grievance.ai_status}, status=${res.grievance.status}`;
      setUpdateMsg(msg);
      setToast({ kind: "success", text: msg });
      await Promise.all([loadDashboard(), loadDetail(code)]);
    } catch (err) {
      console.error("Retry AI error:", err);
      setToast({ kind: "error", text: "AI retry failed. Please try again." });
    }
  }

  async function handleStatusUpdate(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedCode || !reason.trim()) return;
    setUpdateMsg(null);
    try {
      await api.updateStatus(selectedCode, nextStatus, reason.trim(), resolutionText.trim() || undefined);
      setReason("");
      setResolutionText("");
      const msg = `Updated ${selectedCode} -> ${nextStatus}`;
      setUpdateMsg(msg);
      setToast({ kind: "success", text: msg });
      await Promise.all([loadDashboard(), loadDetail(selectedCode)]);
    } catch (err) {
      console.error("Status update error:", err);
      setUpdateMsg("Status transition could not be applied.");
      setToast({ kind: "error", text: "Status transition could not be applied." });
    }
  }

  return (
    <div className="min-w-0 space-y-5">
      {/* 1. Summary Metric Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card className="border-slate-200/90">
          <CardContent className="flex items-center justify-between p-5">
            <div>
              <p className="text-xs font-medium text-slate-600">{t(lang, "totalGrievances")}</p>
              <p className="mt-1 text-3xl font-bold tracking-tight text-slate-900">
                {stats?.total_grievances ?? "—"}
              </p>
            </div>
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-800">
              <Activity className="h-5 w-5" />
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90">
          <CardContent className="flex items-center justify-between p-5">
            <div>
              <p className="text-xs font-medium text-slate-600">{t(lang, "sensitiveCount")}</p>
              <p className="mt-1 text-3xl font-bold tracking-tight text-red-700">
                {stats?.sensitive_grievances ?? "—"}
              </p>
            </div>
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-red-50 text-red-600">
              <ShieldAlert className="h-5 w-5" />
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90">
          <CardContent className="flex items-center justify-between p-5">
            <div>
              <p className="text-xs font-medium text-slate-600">{t(lang, "openEscalations")}</p>
              <p className="mt-1 text-3xl font-bold tracking-tight text-amber-700">
                {stats?.open_escalations ?? "—"}
              </p>
            </div>
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-amber-50 text-amber-700">
              <AlertOctagon className="h-5 w-5" />
            </div>
          </CardContent>
        </Card>

        <Card className="border-slate-200/90">
          <CardContent className="flex items-center justify-between p-5">
            <div>
              <p className="text-xs font-medium text-slate-600">{t(lang, "duplicateGroups")}</p>
              <p className="mt-1 text-3xl font-bold tracking-tight text-teal-800">
                {stats?.duplicate_incidents ?? "—"}
              </p>
            </div>
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-teal-50 text-teal-700">
              <Layers className="h-5 w-5" />
            </div>
          </CardContent>
        </Card>
      </div>

      {/* 2. Pre-Breach Escalation Alert Strip */}
      {stats && stats.open_escalations > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-300 bg-gradient-to-r from-amber-50 to-orange-50 px-4 py-3 text-xs text-amber-950 shadow-sm">
          <div className="flex items-center gap-2.5">
            <AlertOctagon className="h-4 w-4 shrink-0 text-amber-700" />
            <span className="font-semibold">
              Pre-breach alert: {stats.open_escalations} open SLA escalation(s) require supervisor attention before deadline breach.
            </span>
          </div>
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setSubView("QUEUE");
              setFilter("ESCALATED");
            }}
            className="h-8 rounded-lg border-amber-400 bg-white text-xs font-semibold text-amber-900 hover:bg-amber-100"
          >
            View Escalated
          </Button>
        </div>
      )}

      {/* 3. Department Bottleneck Insights */}
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-3">
          <CardTitle className="flex items-center gap-2 text-base">
            <TrendingUp className="h-4 w-4 text-teal-700" />
            {t(lang, "bottlenecksTitle")}
          </CardTitle>
          <Button
            size="sm"
            variant="outline"
            onClick={handleRunSlaScan}
            className="h-8 rounded-lg border-indigo-200 text-xs font-semibold text-indigo-800 hover:bg-indigo-50"
          >
            <Clock className="h-3.5 w-3.5" />
            {t(lang, "runSlaScan")}
          </Button>
        </CardHeader>
        <CardContent className="space-y-2.5 text-xs">
          {scanMsg && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 font-medium text-amber-900">
              {scanMsg}
            </div>
          )}
          {!stats || stats.department_bottlenecks.length === 0 ? (
            <p className="text-slate-500">No department bottlenecks detected yet.</p>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {stats.department_bottlenecks.map((b) => (
                <div
                  key={b.department_id}
                  className="rounded-xl border border-slate-200/80 bg-slate-50/60 p-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900">{b.department_name}</span>
                    <Badge variant={b.open_count > 0 ? "warning" : "neutral"}>
                      {b.open_count} open
                    </Badge>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-600">{b.insight}</p>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 4. View Switcher + Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-sm">
            <button
              type="button"
              onClick={() => setSubView("QUEUE")}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                subView === "QUEUE" ? "bg-indigo-800 text-white" : "text-slate-600 hover:text-indigo-800"
              }`}
            >
              {t(lang, "queueTab")} ({items.length})
            </button>
            <button
              type="button"
              onClick={() => setSubView("INCIDENTS")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
                subView === "INCIDENTS" ? "bg-indigo-800 text-white" : "text-slate-600 hover:text-indigo-800"
              }`}
            >
              <Layers className="h-3.5 w-3.5" />
              {t(lang, "incidentsTab")} ({incidents.length})
            </button>
          </div>

          {subView === "QUEUE" && (
            <div className="flex flex-wrap gap-1.5">
              {(["ALL", "SENSITIVE", "ESCALATED", "REOPENED"] as const).map((f) => (
                <Button
                  key={f}
                  size="sm"
                  variant={filter === f ? "default" : "outline"}
                  onClick={() => setFilter(f)}
                  className={`h-8 rounded-lg text-xs font-semibold ${
                    filter === f ? "bg-teal-700 text-white hover:bg-teal-800" : ""
                  }`}
                >
                  {f}
                </Button>
              ))}
            </div>
          )}
        </div>

        <Button
          size="sm"
          variant="outline"
          onClick={loadDashboard}
          disabled={loading}
          className="h-8 rounded-lg text-xs"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          {t(lang, "refresh")}
        </Button>
      </div>

      {/* 5. Main Content: Incident Groups OR Sticky-Header Triage Table */}
      {subView === "INCIDENTS" ? (
        <div className="space-y-3">
          {incidents.length === 0 ? (
            <Card>
              <CardContent className="flex flex-col items-center justify-center p-10 text-center">
                <Layers className="mb-2 h-8 w-8 text-slate-400" />
                <p className="text-sm font-medium text-slate-600">No duplicate incident groups recorded yet.</p>
              </CardContent>
            </Card>
          ) : (
            incidents.map((inc) => (
              <Card key={inc.incident_code}>
                <CardHeader className="pb-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <CardTitle className="font-mono text-base">
                      {inc.incident_code} · {inc.broad_location_taluka || "District"}
                    </CardTitle>
                    <Badge variant="default">{inc.grievance_count} linked grievances</Badge>
                  </div>
                  <p className="text-xs text-slate-600">{inc.title}</p>
                </CardHeader>
                <CardContent className="space-y-2 text-xs">
                  {inc.grievances.map((g) => (
                    <div
                      key={g.grievance_code}
                      onClick={() => loadDetail(g.grievance_code)}
                      className="flex cursor-pointer flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/50 p-3 transition-colors hover:border-indigo-300 hover:bg-indigo-50/30"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono font-semibold text-slate-900">{g.grievance_code}</span>
                          {g.similarity_score !== null && (
                            <Badge variant="secondary">sim {Math.round(g.similarity_score * 100)}%</Badge>
                          )}
                        </div>
                        <p className="break-words text-slate-700">{g.complaint_text}</p>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <Badge variant={statusBadgeVariant(g.status)}>{g.status}</Badge>
                        <Badge variant={g.awaiting_human_review ? "destructive" : "neutral"}>
                          {g.review_status_label}
                        </Badge>
                      </div>
                    </div>
                  ))}
                </CardContent>
              </Card>
            ))
          )}
        </div>
      ) : (
        <Card className="overflow-hidden">
          {loading && items.length === 0 ? (
            <CardContent className="p-5">
              <CardSkeleton rows={4} />
            </CardContent>
          ) : items.length === 0 ? (
            <CardContent className="flex flex-col items-center justify-center p-10 text-center">
              <Inbox className="mb-2 h-8 w-8 text-slate-400" />
              <p className="text-sm font-medium text-slate-600">No grievances match this filter.</p>
            </CardContent>
          ) : (
            <div className="max-h-[560px] overflow-auto">
              <table className="w-full min-w-[760px] border-collapse text-left text-xs">
                <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Grievance</th>
                    <th className="px-4 py-3">AI Summary (Estimate)</th>
                    <th className="px-4 py-3">Status &amp; Review</th>
                    <th className="px-4 py-3">Confidence</th>
                    <th className="px-4 py-3">SLA Risk</th>
                    <th className="px-4 py-3">Sentiment</th>
                    <th className="px-4 py-3">Group</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {items.map((g) => (
                    <tr
                      key={g.grievance_code}
                      onClick={() => loadDetail(g.grievance_code)}
                      className={`cursor-pointer transition-colors hover:bg-indigo-50/40 ${
                        selectedCode === g.grievance_code ? "bg-indigo-50/70" : ""
                      }`}
                    >
                      <td className="px-4 py-3 align-top">
                        <div className="font-mono font-semibold text-slate-900">{g.grievance_code}</div>
                        <div className="mt-0.5 text-[11px] text-slate-500">
                          {g.broad_location_taluka || "No taluka"} · {g.priority}
                        </div>
                      </td>
                      <td className="max-w-xs px-4 py-3 align-top">
                        <p className="line-clamp-2 text-slate-800">{g.ai_summary || g.complaint_text}</p>
                        {(g.ai_status === "PENDING" || g.ai_status === "FAILED") && (
                          <div className="mt-1">
                            <Badge variant="destructive">{t(lang, "aiPendingBadge")}</Badge>
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 align-top">
                        <div className="flex flex-col items-start gap-1">
                          <Badge variant={statusBadgeVariant(g.status)}>{g.status}</Badge>
                          {g.sensitive ? (
                            <Badge variant="destructive">
                              <ShieldAlert className="h-3 w-3" />
                              Awaiting human review
                            </Badge>
                          ) : (
                            <span className="text-[11px] text-slate-600">{g.review_status_label}</span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 align-top">
                        <Badge variant="default">
                          {g.confidence !== null ? `${Math.round(g.confidence * 100)}%` : "—"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 align-top">
                        <Badge variant={riskBadgeVariant(g.breach_risk_score)}>
                          {g.breach_risk_score !== null ? `${Math.round(g.breach_risk_score * 100)}%` : "—"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 align-top">
                        <Badge variant="outline">{g.sentiment || "N/A"}</Badge>
                      </td>
                      <td className="px-4 py-3 align-top">
                        {g.incident_code ? (
                          <Badge variant="secondary" className="font-mono">
                            {g.incident_code}
                          </Badge>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {/* 6. Slide-Over Detail Drawer from the Right */}
      <AnimatePresence>
        {detail && (
          <>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => {
                setDetail(null);
                setSelectedCode(null);
              }}
              className="fixed inset-0 z-40 bg-slate-900/30 backdrop-blur-[1px]"
            />
            <motion.aside
              initial={{ x: "100%" }}
              animate={{ x: 0 }}
              exit={{ x: "100%" }}
              transition={{ type: "tween", duration: 0.22 }}
              className="fixed inset-y-0 right-0 z-50 flex w-full max-w-lg flex-col border-l border-slate-200 bg-white shadow-2xl"
              aria-label="Grievance detail drawer"
            >
              {/* Drawer Header */}
              <div className="flex items-start justify-between gap-3 border-b border-slate-200 bg-gradient-to-r from-indigo-50/90 to-teal-50/70 px-5 py-4">
                <div className="min-w-0 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-mono text-base font-bold text-slate-900">
                      {detail.grievance.grievance_code}
                    </h2>
                    <Badge variant={statusBadgeVariant(detail.grievance.status)}>
                      {detail.grievance.status}
                    </Badge>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {detail.grievance.sensitive ? (
                      <Badge variant="destructive">
                        <ShieldAlert className="h-3 w-3" />
                        Awaiting human review (Sensitive / Identity-Hiding)
                      </Badge>
                    ) : (
                      <Badge variant={detail.grievance.awaiting_human_review ? "destructive" : "success"}>
                        {detail.grievance.review_status_label}
                      </Badge>
                    )}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setDetail(null);
                    setSelectedCode(null);
                  }}
                  aria-label="Close detail drawer"
                  className="rounded-lg p-1.5 text-slate-500 hover:bg-white hover:text-slate-900"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              {/* Drawer Scrollable Body */}
              <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-xs">
                {/* Langfuse Trace Button */}
                {detail.grievance.trace_id && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200/80 bg-indigo-50/50 p-3">
                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-indigo-900">Langfuse Observability</p>
                      <p className="truncate font-mono text-[11px] text-slate-600">
                        {detail.grievance.trace_id}
                      </p>
                    </div>
                    {detail.grievance.trace_url && (
                      <Button
                        asChild
                        size="sm"
                        className="h-8 rounded-lg bg-indigo-800 text-xs font-semibold text-white hover:bg-indigo-900"
                      >
                        <a href={detail.grievance.trace_url} target="_blank" rel="noopener noreferrer">
                          <ExternalLink className="h-3.5 w-3.5" />
                          {t(lang, "openLangfuse")}
                        </a>
                      </Button>
                    )}
                  </div>
                )}

                {/* AI Pending Retry Banner */}
                {(detail.grievance.ai_status === "PENDING" || detail.grievance.ai_status === "FAILED") && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-red-800">
                    <span className="font-semibold">{t(lang, "aiPendingBadge")}</span>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => handleRetryAi(detail.grievance.grievance_code)}
                      className="h-8 rounded-lg border-red-300 bg-white text-xs text-red-800"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      {t(lang, "retryAi")}
                    </Button>
                  </div>
                )}

                {/* Section 1: AI Summary & Original Complaint */}
                <div className="space-y-1.5 rounded-xl border border-slate-200/80 bg-white p-3.5">
                  <p className="font-semibold text-slate-900">AI Summary (Estimate)</p>
                  <p className="break-words text-sm text-slate-800">
                    {detail.grievance.ai_summary || detail.grievance.complaint_text}
                  </p>
                  <p className="pt-1 text-[11px] text-slate-500">
                    Original: {detail.grievance.complaint_text}
                  </p>
                  <p className="text-[10px] text-slate-400">{detail.grievance.ai_disclaimer}</p>
                </div>

                {/* Section 2: Policy Gate Reason */}
                {detail.grievance.policy_rule && (
                  <div className="space-y-1 rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                      <ShieldCheck className="h-4 w-4 text-indigo-700" />
                      Policy Gate ({detail.grievance.policy_decision})
                    </div>
                    <p className="break-words text-slate-700">{detail.grievance.policy_rule}</p>
                  </div>
                )}

                {/* Section 3: Routing & SLA Risk */}
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-1 rounded-xl border border-slate-200/80 bg-white p-3">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                      <GitBranch className="h-3.5 w-3.5 text-teal-700" />
                      Routing
                    </div>
                    <p className="text-slate-700">Dept: {detail.grievance.department_id || "Human Triage"}</p>
                    <p className="text-slate-600">
                      Location: {detail.grievance.broad_location_taluka || "N/A"}
                      {detail.grievance.broad_location_locality
                        ? `, ${detail.grievance.broad_location_locality}`
                        : ""}
                    </p>
                  </div>

                  <div className="space-y-1 rounded-xl border border-amber-200/80 bg-amber-50/50 p-3">
                    <div className="flex items-center gap-1.5 font-semibold text-amber-950">
                      <Clock className="h-3.5 w-3.5 text-amber-700" />
                      SLA Risk Estimate
                    </div>
                    <p className="break-words text-amber-900">
                      {detail.grievance.breach_risk_reason || "No SLA estimate available."}
                    </p>
                  </div>
                </div>

                {/* Section 4: Officer Status Update Form */}
                {(TRANSITION_OPTIONS[detail.grievance.status] || []).length > 0 && (
                  <form
                    onSubmit={handleStatusUpdate}
                    className="space-y-2.5 rounded-xl border border-indigo-200/80 bg-indigo-50/30 p-3.5"
                  >
                    <p className="font-semibold text-slate-900">{t(lang, "officerAction")}</p>
                    <select
                      value={nextStatus}
                      onChange={(e) => setNextStatus(e.target.value)}
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-900 focus:border-indigo-600 focus:outline-none"
                    >
                      {(TRANSITION_OPTIONS[detail.grievance.status] || []).map((st) => (
                        <option key={st} value={st}>
                          Move to {st}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      placeholder="Officer reason (logged in audit trail)"
                      required
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-900 focus:border-indigo-600 focus:outline-none"
                    />
                    <input
                      type="text"
                      value={resolutionText}
                      onChange={(e) => setResolutionText(e.target.value)}
                      placeholder="Optional resolution note"
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-900 focus:border-indigo-600 focus:outline-none"
                    />
                    <Button
                      type="submit"
                      size="sm"
                      className="h-9 w-full rounded-lg bg-indigo-800 text-xs font-semibold text-white hover:bg-indigo-900"
                    >
                      {t(lang, "applyUpdate")}
                    </Button>
                    {updateMsg && <p className="font-medium text-emerald-700">{updateMsg}</p>}
                  </form>
                )}

                {/* Section 5: Audit Trail (AI_SYSTEM vs Human Actor styling) */}
                <div className="space-y-2">
                  <p className="font-semibold text-slate-900">{t(lang, "auditLogTitle")}</p>
                  {detail.audit_logs.map((a, idx) => {
                    const isAi = a.actor === "AI_SYSTEM";
                    return (
                      <div
                        key={idx}
                        className={`rounded-xl border p-3 text-[11px] ${
                          isAi
                            ? "border-indigo-200/70 bg-indigo-50/40"
                            : "border-teal-200/70 bg-teal-50/40"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1 font-semibold">
                          <span className="inline-flex items-center gap-1.5 text-slate-900">
                            {isAi ? (
                              <Bot className="h-3.5 w-3.5 text-indigo-700" />
                            ) : (
                              <UserCheck className="h-3.5 w-3.5 text-teal-700" />
                            )}
                            {a.actor} · {a.action}
                          </span>
                          <Badge variant={isAi ? "default" : "secondary"}>
                            {a.model || "human"}
                          </Badge>
                        </div>
                        <p className="mt-1 break-words text-slate-700">{a.reasoning}</p>
                      </div>
                    );
                  })}
                </div>
              </div>
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      <ToastBanner toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
