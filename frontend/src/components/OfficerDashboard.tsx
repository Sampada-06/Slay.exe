import { useEffect, useState } from "react";
import {
  Activity,
  AlertOctagon,
  Clock,
  Layers,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import {
  api,
  type DashboardStats,
  type GrievanceDetailResponse,
  type GrievanceItem,
} from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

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

export function OfficerDashboard() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [items, setItems] = useState<GrievanceItem[]>([]);
  const [filter, setFilter] = useState<"ALL" | "SENSITIVE" | "ESCALATED" | "REOPENED">("ALL");
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [detail, setDetail] = useState<GrievanceDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const [nextStatus, setNextStatus] = useState("IN_PROGRESS");
  const [reason, setReason] = useState("");
  const [resolutionText, setResolutionText] = useState("");
  const [updateMsg, setUpdateMsg] = useState<string | null>(null);

  async function loadDashboard() {
    setLoading(true);
    try {
      const [s, list] = await Promise.all([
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
      ]);
      setStats(s);
      setItems(list);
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
    <div className="space-y-6">
      {/* Real DB Metrics Strip */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">Total Grievances (DB)</p>
              <p className="text-2xl font-bold">{stats?.total_grievances ?? "—"}</p>
            </div>
            <Activity className="h-5 w-5 text-primary" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">Sensitive (Human Review)</p>
              <p className="text-2xl font-bold text-red-600">{stats?.sensitive_grievances ?? "—"}</p>
            </div>
            <ShieldAlert className="h-5 w-5 text-red-600" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">Open SLA Escalations</p>
              <p className="text-2xl font-bold text-amber-600">{stats?.open_escalations ?? "—"}</p>
            </div>
            <AlertOctagon className="h-5 w-5 text-amber-600" />
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-4">
            <div>
              <p className="text-xs text-muted-foreground">Duplicate Incident Groups</p>
              <p className="text-2xl font-bold">{stats?.duplicate_incidents ?? "—"}</p>
            </div>
            <Layers className="h-5 w-5 text-primary" />
          </CardContent>
        </Card>
      </div>

      {/* Queue + Detail Inspector */}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-2">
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
            <Button size="sm" variant="outline" onClick={loadDashboard} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </Button>
          </div>

          <div className="space-y-3">
            {items.length === 0 ? (
              <Card>
                <CardContent className="p-6 text-sm text-muted-foreground">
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
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-semibold">{g.grievance_code}</span>
                        <Badge variant="outline">{g.priority}</Badge>
                        {g.incident_code && <Badge variant="secondary">Group: {g.incident_code}</Badge>}
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <Badge variant={g.sensitive ? "destructive" : "default"}>{g.status}</Badge>
                        <Badge variant={g.awaiting_human_review ? "warning" : "success"}>
                          {g.review_status_label}
                        </Badge>
                      </div>
                    </div>

                    <p className="text-sm text-foreground">{g.ai_summary || g.complaint_text}</p>
                    <p className="text-[11px] text-muted-foreground">
                      <strong>AI Estimate:</strong> Sentiment={g.sentiment || "N/A"} | Confidence=
                      {g.confidence !== null ? `${Math.round(g.confidence * 100)}%` : "N/A"} | SLA Breach Risk=
                      {g.breach_risk_score !== null ? `${Math.round(g.breach_risk_score * 100)}%` : "N/A"}
                    </p>
                    {g.policy_rule && (
                      <p className="rounded bg-muted/60 px-2 py-1 text-[11px] text-muted-foreground">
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
        <div className="lg:col-span-5">
          {!detail ? (
            <Card>
              <CardContent className="p-6 text-sm text-muted-foreground">
                Select a grievance from the queue to inspect policy rationale, SLA risk, audit logs, and update status.
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardHeader className="pb-3">
                <div className="flex items-center justify-between">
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
                  <p className="mt-1 text-sm text-foreground">{detail.grievance.complaint_text}</p>
                </div>

                {detail.grievance.breach_risk_reason && (
                  <div className="rounded border border-amber-200 bg-amber-50 p-2 text-amber-900">
                    <div className="flex items-center gap-1 font-medium">
                      <Clock className="h-3.5 w-3.5" />
                      SLA Risk Estimate
                    </div>
                    <p className="mt-0.5">{detail.grievance.breach_risk_reason}</p>
                  </div>
                )}

                {detail.grievance.trace_id && (
                  <div className="text-[11px] text-muted-foreground">
                    Langfuse Trace ID: <span className="font-mono">{detail.grievance.trace_id}</span>
                  </div>
                )}

                {/* Officer Status Transition Form */}
                {(TRANSITION_OPTIONS[detail.grievance.status] || []).length > 0 && (
                  <form onSubmit={handleStatusUpdate} className="space-y-2 rounded-lg border border-border p-3">
                    <p className="font-semibold text-foreground">Officer Action (Validated Transition)</p>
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
                      Apply Status Update
                    </Button>
                    {updateMsg && <p className="text-emerald-700">{updateMsg}</p>}
                  </form>
                )}

                {/* Audit Logs */}
                <div className="space-y-1.5">
                  <p className="font-semibold text-foreground">Audit Log (AI_SYSTEM &amp; Officers)</p>
                  {detail.audit_logs.map((a, idx) => (
                    <div key={idx} className="rounded bg-muted/40 p-2 text-[11px]">
                      <div className="flex justify-between font-medium">
                        <span>
                          {a.actor} · {a.action}
                        </span>
                        <span className="text-muted-foreground">{a.model || "human"}</span>
                      </div>
                      <p className="mt-0.5 text-muted-foreground">{a.reasoning}</p>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
