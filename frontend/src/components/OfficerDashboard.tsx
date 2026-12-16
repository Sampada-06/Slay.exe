import { useEffect, useState } from "react";
import {
  Activity,
  AlertOctagon,
  Clock,
  ExternalLink,
  Layers,
  RefreshCw,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import {
  api,
  type DashboardStats,
  type GrievanceDetailResponse,
  type GrievanceItem,
  type IncidentGroup,
} from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { Badge } from "@/components/ui/badge";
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
      setToast({ kind: "error", text: err instanceof Error ? err.message : "Failed to load officer dashboard" });
    } finally {
      setLoading(false);
    }
  }

  async function loadDetail(code: string) {
    setSelectedCode(code);
    setUpdateMsg(null);
    const d = await api.getGrievanceDetail(code);
    setDetail(d);
    const options = TRANSITION_OPTIONS[d.grievance.status] || [];
    setNextStatus(options[0] || "IN_PROGRESS");
  }

  useEffect(() => {
    loadDashboard();
  }, [filter]);

  async function handleRunSlaScan() {
    setScanMsg(null);
    try {
      const res = await api.runSlaScan(24.0);
      setScanMsg(
        res.escalated_count > 0
          ? `Pre-breach SLA scan escalated ${res.escalated_count} case(s).`
          : "Pre-breach SLA scan complete: no new cases near deadline."
      );
      await loadDashboard();
    } catch (err) {
      setScanMsg(err instanceof Error ? err.message : "SLA scan failed");
    }
  }

  async function handleRetryAi(code: string) {
    setUpdateMsg(null);
    try {
      const res = await api.retryGrievanceAi(code);
      setUpdateMsg(`Retried AI for ${code}: ai_status=${res.grievance.ai_status}, status=${res.grievance.status}`);
      await Promise.all([loadDashboard(), loadDetail(code)]);
    } catch (err) {
      setUpdateMsg(err instanceof Error ? err.message : "AI retry failed");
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
      setUpdateMsg(`Updated ${selectedCode} -> ${nextStatus}`);
      await Promise.all([loadDashboard(), loadDetail(selectedCode)]);
    } catch (err) {
      setUpdateMsg(err instanceof Error ? err.message : "Status update failed");
    }
  }

  return (
    <div className="min-w-0 space-y-5">
      {/* Real DB Metrics Strip */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">{t(lang, "totalGrievances")}</p>
              <p className="text-2xl font-bold">{stats?.total_grievances ?? "—"}</p>
            </div>
            <Activity className="h-5 w-5 text-primary" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">{t(lang, "sensitiveCount")}</p>
              <p className="text-2xl font-bold text-red-600">{stats?.sensitive_grievances ?? "—"}</p>
            </div>
            <ShieldAlert className="h-5 w-5 text-red-600" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">{t(lang, "openEscalations")}</p>
              <p className="text-2xl font-bold text-amber-600">{stats?.open_escalations ?? "—"}</p>
            </div>
            <AlertOctagon className="h-5 w-5 text-amber-600" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">{t(lang, "duplicateGroups")}</p>
              <p className="text-2xl font-bold">{stats?.duplicate_incidents ?? "—"}</p>
            </div>
            <Layers className="h-5 w-5 text-primary" />
          </CardContent>
        </Card>
      </div>

      {/* Department Bottleneck Insights + Pre-Breach SLA Scan */}
      <Card>
        <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-2">
          <CardTitle className="flex items-center gap-2 text-base">
            <TrendingUp className="h-4 w-4 text-primary" />
            {t(lang, "bottlenecksTitle")}
          </CardTitle>
          <Button size="sm" variant="outline" onClick={handleRunSlaScan}>
            <Clock className="h-3.5 w-3.5" />
            {t(lang, "runSlaScan")}
          </Button>
        </CardHeader>
        <CardContent className="space-y-2 text-xs">
          {scanMsg && (
            <div className="rounded border border-amber-200 bg-amber-50 px-3 py-1.5 text-amber-900">
              {scanMsg}
            </div>
          )}
          {!stats || stats.department_bottlenecks.length === 0 ? (
            <p className="text-muted-foreground">No department bottlenecks detected yet.</p>
          ) : (
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {stats.department_bottlenecks.map((b) => (
                <div key={b.department_id} className="rounded-md border border-border bg-muted/20 p-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-foreground">{b.department_name}</span>
                    <Badge variant={b.open_count > 0 ? "warning" : "secondary"}>
                      {b.open_count} open
                    </Badge>
                  </div>
                  <p className="mt-1 text-[11px] text-muted-foreground">{b.insight}</p>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Sub-view Switcher: Queue vs Incident Groups */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-2">
          <Button size="sm" variant={subView === "QUEUE" ? "default" : "outline"} onClick={() => setSubView("QUEUE")}>
            {t(lang, "queueTab")} ({items.length})
          </Button>
          <Button
            size="sm"
            variant={subView === "INCIDENTS" ? "default" : "outline"}
            onClick={() => setSubView("INCIDENTS")}
          >
            <Layers className="h-3.5 w-3.5" />
            {t(lang, "incidentsTab")} ({incidents.length})
          </Button>
        </div>
        <Button size="sm" variant="outline" onClick={loadDashboard} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          {t(lang, "refresh")}
        </Button>
      </div>

      {subView === "INCIDENTS" ? (
        <div className="space-y-3">
          {incidents.length === 0 ? (
            <Card>
              <CardContent className="p-6 text-sm text-muted-foreground">
                No duplicate incident groups recorded yet.
              </CardContent>
            </Card>
          ) : (
            incidents.map((inc) => (
              <Card key={inc.incident_code}>
                <CardHeader className="pb-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <CardTitle className="font-mono text-base">
                      {inc.incident_code} · {inc.broad_location_taluka || "District"}
                    </CardTitle>
                    <Badge variant="default">{inc.grievance_count} linked grievances</Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">{inc.title}</p>
                </CardHeader>
                <CardContent className="space-y-2 text-xs">
                  {inc.grievances.map((g) => (
                    <div
                      key={g.grievance_code}
                      onClick={() => {
                        setSubView("QUEUE");
                        loadDetail(g.grievance_code);
                      }}
                      className="flex cursor-pointer flex-wrap items-center justify-between gap-2 rounded border border-border bg-muted/20 p-2.5 hover:border-primary/50"
                    >
                      <div className="min-w-0 space-y-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono font-semibold">{g.grievance_code}</span>
                          {g.similarity_score !== null && (
                            <span className="text-[11px] text-muted-foreground">
                              sim={Math.round(g.similarity_score * 100)}%
                            </span>
                          )}
                        </div>
                        <p className="break-words text-muted-foreground">{g.complaint_text}</p>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <Badge variant="outline">{g.status}</Badge>
                        <Badge variant={g.awaiting_human_review ? "warning" : "secondary"}>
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
        <div className="grid min-w-0 gap-5 lg:grid-cols-12">
          <div className="min-w-0 space-y-3 lg:col-span-7">
            <div className="flex flex-wrap gap-2">
              {(["ALL", "SENSITIVE", "ESCALATED", "REOPENED"] as const).map((f) => (
                <Button
                  key={f}
                  size="sm"
                  variant={filter === f ? "default" : "outline"}
                  onClick={() => setFilter(f)}
                >
                  {f}
                </Button>
              ))}
            </div>

            <div className="space-y-3">
              {loading && items.length === 0 ? (
                <CardSkeleton rows={4} />
              ) : items.length === 0 ? (
                <Card>
                  <CardContent className="p-6 text-center text-sm text-muted-foreground">
                    No grievances match this filter.
                  </CardContent>
                </Card>
              ) : (
                items.map((g) => (
                  <Card
                    key={g.grievance_code}
                    onClick={() => loadDetail(g.grievance_code)}
                    className={`cursor-pointer transition-colors hover:border-primary/50 ${
                      selectedCode === g.grievance_code ? "border-primary ring-1 ring-primary/30" : ""
                    }`}
                  >
                    <CardContent className="space-y-2 p-4 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono font-semibold">{g.grievance_code}</span>
                          <Badge variant="outline">{g.priority}</Badge>
                          {g.incident_code && <Badge variant="secondary">Group: {g.incident_code}</Badge>}
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {(g.ai_status === "PENDING" || g.ai_status === "FAILED") && (
                            <Badge variant="destructive">{t(lang, "aiPendingBadge")}</Badge>
                          )}
                          <Badge variant={g.sensitive ? "destructive" : "default"}>{g.status}</Badge>
                          <Badge variant={g.awaiting_human_review ? "warning" : "success"}>
                            {g.review_status_label}
                          </Badge>
                        </div>
                      </div>

                      <p className="break-words text-sm text-foreground">{g.ai_summary || g.complaint_text}</p>
                      <p className="text-[11px] text-muted-foreground">
                        <strong>AI Estimate:</strong> Sentiment={g.sentiment || "N/A"} | Confidence=
                        {g.confidence !== null ? `${Math.round(g.confidence * 100)}%` : "N/A"} | SLA Breach Risk=
                        {g.breach_risk_score !== null ? `${Math.round(g.breach_risk_score * 100)}%` : "N/A"}
                      </p>
                      {g.policy_rule && (
                        <p className="break-words rounded bg-muted/60 px-2 py-1 text-[11px] text-muted-foreground">
                          <strong>Policy Gate:</strong> {g.policy_rule}
                        </p>
                      )}
                    </CardContent>
                  </Card>
                ))
              )}
            </div>
          </div>

          {/* Right: Grievance Detail & Officer Action */}
          <div className="min-w-0 lg:col-span-5">
            {!detail ? (
              <Card>
                <CardContent className="p-6 text-sm text-muted-foreground">
                  {t(lang, "selectPrompt")}
                </CardContent>
              </Card>
            ) : (
              <Card>
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <CardTitle className="font-mono text-base">{detail.grievance.grievance_code}</CardTitle>
                    <Badge variant={detail.grievance.awaiting_human_review ? "warning" : "success"}>
                      {detail.grievance.review_status_label}
                    </Badge>
                  </div>
                  <p className="text-[11px] text-muted-foreground">{detail.grievance.ai_disclaimer}</p>
                </CardHeader>
                <CardContent className="space-y-4 text-xs">
                  <div>
                    <p className="font-medium text-muted-foreground">Citizen Complaint</p>
                    <p className="mt-1 break-words text-sm text-foreground">{detail.grievance.complaint_text}</p>
                  </div>

                  {(detail.grievance.ai_status === "PENDING" || detail.grievance.ai_status === "FAILED") && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-red-200 bg-red-50 p-2.5 text-red-800">
                      <span>{t(lang, "aiPendingBadge")}</span>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => handleRetryAi(detail.grievance.grievance_code)}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        {t(lang, "retryAi")}
                      </Button>
                    </div>
                  )}

                  {detail.grievance.breach_risk_reason && (
                    <div className="rounded border border-amber-200 bg-amber-50 p-2 text-amber-900">
                      <div className="flex items-center gap-1 font-medium">
                        <Clock className="h-3.5 w-3.5" />
                        SLA Risk Estimate
                      </div>
                      <p className="mt-0.5 break-words">{detail.grievance.breach_risk_reason}</p>
                    </div>
                  )}

                  {detail.grievance.trace_id && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-muted/30 p-2.5">
                      <div className="min-w-0">
                        <p className="text-[11px] text-muted-foreground">Langfuse Trace</p>
                        <p className="truncate font-mono text-[11px]">{detail.grievance.trace_id}</p>
                      </div>
                      {detail.grievance.trace_url && (
                        <Button asChild size="sm" variant="outline">
                          <a href={detail.grievance.trace_url} target="_blank" rel="noreferrer">
                            <ExternalLink className="h-3.5 w-3.5" />
                            {t(lang, "openLangfuse")}
                          </a>
                        </Button>
                      )}
                    </div>
                  )}

                  {/* Officer Status Transition Form */}
                  {(TRANSITION_OPTIONS[detail.grievance.status] || []).length > 0 && (
                    <form onSubmit={handleStatusUpdate} className="space-y-2 rounded-lg border border-border p-3">
                      <p className="font-semibold text-foreground">{t(lang, "officerAction")}</p>
                      <select
                        value={nextStatus}
                        onChange={(e) => setNextStatus(e.target.value)}
                        className="w-full rounded border border-input bg-background px-2 py-1.5 text-xs"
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
                        className="w-full rounded border border-input bg-background px-2 py-1.5 text-xs"
                      />
                      <input
                        type="text"
                        value={resolutionText}
                        onChange={(e) => setResolutionText(e.target.value)}
                        placeholder="Optional resolution note"
                        className="w-full rounded border border-input bg-background px-2 py-1.5 text-xs"
                      />
                      <Button type="submit" size="sm" className="w-full">
                        {t(lang, "applyUpdate")}
                      </Button>
                      {updateMsg && <p className="text-emerald-700">{updateMsg}</p>}
                    </form>
                  )}

                  {/* Audit Logs */}
                  <div className="space-y-1.5">
                    <p className="font-semibold text-foreground">{t(lang, "auditLogTitle")}</p>
                    {detail.audit_logs.map((a, idx) => (
                      <div key={idx} className="rounded bg-muted/40 p-2 text-[11px]">
                        <div className="flex flex-wrap justify-between gap-1 font-medium">
                          <span>
                            {a.actor} · {a.action}
                          </span>
                          <span className="text-muted-foreground">{a.model || "human"}</span>
                        </div>
                        <p className="mt-0.5 break-words text-muted-foreground">{a.reasoning}</p>
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>
            )}
          </div>
        </div>
      )}
      <ToastBanner toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
