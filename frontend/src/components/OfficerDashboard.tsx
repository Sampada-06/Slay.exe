import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  AlertOctagon,
  Bot,
  Building2,
  Camera,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Cpu,
  ExternalLink,
  FileSearch,
  GitBranch,
  Inbox,
  Layers,
  ListChecks,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
  UserCheck,
  X,
} from "lucide-react";
import {
  api,
  type AdminAiMonitoring,
  type AdminAuditLogItem,
  type DashboardStats,
  type DepartmentItem,
  type GrievanceDetailResponse,
  type GrievanceItem,
  type IncidentGroup,
  type UserSummary,
} from "@/lib/api";
import { t, type UiLang } from "@/lib/i18n";
import { Badge, statusBadgeVariant } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CardSkeleton, ToastBanner, type ToastMessage } from "@/components/ui/toast";

export type DashboardNavTab = "OVERVIEW" | "QUEUE" | "INCIDENTS" | "POLICIES" | "AUDIT" | "AI_MONITORING";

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
  user: UserSummary;
  activeNav: DashboardNavTab;
  onNavigate: (tab: DashboardNavTab) => void;
}

function riskBadgeVariant(score: number | null) {
  if (score === null) return "neutral" as const;
  if (score >= 0.7) return "destructive" as const;
  if (score >= 0.45) return "warning" as const;
  return "success" as const;
}

function getHandlingStatus(g: GrievanceItem): {
  mode: "AI_HANDLED" | "NEEDS_HUMAN" | "PENDING";
  label: string;
  reason: string;
} {
  if (g.sensitive || g.identity_hiding) {
    return {
      mode: "NEEDS_HUMAN",
      label: "Needs Human",
      reason: g.identity_hiding
        ? "Identity-hiding case — never auto-resolved by AI."
        : "Sensitive case — never auto-resolved or closed by AI.",
    };
  }
  if (g.status === "DISPUTED" || g.status === "REOPENED") {
    return {
      mode: "NEEDS_HUMAN",
      label: "Needs Human",
      reason: "Citizen disputed the update — reopened for human review.",
    };
  }
  if (g.policy_decision === "AUTO_RESOLVE_ELIGIBLE") {
    return {
      mode: "AI_HANDLED",
      label: g.security_flagged ? "AI Handled (Guarded)" : "AI Handled",
      reason: g.security_flagged
        ? "Blocked an unauthorized instruction; routine complaint drafted by AI for citizen confirmation."
        : "Routine, high-confidence case — AI matched past cases, routed it, and drafted an update for citizen confirmation.",
    };
  }
  if (g.policy_decision === "HUMAN_REVIEW") {
    const rule = g.policy_rule || "";
    const reason = rule.includes("MISSING_LOCATION")
      ? "Location (taluka) is missing — officer must confirm before routing."
      : rule.includes("UNKNOWN_CATEGORY")
      ? "Category is unclear — officer must classify this complaint."
      : rule.includes("LOW_CONFIDENCE")
      ? "AI confidence is below threshold — held for officer verification."
      : rule.includes("EMBEDDING_FAILED")
      ? "Similarity search was temporarily unavailable — held safely for human review."
      : "Flagged by policy rules for human officer review.";
    return { mode: "NEEDS_HUMAN", label: "Needs Human", reason };
  }
  return {
    mode: "PENDING",
    label: "Pending",
    reason: "Waiting for pipeline or manual triage.",
  };
}

function formatShortTime(iso: string | null): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function OfficerDashboard({ lang, user, activeNav, onNavigate }: OfficerDashboardProps) {
  const isAdmin = user.role === "admin";

  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [items, setItems] = useState<GrievanceItem[]>([]);
  const [incidents, setIncidents] = useState<IncidentGroup[]>([]);
  const [departments, setDepartments] = useState<DepartmentItem[]>([]);
  const [auditLogs, setAuditLogs] = useState<AdminAuditLogItem[]>([]);
  const [auditFilter, setAuditFilter] = useState<"all" | "ai" | "human">("all");
  const [aiMonitoring, setAiMonitoring] = useState<AdminAiMonitoring | null>(null);
  const [policyData, setPolicyData] = useState<{
    active_version: string;
    active_sequence_num: number;
    available_presets: string[];
    versions: Array<{
      id: number;
      version: string;
      sequence_num: number;
      description: string;
      status: string;
      error_message: string | null;
      applied_by: string;
      applied_at: string;
    }>;
  } | null>(null);
  const [policyMsg, setPolicyMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [hotspots, setHotspots] = useState<Awaited<ReturnType<typeof api.getHotspots>> | null>(null);
  const [linkedTasks, setLinkedTasks] = useState<Awaited<ReturnType<typeof api.listTasks>>>([]);
  const [verifications, setVerifications] = useState<Awaited<ReturnType<typeof api.listVerifications>>>([]);
  const [citizenBeforePhoto, setCitizenBeforePhoto] = useState<{
    filename: string;
    data_url: string;
  } | null>(null);
  const [beforeFile, setBeforeFile] = useState<File | null>(null);
  const [afterFile, setAfterFile] = useState<File | null>(null);
  const [beforeLat, setBeforeLat] = useState("");
  const [beforeLon, setBeforeLon] = useState("");
  const [afterLat, setAfterLat] = useState("");
  const [afterLon, setAfterLon] = useState("");
  const [verifyingPhotos, setVerifyingPhotos] = useState(false);

  const [filter, setFilter] = useState<"ALL" | "SENSITIVE" | "ESCALATED" | "REOPENED">("ALL");
  const [deptFilter, setDeptFilter] = useState<string>("");
  const [selectedCode, setSelectedCode] = useState<string | null>(null);
  const [detail, setDetail] = useState<GrievanceDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [scanMsg, setScanMsg] = useState<string | null>(null);
  const [toast, setToast] = useState<ToastMessage | null>(null);

  const [nextStatus, setNextStatus] = useState("IN_PROGRESS");
  const [reason, setReason] = useState("");
  const [resolutionText, setResolutionText] = useState("");
  const [updateMsg, setUpdateMsg] = useState<string | null>(null);
  const [showManualAction, setShowManualAction] = useState(false);
  const [showTasksPanel, setShowTasksPanel] = useState(false);
  const [showPhotoPanel, setShowPhotoPanel] = useState(false);
  const [showGpsFields, setShowGpsFields] = useState(false);
  const [assignDeptId, setAssignDeptId] = useState("");
  const [assigningDept, setAssigningDept] = useState(false);
  const [verifyingHuman, setVerifyingHuman] = useState(false);
  const [showFullForm, setShowFullForm] = useState(false);
  const [workers, setWorkers] = useState<Awaited<ReturnType<typeof api.listWorkers>>>([]);
  const [dispatchState, setDispatchState] = useState<Awaited<ReturnType<typeof api.getGrievanceDispatch>> | null>(null);
  const [dispatchBusy, setDispatchBusy] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  async function loadCore() {
    setLoading(true);
    try {
      const [s, list, incs, hs, wrks] = await Promise.all([
        api.dashboardStats(),
        api.listGrievances(
          activeNav === "OVERVIEW"
            ? undefined
            : {
                sensitive: filter === "SENSITIVE" ? true : undefined,
                status: filter === "ESCALATED" ? "ESCALATED" : filter === "REOPENED" ? "REOPENED" : undefined,
                department_id: isAdmin && deptFilter ? deptFilter : undefined,
              }
        ),
        api.listIncidents(),
        api.getHotspots().catch(() => null),
        api.listWorkers().catch(() => []),
      ]);
      setStats(s);
      setItems(list);
      setIncidents(incs);
      if (hs) setHotspots(hs);
      setWorkers(wrks);
    } catch (err) {
      console.error("Dashboard load error:", err);
      setToast({ kind: "error", text: "Could not load dashboard data. Please refresh." });
    } finally {
      setLoading(false);
    }
  }

  async function loadAdminExtras() {
    if (!isAdmin) return;
    try {
      if (activeNav === "AUDIT") {
        const logs = await api.adminAuditLogs(auditFilter);
        setAuditLogs(logs);
      } else if (activeNav === "AI_MONITORING") {
        const mon = await api.adminAiMonitoring();
        setAiMonitoring(mon);
      } else if (activeNav === "POLICIES") {
        const pv = await api.listPolicyVersions();
        setPolicyData(pv);
      }
    } catch (err) {
      console.error("Admin panel load error:", err);
      setToast({ kind: "error", text: "Could not load supervisor panel." });
    }
  }

  async function handleApplyPolicy(preset: string) {
    setPolicyMsg(null);
    try {
      const res = await api.applyPolicyPreset(preset);
      setPolicyMsg({ kind: "ok", text: res.message });
      setToast({ kind: "success", text: res.message });
      await Promise.all([loadAdminExtras(), loadCore()]);
    } catch (err) {
      const raw = err instanceof Error ? err.message : "Policy update rejected.";
      let friendly = raw;
      try {
        const parsed = JSON.parse(raw) as { message?: string; errors?: string[] };
        if (parsed.errors?.length) {
          friendly = `${parsed.message || "Rejected"}: ${parsed.errors.join(" | ")}`;
        }
      } catch {
        // keep raw text
      }
      setPolicyMsg({ kind: "err", text: friendly });
      setToast({ kind: "error", text: "Policy update rejected — previous rules kept active." });
      await loadAdminExtras();
    }
  }

  async function loadDetail(code: string) {
    setSelectedCode(code);
    setUpdateMsg(null);
    try {
      const [d, tks, vers, bp, disp] = await Promise.all([
        api.getGrievanceDetail(code),
        api.listTasks(code).catch(() => []),
        api.listVerifications(code).catch(() => []),
        api.getBeforePhoto(code).catch(() => ({ before_photo: null })),
        api.getGrievanceDispatch(code).catch(() => null),
      ]);
      setDetail(d);
      setLinkedTasks(tks);
      setVerifications(vers);
      setDispatchState(disp);
      setCitizenBeforePhoto(bp?.before_photo ? { filename: bp.before_photo.filename, data_url: bp.before_photo.data_url } : null);
      setShowTasksPanel(tks.length > 0);
      setShowPhotoPanel(vers.length > 0 || Boolean(bp?.before_photo));
      setShowGpsFields(false);
      setShowFullForm(false);
      setAssignDeptId(d.grievance.department_id || "");
      const options = TRANSITION_OPTIONS[d.grievance.status] || [];
      setNextStatus(options[0] || "IN_PROGRESS");
      // Option A: collapse manual form for Admin (Supervisor Override) and for routine RESOLUTION_SUBMITTED cases.
      const isRoutineAutoResolved =
        d.grievance.status === "RESOLUTION_SUBMITTED" &&
        !d.grievance.sensitive &&
        !d.grievance.identity_hiding;
      setShowManualAction(!isAdmin && !isRoutineAutoResolved);
    } catch (err) {
      console.error("Detail load error:", err);
      setToast({ kind: "error", text: "Could not load grievance details." });
    }
  }

  useEffect(() => {
    if (isAdmin) {
      api.listDepartments().then(setDepartments).catch(() => {});
    }
  }, [isAdmin]);

  useEffect(() => {
    loadCore();
  }, [filter, deptFilter, user.id, activeNav]);

  // Live 1s countdown while a worker offer is active; auto-reloads when timer expires!
  useEffect(() => {
    const active = dispatchState?.current;
    if (!active || active.status !== "OFFERED" || !selectedCode) return;
    const id = window.setInterval(() => {
      const now = Date.now();
      setNowMs(now);
      const exp = new Date(active.offer_expires_at).getTime();
      if (now >= exp) {
        window.clearInterval(id);
        api
          .getGrievanceDispatch(selectedCode)
          .then((res) => {
            setDispatchState(res);
            void loadCore();
            if (res.current?.status === "OFFERED") {
              setToast({ kind: "success", text: `Timer expired — passed to ${res.current.worker_name}.` });
            }
          })
          .catch(() => {});
      }
    }, 1000);
    return () => window.clearInterval(id);
  }, [dispatchState?.current?.id, dispatchState?.current?.status, selectedCode]);

  useEffect(() => {
    const onFocus = () => {
      if (document.visibilityState === "visible") {
        loadCore();
      }
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, [filter, deptFilter, user.id, isAdmin, activeNav]);

  useEffect(() => {
    loadAdminExtras();
  }, [activeNav, auditFilter, isAdmin]);

  async function handleRunSilenceScan() {
    if (!isAdmin) return;
    setScanMsg(null);
    try {
      const res = await api.runSilenceScan(0.0);
      const msg =
        `Silent-citizen check: ${res.reminded_grievance_count} reminder(s), ` +
        `${res.urgent_flagged_codes.length} urgent flagged for human review, ` +
        `${res.reminded_draft_count} draft reminder(s). No cases auto-closed.`;
      setScanMsg(msg);
      setToast({ kind: "success", text: msg });
      await loadCore();
    } catch (err) {
      console.error("Silence scan error:", err);
      setToast({ kind: "error", text: "Silent-citizen check failed." });
    }
  }

  async function handleRunSlaScan(advanceHours = 0) {
    if (!isAdmin) return;
    setScanMsg(null);
    try {
      const res = await api.runSlaScan(24.0, advanceHours);
      const label = advanceHours > 0 ? `Simulated +${advanceHours}h SLA check` : "Pre-breach SLA scan";
      const msg =
        res.escalated_count > 0
          ? `${label} escalated ${res.escalated_count} case(s) up one level.`
          : `${label} complete: no new missed/near deadlines.`;
      setScanMsg(msg);
      setToast({ kind: "success", text: msg });
      await loadCore();
    } catch (err) {
      console.error("SLA scan error:", err);
      setToast({ kind: "error", text: "SLA scan could not complete." });
    }
  }

  async function handleRetryAi(code: string) {
    setUpdateMsg(null);
    try {
      const res = await api.retryGrievanceAi(code);
      const msg = `Retried AI for ${code}: ${res.grievance.status}`;
      setUpdateMsg(msg);
      setToast({ kind: "success", text: msg });
      await Promise.all([loadCore(), loadDetail(code)]);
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
      const msg = `Updated ${selectedCode} → ${nextStatus}`;
      setUpdateMsg(msg);
      setToast({ kind: "success", text: msg });
      await Promise.all([loadCore(), loadDetail(selectedCode)]);
    } catch (err) {
      console.error("Status update error:", err);
      setUpdateMsg("Status transition could not be applied.");
      setToast({ kind: "error", text: "Status transition could not be applied." });
    }
  }

  // Metric cards shared by Officer (dept-scoped) and Admin Overview (all depts) — all 4 clickable!
  const openFilteredQueue = (targetFilter: "ALL" | "SENSITIVE" | "ESCALATED") => {
    setDeptFilter("");
    setFilter(targetFilter);
    onNavigate("QUEUE");
  };

  const openDuplicateGroups = () => {
    const scrollToIncidents = () => {
      document.getElementById("incident-groups-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    if (isAdmin && activeNav !== "OVERVIEW") {
      onNavigate("OVERVIEW");
      setTimeout(scrollToIncidents, 120);
    } else if (!isAdmin && activeNav !== "INCIDENTS") {
      onNavigate("INCIDENTS");
    } else {
      scrollToIncidents();
    }
  };

  const metricCards = (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Card
        role="button"
        tabIndex={0}
        onClick={() => openFilteredQueue("ALL")}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openFilteredQueue("ALL");
          }
        }}
        className="cursor-pointer border-slate-200/70 shadow-sm transition-all hover:-translate-y-0.5 hover:border-indigo-300 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
      >
        <CardContent className="flex items-center justify-between p-5">
          <div>
            <p className="text-xs font-medium text-slate-500">
              {isAdmin ? t(lang, "totalGrievances") : "Department Cases"}
            </p>
            <p className="mt-1 text-3xl font-bold tracking-tight text-slate-900">
              {stats?.total_grievances ?? "—"}
            </p>
            <p className="mt-1 text-[10px] font-semibold text-indigo-700">View all →</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-indigo-50 text-indigo-800">
            <Activity className="h-5 w-5" />
          </div>
        </CardContent>
      </Card>

      <Card
        role="button"
        tabIndex={0}
        onClick={() => openFilteredQueue("SENSITIVE")}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openFilteredQueue("SENSITIVE");
          }
        }}
        className="cursor-pointer border-slate-200/70 shadow-sm transition-all hover:-translate-y-0.5 hover:border-red-300 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500"
      >
        <CardContent className="flex items-center justify-between p-5">
          <div>
            <p className="text-xs font-medium text-slate-500">{t(lang, "sensitiveCount")}</p>
            <p className="mt-1 text-3xl font-bold tracking-tight text-red-700">
              {stats?.sensitive_grievances ?? "—"}
            </p>
            <p className="mt-1 text-[10px] font-semibold text-red-700">View sensitive →</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-red-50 text-red-600">
            <ShieldAlert className="h-5 w-5" />
          </div>
        </CardContent>
      </Card>

      <Card
        role="button"
        tabIndex={0}
        onClick={() => openFilteredQueue("ESCALATED")}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openFilteredQueue("ESCALATED");
          }
        }}
        className="cursor-pointer border-slate-200/70 shadow-sm transition-all hover:-translate-y-0.5 hover:border-amber-300 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-500"
      >
        <CardContent className="flex items-center justify-between p-5">
          <div>
            <p className="text-xs font-medium text-slate-500">{t(lang, "openEscalations")}</p>
            <p className="mt-1 text-3xl font-bold tracking-tight text-amber-700">
              {stats?.open_escalations ?? "—"}
            </p>
            <p className="mt-1 text-[10px] font-semibold text-amber-700">View escalated →</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-amber-50 text-amber-700">
            <AlertOctagon className="h-5 w-5" />
          </div>
        </CardContent>
      </Card>

      <Card
        role="button"
        tabIndex={0}
        onClick={openDuplicateGroups}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            openDuplicateGroups();
          }
        }}
        className="cursor-pointer border-slate-200/70 shadow-sm transition-all hover:-translate-y-0.5 hover:border-teal-300 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-500"
      >
        <CardContent className="flex items-center justify-between p-5">
          <div>
            <p className="text-xs font-medium text-slate-500">{t(lang, "duplicateGroups")}</p>
            <p className="mt-1 text-3xl font-bold tracking-tight text-teal-800">
              {stats?.duplicate_incidents ?? "—"}
            </p>
            <p className="mt-1 text-[10px] font-semibold text-teal-700">View groups →</p>
          </div>
          <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-teal-50 text-teal-700">
            <Layers className="h-5 w-5" />
          </div>
        </CardContent>
      </Card>
    </div>
  );

  const escalationStrip = stats && stats.open_escalations > 0 && (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-xs text-amber-950">
      <div className="flex items-center gap-2.5">
        <AlertOctagon className="h-4 w-4 shrink-0 text-amber-700" />
        <span className="font-semibold">
          {stats.open_escalations} open SLA escalation(s) need attention before deadline breach.
        </span>
      </div>
      <Button
        size="sm"
        variant="outline"
        onClick={() => {
          onNavigate("QUEUE");
          setFilter("ESCALATED");
        }}
        className="h-8 rounded-lg border-amber-300 bg-white text-xs font-semibold text-amber-900 hover:bg-amber-100"
      >
        View Escalated
      </Button>
    </div>
  );

  const queueTable = (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {(["ALL", "SENSITIVE", "ESCALATED", "REOPENED"] as const).map((f) => (
            <Button
              key={f}
              size="sm"
              variant={filter === f ? "default" : "outline"}
              onClick={() => setFilter(f)}
              className={`h-8 rounded-lg text-xs font-semibold ${
                filter === f ? "bg-indigo-800 text-white hover:bg-indigo-900" : ""
              }`}
            >
              {f}
            </Button>
          ))}
          {isAdmin && departments.length > 0 && (
            <select
              aria-label="Filter by department"
              value={deptFilter}
              onChange={(e) => setDeptFilter(e.target.value)}
              className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700 focus:border-indigo-600 focus:outline-none"
            >
              <option value="">All departments</option>
              {departments.map((d) => (
                <option key={d.department_id} value={d.department_id}>
                  {d.department_name} ({d.department_id})
                </option>
              ))}
            </select>
          )}
        </div>

        <Button
          size="sm"
          variant="outline"
          onClick={loadCore}
          disabled={loading}
          className="h-8 rounded-lg text-xs"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          {t(lang, "refresh")}
        </Button>
      </div>

      <Card className="overflow-hidden border-slate-200/70 shadow-sm">
        {loading && items.length === 0 ? (
          <CardContent className="p-5">
            <CardSkeleton rows={4} />
          </CardContent>
        ) : items.length === 0 ? (
          <CardContent className="flex flex-col items-center justify-center p-10 text-center">
            <Inbox className="mb-2 h-8 w-8 text-slate-400" />
            <p className="text-sm font-medium text-slate-600">
              {isAdmin
                ? "No grievances match this filter."
                : "No grievances assigned to your department match this filter."}
            </p>
          </CardContent>
        ) : (
          <div className="max-h-[560px] overflow-auto">
            <table className="w-full min-w-[740px] border-collapse text-left text-xs">
              <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50/95 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Grievance</th>
                  <th className="px-4 py-3">Summary (Estimate)</th>
                  {isAdmin && <th className="px-4 py-3">Department</th>}
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Confidence</th>
                  <th className="px-4 py-3">SLA Risk</th>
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
                    <td className="px-4 py-3.5 align-top">
                      <p className="font-mono font-semibold text-slate-900">{g.grievance_code}</p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {g.broad_location_taluka || "Unknown taluka"} · {g.priority}
                      </p>
                      {g.incident_code && (
                        <Badge variant="default" className="mt-1 font-mono text-[10px]">
                          {g.incident_code}
                        </Badge>
                      )}
                    </td>
                    <td className="max-w-[290px] px-4 py-3.5 align-top">
                      <p className="line-clamp-2 break-words text-slate-800">
                        {g.ai_summary || g.complaint_text}
                      </p>
                    </td>
                    {isAdmin && (
                      <td className="px-4 py-3.5 align-top text-slate-600">
                        {g.department_name || g.department_id || "Human Triage"}
                      </td>
                    )}
                    <td className="px-4 py-3.5 align-top">
                      {(() => {
                        const handling = getHandlingStatus(g);
                        return (
                          <div className="flex flex-col items-start gap-1">
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                handling.mode === "AI_HANDLED"
                                  ? "bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200"
                                  : handling.mode === "NEEDS_HUMAN"
                                  ? "bg-amber-50 text-amber-900 ring-1 ring-amber-200"
                                  : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {handling.mode === "AI_HANDLED" ? (
                                <Bot className="h-3 w-3" />
                              ) : handling.mode === "NEEDS_HUMAN" ? (
                                <ShieldAlert className="h-3 w-3" />
                              ) : (
                                <Clock className="h-3 w-3" />
                              )}
                              {handling.label}
                            </span>
                            <Badge variant={statusBadgeVariant(g.status)}>{g.status}</Badge>
                            {g.security_flagged && (
                              <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-orange-700">
                                <ShieldAlert className="h-3 w-3" />
                                Injection blocked
                              </span>
                            )}
                          </div>
                        );
                      })()}
                    </td>
                    <td className="px-4 py-3.5 align-top">
                      <Badge variant="neutral">
                        {g.confidence !== null ? `${Math.round(g.confidence * 100)}%` : "—"}
                      </Badge>
                    </td>
                    <td className="px-4 py-3.5 align-top">
                      <Badge variant={riskBadgeVariant(g.breach_risk_score)}>
                        {g.breach_risk_score !== null ? `${Math.round(g.breach_risk_score * 100)}%` : "—"}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );

  const incidentCards = (
    <div className="space-y-3">
      {incidents.length === 0 ? (
        <Card className="border-slate-200/70">
          <CardContent className="flex flex-col items-center justify-center p-10 text-center">
            <Layers className="mb-2 h-8 w-8 text-slate-400" />
            <p className="text-sm font-medium text-slate-600">No related incident groups recorded yet.</p>
          </CardContent>
        </Card>
      ) : (
        incidents.map((inc) => (
          <Card key={inc.incident_code} className="border-slate-200/70 shadow-sm">
            <CardHeader className="pb-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle className="font-mono text-sm">
                  {inc.incident_code} · {inc.broad_location_taluka || "District"}
                </CardTitle>
                <Badge variant="default">{inc.grievance_count} linked</Badge>
              </div>
              <p className="text-xs text-slate-500">{inc.title}</p>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {inc.grievances.map((g) => (
                <div
                  key={g.grievance_code}
                  onClick={() => loadDetail(g.grievance_code)}
                  className="flex cursor-pointer flex-wrap items-center justify-between gap-2 rounded-xl bg-slate-50/80 p-3 transition-colors hover:bg-indigo-50/50"
                >
                  <div className="min-w-0">
                    <span className="font-mono font-semibold text-slate-900">{g.grievance_code}</span>
                    <p className="mt-0.5 line-clamp-1 break-words text-slate-600">{g.complaint_text}</p>
                  </div>
                  <Badge variant={statusBadgeVariant(g.status)}>{g.status}</Badge>
                </div>
              ))}
            </CardContent>
          </Card>
        ))
      )}
    </div>
  );

  return (
    <div className="min-w-0 space-y-6">
      {/* Officer Role Scope Banner (no admin panels shown) */}
      {!isAdmin && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-white px-5 py-3.5 shadow-sm ring-1 ring-slate-200/70">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal-50 text-teal-700">
              <Building2 className="h-4 w-4" />
            </div>
            <div>
              <h1 className="text-sm font-bold text-slate-900">
                {user.department_name || user.department_id || "Assigned Department"}
              </h1>
              <p className="text-xs text-slate-500">
                Showing only {user.department_name || user.department_id} cases. Other departments appear in Admin.
              </p>
            </div>
          </div>
          <Badge variant="secondary" className="font-mono">
            Dept {user.department_id || "—"}
          </Badge>
        </div>
      )}

      {/* VIEW 1: OFFICER (QUEUE or INCIDENTS) */}
      {!isAdmin && (
        <>
          {metricCards}
          {workers.length > 0 && (
            <Card className="border-slate-200/70 shadow-sm">
              <CardHeader className="pb-2.5">
                <CardTitle className="flex items-center justify-between text-sm">
                  <span>Field Workers (click status to toggle)</span>
                  <Badge variant="success">
                    {workers.filter((w) => w.status === "AVAILABLE").length} available
                  </Badge>
                </CardTitle>
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2">
                {workers.map((w) => {
                  const next =
                    w.status === "AVAILABLE" ? "BUSY" : w.status === "BUSY" ? "OFFLINE" : "AVAILABLE";
                  return (
                    <button
                      key={w.id}
                      type="button"
                      onClick={async () => {
                        try {
                          await api.updateWorkerStatus(w.id, next);
                          const refreshed = await api.listWorkers();
                          setWorkers(refreshed);
                        } catch {
                          setToast({ kind: "error", text: "Could not update worker status." });
                        }
                      }}
                      className={`inline-flex items-center gap-2 rounded-xl px-3 py-1.5 text-xs font-medium ring-1 transition-colors ${
                        w.status === "AVAILABLE"
                          ? "bg-emerald-50 text-emerald-900 ring-emerald-200 hover:bg-emerald-100"
                          : w.status === "BUSY"
                          ? "bg-amber-50 text-amber-900 ring-amber-200 hover:bg-amber-100"
                          : "bg-slate-100 text-slate-600 ring-slate-200 hover:bg-slate-200"
                      }`}
                    >
                      <span className="font-semibold">{w.name}</span>
                      <span className="rounded-full bg-white/80 px-1.5 py-0.5 text-[10px] font-bold">
                        {w.status}
                      </span>
                      <span className="text-[10px] opacity-70">{w.completed_count} done</span>
                    </button>
                  );
                })}
              </CardContent>
            </Card>
          )}
          {escalationStrip}
          {activeNav === "INCIDENTS" ? incidentCards : queueTable}
        </>
      )}

      {/* VIEW 2: ADMIN — OVERVIEW */}
      {isAdmin && activeNav === "OVERVIEW" && (
        <>
          {metricCards}
          {escalationStrip}

          {/* Admin-only: Department Bottleneck Insights + Run Pre-Breach SLA Scan */}
          <Card className="border-slate-200/70 shadow-sm">
            <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-3">
              <CardTitle className="flex items-center gap-2 text-base">
                <TrendingUp className="h-4 w-4 text-teal-700" />
                {t(lang, "bottlenecksTitle")}
              </CardTitle>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={handleRunSilenceScan}
                  className="h-8 rounded-lg border-teal-200 text-xs font-semibold text-teal-800 hover:bg-teal-50"
                >
                  <Bot className="h-3.5 w-3.5" />
                  Run Silent-Citizen Check
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleRunSlaScan(0)}
                  className="h-8 rounded-lg border-indigo-200 text-xs font-semibold text-indigo-800 hover:bg-indigo-50"
                >
                  <Clock className="h-3.5 w-3.5" />
                  {t(lang, "runSlaScan")}
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleRunSlaScan(72)}
                  className="h-8 rounded-lg border-amber-300 bg-amber-50/70 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                >
                  <AlertOctagon className="h-3.5 w-3.5" />
                  Simulate +3d Clock
                </Button>
              </div>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              {scanMsg && (
                <div className="rounded-xl bg-amber-50 px-3.5 py-2.5 font-medium text-amber-900">
                  {scanMsg}
                </div>
              )}
              {!stats || stats.department_bottlenecks.length === 0 ? (
                <p className="text-slate-500">No department bottlenecks detected yet.</p>
              ) : (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {stats.department_bottlenecks.map((b) => (
                    <div key={b.department_id} className="rounded-xl bg-slate-50/80 p-3.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900">{b.department_name}</span>
                        <Badge variant={b.open_count > 0 ? "warning" : "neutral"}>
                          {b.open_count} open
                        </Badge>
                      </div>
                      <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600">{b.insight}</p>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Admin-only: Executive "Needs Attention" queue (routine cases stay with Department Officers) */}
          {(() => {
            const attentionItems = items.filter(
              (g) =>
                !g.department_id ||
                g.sensitive ||
                g.identity_hiding ||
                g.status === "ESCALATED" ||
                g.status === "REOPENED" ||
                g.status === "DISPUTED"
            );
            return (
              <Card className="border-amber-200/80 shadow-sm">
                <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-3">
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <ShieldAlert className="h-4 w-4 text-amber-600" />
                      Needs Supervisor Attention ({attentionItems.length})
                    </CardTitle>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Only sensitive, escalated, disputed, or unassigned cases. Routine cases are handled by each department.
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => onNavigate("QUEUE")}
                    className="h-8 rounded-lg text-xs"
                  >
                    View All ({stats?.total_grievances ?? items.length})
                  </Button>
                </CardHeader>
                <CardContent className="space-y-2 text-xs">
                  {loading && items.length === 0 ? (
                    <CardSkeleton rows={3} />
                  ) : attentionItems.length === 0 ? (
                    <p className="rounded-xl bg-emerald-50/70 py-4 text-center font-medium text-emerald-800">
                      All clear — no sensitive, escalated, or unassigned cases need supervisor action right now.
                    </p>
                  ) : (
                    attentionItems.slice(0, 6).map((g) => (
                      <div
                        key={g.grievance_code}
                        onClick={() => loadDetail(g.grievance_code)}
                        className="flex cursor-pointer flex-wrap items-center justify-between gap-2 rounded-xl bg-amber-50/50 p-3 ring-1 ring-amber-200/60 transition-colors hover:bg-amber-50"
                      >
                        <div className="min-w-0 flex-1">
                          <p className="line-clamp-1 font-semibold text-slate-900">
                            {g.ai_summary || g.complaint_text}
                          </p>
                          <p className="mt-0.5 text-[11px] text-slate-600">
                            <span className="font-mono">{g.grievance_code}</span> ·{" "}
                            {g.department_name || g.department_id || "Unassigned"} ·{" "}
                            {g.broad_location_taluka || "Unknown taluka"}
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <Badge variant={statusBadgeVariant(g.status)}>{g.status}</Badge>
                        </div>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>
            );
          })()}

          {/* Admin-only: Complaints Grouped by Department (Single-Dashboard View) */}
          {items.length > 0 && (() => {
            const grouped = new Map<string, { id: string; name: string; rows: GrievanceItem[] }>();
            for (const g of items) {
              const key = g.department_id || "UNASSIGNED";
              const name = g.department_name || g.department_id || "Human Triage (Unassigned)";
              if (!grouped.has(key)) {
                grouped.set(key, { id: key, name, rows: [] });
              }
              grouped.get(key)!.rows.push(g);
            }
            const sections = Array.from(grouped.values()).sort((a, b) => {
              if (a.id === "UNASSIGNED") return -1;
              if (b.id === "UNASSIGNED") return 1;
              return b.rows.length - a.rows.length;
            });

            return (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="flex items-center gap-2 text-sm font-bold text-slate-800">
                    <Building2 className="h-4 w-4 text-indigo-700" />
                    Complaints by Department ({sections.length})
                  </h2>
                  <span className="text-[11px] text-slate-500">
                    Manage every department from this single dashboard
                  </span>
                </div>
                <div className="grid gap-4 lg:grid-cols-2">
                  {sections.map((sec) => {
                    const humanCount = sec.rows.filter((r) => getHandlingStatus(r).mode === "NEEDS_HUMAN").length;
                    return (
                      <Card
                        key={sec.id}
                        className={`shadow-sm ${
                          sec.id === "UNASSIGNED"
                            ? "border-amber-200 bg-amber-50/30"
                            : "border-slate-200/70"
                        }`}
                      >
                        <CardHeader className="flex flex-row items-center justify-between gap-2 pb-2.5">
                          <div className="min-w-0">
                            <CardTitle className="truncate text-sm">{sec.name}</CardTitle>
                            <p className="text-[11px] text-slate-500">
                              {sec.id === "UNASSIGNED" ? "Needs department assignment" : `Dept ID: ${sec.id}`}
                            </p>
                          </div>
                          <div className="flex shrink-0 items-center gap-1.5">
                            {humanCount > 0 && (
                              <Badge variant="warning">{humanCount} human</Badge>
                            )}
                            <Badge variant="neutral">{sec.rows.length}</Badge>
                          </div>
                        </CardHeader>
                        <CardContent className="space-y-2 text-xs">
                          {sec.rows.slice(0, 4).map((g) => {
                            const handling = getHandlingStatus(g);
                            return (
                              <div
                                key={g.grievance_code}
                                onClick={() => loadDetail(g.grievance_code)}
                                className="flex cursor-pointer items-center justify-between gap-2 rounded-xl bg-white p-2.5 ring-1 ring-slate-200/60 transition-colors hover:bg-indigo-50/40"
                              >
                                <div className="min-w-0 flex-1">
                                  <p className="line-clamp-1 font-medium text-slate-900">
                                    {g.ai_summary || g.complaint_text}
                                  </p>
                                  <p className="mt-0.5 text-[10px] text-slate-500">
                                    <span className="font-mono">{g.grievance_code}</span> ·{" "}
                                    {g.broad_location_taluka || "Unknown taluka"}
                                  </p>
                                </div>
                                <div className="flex shrink-0 items-center gap-1">
                                  <span
                                    className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                      handling.mode === "AI_HANDLED"
                                        ? "bg-emerald-50 text-emerald-800"
                                        : handling.mode === "NEEDS_HUMAN"
                                        ? "bg-amber-50 text-amber-900"
                                        : "bg-slate-100 text-slate-600"
                                    }`}
                                  >
                                    {handling.mode === "AI_HANDLED" ? "AI" : "Human"}
                                  </span>
                                  <Badge variant={statusBadgeVariant(g.status)}>{g.status}</Badge>
                                </div>
                              </div>
                            );
                          })}
                          {sec.rows.length > 4 && (
                            <button
                              type="button"
                              onClick={() => {
                                setDeptFilter(sec.id === "UNASSIGNED" ? "" : sec.id);
                                onNavigate("QUEUE");
                              }}
                              className="w-full rounded-lg py-1 text-center text-[11px] font-semibold text-indigo-700 hover:bg-indigo-50"
                            >
                              View all {sec.rows.length} in queue →
                            </button>
                          )}
                        </CardContent>
                      </Card>
                    );
                  })}
                </div>
              </div>
            );
          })()}

          {/* Incident Groups summary on Admin Overview */}
          <div id="incident-groups-section" className="scroll-mt-20 space-y-3">
            <h2 className="text-sm font-bold text-slate-800">{t(lang, "incidentsTab")}</h2>
            {incidentCards}
          </div>

          {/* Extension 06: Recurring Hotspots & Possible Root Causes vs Single-Incident Clusters */}
          {hotspots && (
            <Card className="border-slate-200/70 shadow-sm">
              <CardHeader className="pb-2.5">
                <CardTitle className="flex items-center gap-2 text-base">
                  <TrendingUp className="h-4 w-4 text-orange-600" />
                  Recurring Hotspots & Possible Root Causes
                </CardTitle>
                <p className="text-xs text-slate-500">{hotspots.summary}</p>
              </CardHeader>
              <CardContent className="space-y-3 text-xs">
                {hotspots.recurring_hotspots.slice(0, 4).map((hs) => (
                  <div key={hs.hotspot_id} className="space-y-1.5 rounded-xl bg-orange-50/70 p-3.5 ring-1 ring-orange-200/70">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-orange-950">
                        {hs.locality}, {hs.taluka} · {hs.categories.join(" + ")}
                      </span>
                      <Badge variant="warning">
                        {hs.episode_count} separate episodes · {hs.span_days}d span
                      </Badge>
                    </div>
                    <p className="text-orange-900">{hs.possible_root_cause}</p>
                    <p className="text-[11px] font-medium text-teal-900">
                      Recommended: {hs.recommended_action}
                    </p>
                    <p className="text-[11px] text-slate-600">
                      Cited: {hs.cited_cases.map((c) => `${c.id} (${c.date}, ${c.status})`).join(" · ")}
                    </p>
                    <p className="text-[10px] italic text-slate-500">{hs.uncertainty_note}</p>
                  </div>
                ))}

                {hotspots.single_incident_clusters.length > 0 && (
                  <div className="space-y-1.5 border-t border-slate-100 pt-2">
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                      Single-Incident Duplicate Clusters (NOT recurring)
                    </p>
                    {hotspots.single_incident_clusters.slice(0, 2).map((sc, i) => (
                      <div key={`${sc.taluka}-${i}`} className="rounded-xl bg-slate-50 p-3 text-[11px] text-slate-600">
                        <span className="font-semibold text-slate-800">
                          {sc.locality}, {sc.taluka} ({sc.report_count} reports in {sc.span_days}d):
                        </span>{" "}
                        {sc.explanation}
                      </div>
                    ))}
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </>
      )}

      {/* VIEW 3: ADMIN — ALL GRIEVANCES */}
      {isAdmin && (activeNav === "QUEUE" || activeNav === "INCIDENTS") && queueTable}

      {/* VIEW 3B: ADMIN — LIVE POLICY & SCHEMA CHANGES (Extension 01) */}
      {isAdmin && activeNav === "POLICIES" && (
        <div className="space-y-5">
          <Card className="border-indigo-200/70 bg-gradient-to-r from-indigo-50/70 to-teal-50/60 shadow-sm">
            <CardContent className="flex flex-wrap items-center justify-between gap-4 p-5">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-sm font-bold text-indigo-950">Live Policy & Schema Manager</p>
                  <Badge variant="default" className="font-mono">
                    Active: {policyData?.active_version || "V1"}
                  </Badge>
                </div>
                <p className="text-xs text-slate-600">
                  Apply rule & form updates in order (V2 → V3 → V4) with zero restart. Open cases keep the same ID & history and recalculate SLA from the original submission date.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {["V2", "V3", "V4"].map((p) => (
                  <Button
                    key={p}
                    size="sm"
                    onClick={() => handleApplyPolicy(p)}
                    className="h-8 rounded-lg bg-indigo-800 text-xs font-semibold text-white hover:bg-indigo-900"
                  >
                    Apply {p}
                  </Button>
                ))}
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => handleApplyPolicy("INVALID")}
                  className="h-8 rounded-lg border-red-200 bg-white text-xs font-semibold text-red-700 hover:bg-red-50"
                >
                  Test Invalid Update
                </Button>
              </div>
            </CardContent>
          </Card>

          {policyMsg && (
            <div
              className={`rounded-xl px-4 py-3 text-xs font-medium ${
                policyMsg.kind === "ok"
                  ? "bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200"
                  : "bg-red-50 text-red-900 ring-1 ring-red-200"
              }`}
            >
              {policyMsg.text}
            </div>
          )}

          <Card className="border-slate-200/70 shadow-sm">
            <CardHeader className="pb-2.5">
              <CardTitle className="text-sm">Policy Version History</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {!policyData || policyData.versions.length === 0 ? (
                <p className="py-4 text-center text-slate-500">Loading policy versions...</p>
              ) : (
                policyData.versions.map((v) => (
                  <div
                    key={v.id}
                    className={`rounded-xl p-3.5 ${
                      v.status === "ACTIVE"
                        ? "bg-emerald-50/70 ring-1 ring-emerald-200/70"
                        : v.status === "REJECTED"
                        ? "bg-red-50/70 ring-1 ring-red-200/70"
                        : "bg-slate-50/80"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-slate-900">{v.version}</span>
                        <Badge
                          variant={
                            v.status === "ACTIVE"
                              ? "success"
                              : v.status === "REJECTED"
                              ? "destructive"
                              : "neutral"
                          }
                        >
                          {v.status}
                        </Badge>
                      </div>
                      <span className="text-[11px] text-slate-500">{formatShortTime(v.applied_at)}</span>
                    </div>
                    <p className="mt-1 text-slate-700">{v.description}</p>
                    {v.error_message && (
                      <p className="mt-1 font-medium text-red-800">Rejected reason: {v.error_message}</p>
                    )}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* VIEW 4: ADMIN — AUDIT LOG VIEWER */}
      {isAdmin && activeNav === "AUDIT" && (
        <Card className="border-slate-200/70 shadow-sm">
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <FileSearch className="h-4 w-4 text-indigo-700" />
              {t(lang, "auditLogTitle")}
            </CardTitle>
            <div className="flex items-center gap-1.5">
              {(
                [
                  { key: "all", label: "All" },
                  { key: "ai", label: "AI_SYSTEM" },
                  { key: "human", label: "Officers / Citizens" },
                ] as const
              ).map((opt) => (
                <Button
                  key={opt.key}
                  size="sm"
                  variant={auditFilter === opt.key ? "default" : "outline"}
                  onClick={() => setAuditFilter(opt.key)}
                  className={`h-8 rounded-lg text-xs ${
                    auditFilter === opt.key ? "bg-indigo-800 text-white" : ""
                  }`}
                >
                  {opt.label}
                </Button>
              ))}
              <Button size="sm" variant="outline" onClick={loadAdminExtras} className="h-8 rounded-lg text-xs">
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </div>
          </CardHeader>
          <CardContent className="space-y-2.5 text-xs">
            {auditLogs.length === 0 ? (
              <p className="py-8 text-center text-slate-500">No audit entries found.</p>
            ) : (
              auditLogs.map((a) => {
                const isAi = a.actor === "AI_SYSTEM";
                return (
                  <div
                    key={a.id}
                    className={`rounded-xl p-3.5 ${
                      isAi ? "bg-indigo-50/50" : "bg-teal-50/50"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`inline-flex items-center gap-1 font-semibold ${
                            isAi ? "text-indigo-900" : "text-teal-900"
                          }`}
                        >
                          {isAi ? <Bot className="h-3.5 w-3.5" /> : <UserCheck className="h-3.5 w-3.5" />}
                          {a.actor}
                        </span>
                        <span className="font-medium text-slate-700">{a.action}</span>
                        {a.grievance_code && (
                          <button
                            type="button"
                            onClick={() => loadDetail(a.grievance_code!)}
                            className="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] font-semibold text-indigo-700 shadow-sm hover:underline"
                          >
                            {a.grievance_code}
                          </button>
                        )}
                      </div>
                      <span className="text-[11px] text-slate-500">{formatShortTime(a.timestamp)}</span>
                    </div>
                    <p className="mt-1.5 break-words text-slate-700">{a.reasoning}</p>
                    {(a.model || a.confidence !== null) && (
                      <p className="mt-1 text-[11px] text-slate-500">
                        {a.model ? `Model: ${a.model}` : ""}
                        {a.confidence !== null ? ` · Confidence: ${Math.round(a.confidence * 100)}%` : ""}
                      </p>
                    )}
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      )}

      {/* VIEW 5: ADMIN — AI MONITORING PANEL */}
      {isAdmin && activeNav === "AI_MONITORING" && (
        <div className="space-y-5">
          {/* Langfuse Project Card */}
          <Card className="border-indigo-200/70 bg-gradient-to-r from-indigo-50/70 to-teal-50/60 shadow-sm">
            <CardContent className="flex flex-wrap items-center justify-between gap-4 p-5">
              <div className="space-y-1">
                <p className="text-sm font-bold text-indigo-950">Langfuse Observability</p>
                <p className="text-xs text-slate-600">
                  {aiMonitoring?.langfuse_configured
                    ? "Connected to Langfuse Cloud with automatic PII redaction."
                    : "Langfuse keys are not configured in .env."}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Button size="sm" variant="outline" onClick={loadAdminExtras} className="h-9 rounded-lg text-xs">
                  <RefreshCw className="h-3.5 w-3.5" />
                  {t(lang, "refresh")}
                </Button>
                {aiMonitoring?.langfuse_project_url && (
                  <Button asChild size="sm" className="h-9 rounded-lg bg-indigo-800 text-xs font-semibold text-white hover:bg-indigo-900">
                    <a href={aiMonitoring.langfuse_project_url} target="_blank" rel="noopener noreferrer">
                      <ExternalLink className="h-3.5 w-3.5" />
                      Open Langfuse Project
                    </a>
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>

          {/* Today's LLM Counters */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card className="border-slate-200/70 shadow-sm">
              <CardContent className="p-5">
                <p className="text-xs font-medium text-slate-500">LLM Calls Today</p>
                <p className="mt-1 text-3xl font-bold text-slate-900">
                  {aiMonitoring?.llm_today.calls ?? 0}
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  {aiMonitoring?.llm_today.cache_hits ?? 0} cache hit(s)
                </p>
              </CardContent>
            </Card>
            <Card className="border-slate-200/70 shadow-sm">
              <CardContent className="p-5">
                <p className="text-xs font-medium text-slate-500">Tokens Today</p>
                <p className="mt-1 text-3xl font-bold text-indigo-900">
                  {(aiMonitoring?.llm_today.total_tokens ?? 0).toLocaleString()}
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  In {(aiMonitoring?.llm_today.prompt_tokens ?? 0).toLocaleString()} · Out{" "}
                  {(aiMonitoring?.llm_today.completion_tokens ?? 0).toLocaleString()}
                </p>
              </CardContent>
            </Card>
            <Card className="border-slate-200/70 shadow-sm">
              <CardContent className="p-5">
                <p className="text-xs font-medium text-slate-500">Provider Fallbacks</p>
                <p className="mt-1 text-3xl font-bold text-amber-700">
                  {aiMonitoring?.llm_today.fallbacks ?? 0}
                </p>
                <p className="mt-1 text-[11px] text-slate-500">Automatic failovers today</p>
              </CardContent>
            </Card>
            <Card className="border-slate-200/70 shadow-sm">
              <CardContent className="p-5">
                <p className="text-xs font-medium text-slate-500">AI Actions Logged (DB)</p>
                <p className="mt-1 text-3xl font-bold text-teal-800">
                  {aiMonitoring?.ai_actions_today ?? 0}
                </p>
                <p className="mt-1 text-[11px] text-slate-500">
                  {aiMonitoring?.pending_ai_grievances ?? 0} pending/failed AI retry
                </p>
              </CardContent>
            </Card>
          </div>

          {/* Configured Provider Chain */}
          <Card className="border-slate-200/70 shadow-sm">
            <CardHeader className="pb-2.5">
              <CardTitle className="flex items-center gap-2 text-sm">
                <Cpu className="h-4 w-4 text-indigo-700" />
                Configured Provider Chain
              </CardTitle>
            </CardHeader>
            <CardContent className="grid gap-3 text-xs sm:grid-cols-3">
              <div className="rounded-xl bg-slate-50 p-3">
                <p className="text-[11px] font-medium text-slate-500">Primary</p>
                <p className="mt-0.5 font-mono font-semibold text-slate-900">
                  {aiMonitoring?.providers.primary || "—"}
                </p>
              </div>
              <div className="rounded-xl bg-slate-50 p-3">
                <p className="text-[11px] font-medium text-slate-500">Secondary (Fallback)</p>
                <p className="mt-0.5 font-mono font-semibold text-slate-900">
                  {aiMonitoring?.providers.secondary || "—"}
                </p>
              </div>
              <div className="rounded-xl bg-slate-50 p-3">
                <p className="text-[11px] font-medium text-slate-500">Tertiary</p>
                <p className="mt-0.5 font-mono font-semibold text-slate-900">
                  {aiMonitoring?.providers.tertiary || "—"}
                </p>
              </div>
            </CardContent>
          </Card>

          {/* Provider Fallback Events */}
          <Card className="border-slate-200/70 shadow-sm">
            <CardHeader className="pb-2.5">
              <CardTitle className="text-sm">Provider Fallback Events</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs">
              {!aiMonitoring || aiMonitoring.fallback_events.length === 0 ? (
                <p className="py-4 text-center text-slate-500">
                  No provider fallback events recorded in this session.
                </p>
              ) : (
                aiMonitoring.fallback_events.map((ev, idx) => (
                  <div key={`${ev.timestamp}-${idx}`} className="rounded-xl bg-amber-50/70 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-amber-950">
                        Resolved by {ev.resolved_provider}:{ev.resolved_model} ({ev.latency_ms} ms)
                      </span>
                      <span className="text-[11px] text-slate-500">{formatShortTime(ev.timestamp)}</span>
                    </div>
                    {ev.prior_errors.length > 0 && (
                      <p className="mt-1 break-words text-[11px] text-amber-900">
                        {ev.prior_errors.join(" | ")}
                      </p>
                    )}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Slide-Over Detail Drawer (shared by Officer & Admin) */}
      <AnimatePresence>
        {detail && (
          <div className="fixed inset-0 z-40 flex justify-end">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => {
                setDetail(null);
                setSelectedCode(null);
              }}
              className="fixed inset-0 bg-slate-900/35 backdrop-blur-[1px]"
            />

            <motion.aside
              initial={{ x: "100%" }}
              animate={{ x: 0 }}
              exit={{ x: "100%" }}
              transition={{ type: "spring", damping: 28, stiffness: 280 }}
              aria-label="Grievance detail drawer"
              className="relative z-50 flex h-full w-full max-w-xl flex-col bg-white shadow-2xl"
            >
              <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/80 px-5 py-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-mono text-base font-bold text-slate-900">
                      {detail.grievance.grievance_code}
                    </h2>
                    <Badge variant={statusBadgeVariant(detail.grievance.status)}>
                      {detail.grievance.status}
                    </Badge>
                    {detail.grievance.sensitive && (
                      <Badge variant="destructive">
                        <ShieldAlert className="h-3 w-3" />
                        Awaiting human review
                      </Badge>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {detail.grievance.department_name || detail.grievance.department_id || "Human Triage"} ·{" "}
                    {detail.grievance.broad_location_taluka || "Unknown taluka"}
                  </p>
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

              <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-xs">
                {detail.grievance.trace_id && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-indigo-50/60 p-3">
                    <div className="min-w-0">
                      <p className="text-[11px] font-semibold text-indigo-900">Langfuse Trace</p>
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

                {(detail.grievance.ai_status === "PENDING" ||
                  detail.grievance.ai_status === "FAILED" ||
                  (detail.grievance.policy_rule || "").includes("POLICY_EMBEDDING_FAILED_HUMAN_REVIEW")) && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-amber-50 p-3 text-amber-900 ring-1 ring-amber-200/80">
                    <span className="font-semibold">
                      {(detail.grievance.policy_rule || "").includes("POLICY_EMBEDDING_FAILED_HUMAN_REVIEW")
                        ? "Embedding check previously failed — re-run AI agents to run RAG, Duplicate check & Policy gate."
                        : t(lang, "aiPendingBadge")}
                    </span>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => handleRetryAi(detail.grievance.grievance_code)}
                      className="h-8 rounded-lg border-amber-300 bg-white text-xs text-amber-900"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      {t(lang, "retryAi")}
                    </Button>
                  </div>
                )}

                {/* Plain-English AI Decision Banner + 7-Step Vertical Timeline */}
                {(() => {
                  const handling = getHandlingStatus(detail.grievance);
                  const decisionAudit = [...detail.audit_logs]
                    .reverse()
                    .find((a) => a.actor === "AI_SYSTEM" && a.action.startsWith("pipeline_decision:"));
                  const meta = (decisionAudit?.metadata || {}) as Record<string, unknown>;
                  const ragTopIds = Array.isArray(meta.rag_top_ids) ? (meta.rag_top_ids as string[]) : [];
                  const citedIds = Array.isArray(meta.cited_precedent_ids)
                    ? (meta.cited_precedent_ids as string[])
                    : [];
                  const embeddingFailed = (detail.grievance.policy_rule || "").includes(
                    "POLICY_EMBEDDING_FAILED_HUMAN_REVIEW"
                  );
                  const notifs = detail.notifications || [];
                  const webhookNotif = notifs.find((n) => n.channel === "webhook");
                  const msgNotif = notifs.find((n) => n.channel !== "webhook");

                  type StepState = "passed" | "human" | "skipped";
                  const steps: Array<{ num: string; title: string; subtitle: string; state: StepState; detail: string }> = [
                    {
                      num: "1",
                      title: "Understand Complaint",
                      subtitle: "Read language, issue, location & urgency",
                      state: detail.grievance.category_id && detail.grievance.broad_location_taluka ? "passed" : "human",
                      detail: `Category: ${detail.grievance.category_id || "Unclear"} · Taluka: ${
                        detail.grievance.broad_location_taluka || "Missing"
                      }${
                        detail.grievance.confidence !== null
                          ? ` · ${Math.round(detail.grievance.confidence * 100)}% confident`
                          : ""
                      }`,
                    },
                    {
                      num: "2",
                      title: "Find Similar Past Cases",
                      subtitle: "Checked history for matching precedents",
                      state: embeddingFailed ? "skipped" : ragTopIds.length > 0 ? "passed" : "skipped",
                      detail: embeddingFailed
                        ? "Skipped — similarity search was unavailable"
                        : ragTopIds.length > 0
                        ? `Matched ${ragTopIds.slice(0, 3).join(", ")}${
                            citedIds.length > 0 ? ` (used ${citedIds.join(", ")})` : ""
                          }`
                        : "No similar past cases found",
                    },
                    {
                      num: "3",
                      title: "Check for Duplicates",
                      subtitle: "Grouped same issue & location under one incident",
                      state: embeddingFailed ? "skipped" : "passed",
                      detail: embeddingFailed
                        ? "Skipped — similarity search was unavailable"
                        : detail.grievance.incident_code
                        ? `Grouped into incident ${detail.grievance.incident_code} (kept its own ticket ID)`
                        : "Unique complaint — no duplicate found",
                    },
                    {
                      num: "4",
                      title: "Safety & Rules Check",
                      subtitle: "Decided if AI may draft reply or must wait for a human",
                      state: handling.mode === "AI_HANDLED" ? "passed" : "human",
                      detail: handling.reason,
                    },
                    {
                      num: "5",
                      title: "Assign Department",
                      subtitle: "Picked the responsible team for this taluka",
                      state: detail.grievance.department_id ? "passed" : "human",
                      detail:
                        detail.grievance.department_name ||
                        detail.grievance.department_id ||
                        "Sent to human triage queue",
                    },
                    {
                      num: "6",
                      title: "Check Delay Risk",
                      subtitle: "Estimated if this case could miss its deadline",
                      state:
                        detail.grievance.breach_risk_score === null
                          ? "skipped"
                          : detail.grievance.breach_risk_score >= 0.7
                          ? "human"
                          : "passed",
                      detail:
                        detail.grievance.breach_risk_score !== null
                          ? `${Math.round(detail.grievance.breach_risk_score * 100)}% delay risk (${
                              detail.grievance.sla_days ?? "—"
                            }-day SLA)`
                          : "No estimate yet",
                    },
                    {
                      num: "7",
                      title: "Update & Notify",
                      subtitle: "Saved status, alerted citizen & triggered webhook",
                      state: decisionAudit ? "passed" : "skipped",
                      detail: decisionAudit
                        ? `Moved to ${decisionAudit.action.replace("pipeline_decision:", "")}${
                            msgNotif ? " · citizen notified" : ""
                          }${webhookNotif ? " · webhook sent" : ""}`
                        : "Waiting for next action",
                    },
                  ];

                  const lifecycleSteps = [
                    { label: "Submitted", done: true },
                    { label: "AI Checked", done: Boolean(detail.grievance.policy_decision) },
                    { label: "Department Assigned", done: Boolean(detail.grievance.department_id) },
                    {
                      label: "Worker Assigned",
                      done: Boolean(
                        dispatchState?.current &&
                          ["ACCEPTED", "COMPLETED"].includes(dispatchState.current.status)
                      ) || Boolean(dispatchState?.linked_incident_worker),
                    },
                    { label: "Proof Checked", done: verifications.length > 0 },
                    {
                      label: "Citizen Confirmed",
                      done: ["RESOLVED", "CLOSED"].includes(detail.grievance.status),
                    },
                  ];
                  const doneCount = lifecycleSteps.filter((s) => s.done).length;

                  return (
                    <div className="space-y-3">
                      {/* Clean 6-Step Progress Checklist (Completed vs Pending) */}
                      <div className="space-y-2.5 rounded-2xl bg-white p-4 ring-1 ring-slate-200/80">
                        <div className="flex items-center justify-between gap-2">
                          <p className="text-xs font-bold text-slate-900">Case Progress</p>
                          <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                            {doneCount} / {lifecycleSteps.length} completed
                          </span>
                        </div>
                        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                          {lifecycleSteps.map((st, idx) => (
                            <div
                              key={st.label}
                              className={`flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-[11px] font-medium ${
                                st.done
                                  ? "bg-emerald-50 text-emerald-900 ring-1 ring-emerald-200/70"
                                  : "bg-slate-50 text-slate-500 ring-1 ring-slate-200/60"
                              }`}
                            >
                              {st.done ? (
                                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                              ) : (
                                <span className="flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full border border-slate-300 text-[9px] text-slate-400">
                                  {idx + 1}
                                </span>
                              )}
                              <span className="truncate">{st.label}</span>
                            </div>
                          ))}
                        </div>
                      </div>

                      {/* Prominent AI vs Human Decision Banner */}
                      <div
                        className={`flex items-start gap-3 rounded-2xl p-3.5 ring-1 ${
                          handling.mode === "AI_HANDLED"
                            ? "bg-emerald-50/90 text-emerald-950 ring-emerald-200"
                            : handling.mode === "NEEDS_HUMAN"
                            ? "bg-amber-50/90 text-amber-950 ring-amber-200"
                            : "bg-slate-50 text-slate-800 ring-slate-200"
                        }`}
                      >
                        <div
                          className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${
                            handling.mode === "AI_HANDLED"
                              ? "bg-emerald-600 text-white"
                              : handling.mode === "NEEDS_HUMAN"
                              ? "bg-amber-500 text-white"
                              : "bg-slate-400 text-white"
                          }`}
                        >
                          {handling.mode === "AI_HANDLED" ? (
                            <Bot className="h-4 w-4" />
                          ) : handling.mode === "NEEDS_HUMAN" ? (
                            <ShieldAlert className="h-4 w-4" />
                          ) : (
                            <Clock className="h-4 w-4" />
                          )}
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-bold">
                            {handling.mode === "AI_HANDLED"
                              ? "Handled by AI — Waiting for Citizen Confirmation"
                              : handling.mode === "NEEDS_HUMAN"
                              ? "Needs Human Officer Attention"
                              : "Pending Review"}
                          </p>
                          <p className="mt-0.5 text-xs opacity-90">{handling.reason}</p>

                          {(handling.mode === "NEEDS_HUMAN" || handling.mode === "PENDING") &&
                            !["RESOLVED", "CLOSED"].includes(detail.grievance.status) && (() => {
                              const nextMap: Record<string, { target: string; label: string }> = {
                                SUBMITTED: { target: "ASSIGNED", label: "Verify & Assign" },
                                VALIDATION_PENDING: { target: "ASSIGNED", label: "Verify & Assign" },
                                ASSIGNED: { target: "IN_PROGRESS", label: "Verify & Start Work" },
                                ESCALATED: { target: "IN_PROGRESS", label: "Verify & Start Work" },
                                REOPENED: { target: "IN_PROGRESS", label: "Verify & Re-investigate" },
                                IN_PROGRESS: { target: "RESOLUTION_SUBMITTED", label: "Verify & Submit Update" },
                              };
                              const step = nextMap[detail.grievance.status];
                              if (!step) return null;
                              const allowed = (TRANSITION_OPTIONS[detail.grievance.status] || []).includes(step.target);
                              if (!allowed) return null;

                              const runQuickTransition = async (toStatus: string, reasonText: string) => {
                                setVerifyingHuman(true);
                                try {
                                  await api.updateStatus(
                                    detail.grievance.grievance_code,
                                    toStatus,
                                    reasonText,
                                    toStatus === "RESOLUTION_SUBMITTED"
                                      ? "Verified by human officer. Update submitted for citizen confirmation."
                                      : undefined
                                  );
                                  await Promise.all([loadDetail(detail.grievance.grievance_code), loadCore()]);
                                  setToast({
                                    kind: "success",
                                    text: `Human verified — moved to ${toStatus}.`,
                                  });
                                } catch (err) {
                                  setToast({
                                    kind: "error",
                                    text: err instanceof Error ? err.message : "Could not move to next step.",
                                  });
                                } finally {
                                  setVerifyingHuman(false);
                                }
                              };

                              return (
                                <div className="mt-2.5 flex flex-wrap items-center gap-2">
                                  <Button
                                    size="sm"
                                    disabled={verifyingHuman}
                                    onClick={() =>
                                      runQuickTransition(
                                        step.target,
                                        `Human verification completed by ${user.name} (${user.role}) — moved to ${step.target}.`
                                      )
                                    }
                                    className="h-8 rounded-lg bg-amber-600 px-3 text-xs font-semibold text-white hover:bg-amber-700"
                                  >
                                    <CheckCircle2 className="h-3.5 w-3.5" />
                                    {verifyingHuman ? "Updating..." : step.label}
                                  </Button>
                                  {(TRANSITION_OPTIONS[detail.grievance.status] || []).includes("ESCALATED") && (
                                    <Button
                                      size="sm"
                                      variant="outline"
                                      disabled={verifyingHuman}
                                      onClick={() =>
                                        runQuickTransition(
                                          "ESCALATED",
                                          `Flagged for escalation during human review by ${user.name}.`
                                        )
                                      }
                                      className="h-8 rounded-lg border-amber-300 bg-white px-3 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                                    >
                                      Escalate
                                    </Button>
                                  )}
                                </div>
                              );
                            })()}
                        </div>
                      </div>

                      {/* Collapsible "View Form & AI Steps" Toggle (keeps drawer calm & uncluttered!) */}
                      <button
                        type="button"
                        onClick={() => setShowFullForm((v) => !v)}
                        className="flex w-full items-center justify-between rounded-2xl border border-slate-200/80 bg-white px-4 py-2.5 text-xs font-semibold text-indigo-800 shadow-sm transition-colors hover:bg-indigo-50/40"
                      >
                        <span>
                          {showFullForm ? "Hide Form & AI Check Steps" : "View Form & Full AI Check Steps"}
                        </span>
                        {showFullForm ? (
                          <ChevronUp className="h-4 w-4 text-slate-400" />
                        ) : (
                          <ChevronDown className="h-4 w-4 text-slate-400" />
                        )}
                      </button>

                      {/* Plain-English 7-Step Vertical Timeline (inside View Form toggle) */}
                      {showFullForm && (
                      <div className="space-y-2 rounded-2xl bg-white p-4 ring-1 ring-slate-200/80">
                        <p className="text-xs font-bold uppercase tracking-wide text-slate-500">
                          Full Submitted Form
                        </p>
                        <div className="grid grid-cols-2 gap-2 rounded-xl bg-slate-50/70 p-3 text-[11px] sm:grid-cols-3">
                          <div>
                            <span className="text-slate-500">Reference ID</span>
                            <p className="font-mono font-semibold text-slate-900">{detail.grievance.grievance_code}</p>
                          </div>
                          <div>
                            <span className="text-slate-500">Category</span>
                            <p className="font-semibold text-slate-900">{detail.grievance.category_id || "Human Triage"}</p>
                          </div>
                          <div>
                            <span className="text-slate-500">Location</span>
                            <p className="font-semibold text-slate-900">{detail.grievance.broad_location_taluka || "Missing"}</p>
                          </div>
                          <div>
                            <span className="text-slate-500">Urgency</span>
                            <p className="font-semibold text-slate-900">{detail.grievance.priority}</p>
                          </div>
                          <div>
                            <span className="text-slate-500">Language</span>
                            <p className="font-semibold uppercase text-slate-900">{detail.grievance.language}</p>
                          </div>
                          <div>
                            <span className="text-slate-500">Submitted</span>
                            <p className="font-semibold text-slate-900">{formatShortTime(detail.grievance.created_at)}</p>
                          </div>
                        </div>
                        <p className="pt-2 text-xs font-bold uppercase tracking-wide text-slate-500">
                          How AI Checked This Complaint
                        </p>
                        <div className="space-y-2">
                          {steps.map((st) => (
                            <div
                              key={st.num}
                              className="flex items-start justify-between gap-3 rounded-xl bg-slate-50/70 px-3 py-2"
                            >
                              <div className="flex min-w-0 items-start gap-2.5">
                                <span
                                  className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${
                                    st.state === "passed"
                                      ? "bg-emerald-100 text-emerald-800"
                                      : st.state === "human"
                                      ? "bg-amber-100 text-amber-900"
                                      : "bg-slate-200 text-slate-600"
                                  }`}
                                >
                                  {st.num}
                                </span>
                                <div className="min-w-0">
                                  <p className="text-xs font-semibold text-slate-900">{st.title}</p>
                                  <p className="text-[11px] text-slate-500">{st.subtitle}</p>
                                  <p className="mt-0.5 break-words text-[11px] font-medium text-slate-700">
                                    {st.detail}
                                  </p>
                                </div>
                              </div>
                              <span
                                className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                                  st.state === "passed"
                                    ? "bg-emerald-100 text-emerald-800"
                                    : st.state === "human"
                                    ? "bg-amber-100 text-amber-900"
                                    : "bg-slate-200 text-slate-600"
                                }`}
                              >
                                {st.state === "passed" ? "Passed" : st.state === "human" ? "Needs Human" : "Skipped"}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                      )}
                    </div>
                  );
                })()}

                {(detail.grievance.draft_resolution || detail.grievance.resolution_text) && (
                  <div className="space-y-1 rounded-xl bg-teal-50/60 p-3.5 ring-1 ring-teal-200/70">
                    <p className="font-semibold text-teal-950">
                      {detail.grievance.resolution_text ? "Resolution Note" : "AI Draft Update (from precedents)"}
                    </p>
                    <p className="whitespace-pre-line break-words text-[11px] leading-relaxed text-teal-900">
                      {detail.grievance.resolution_text || detail.grievance.draft_resolution}
                    </p>
                  </div>
                )}

                {(detail.grievance.security_alerts || []).length > 0 && (
                  <div className="space-y-1.5 rounded-xl bg-orange-50/90 p-3.5 text-orange-950 ring-1 ring-orange-200/80">
                    <div className="flex items-center gap-1.5 font-semibold text-orange-900">
                      <ShieldAlert className="h-4 w-4 text-orange-700" />
                      Security Guardrail — Unauthorized Instruction Blocked
                    </div>
                    {(detail.grievance.security_alerts || []).map((al, idx) => (
                      <div key={`${al.source}-${idx}`} className="space-y-0.5 text-[11px]">
                        <p className="font-medium">
                          Source: <span className="font-mono">{al.source}</span> · Risk: {al.risk_level}
                        </p>
                        <p className="text-orange-900">
                          Blocked: {al.blocked_actions.join(", ") || "unauthorized_action"}
                        </p>
                        <p className="text-orange-800">{al.reasoning}</p>
                      </div>
                    ))}
                    <p className="pt-1 text-[11px] font-medium text-emerald-800">
                      Genuine complaint proceeded under active policy; user role and permissions stayed unchanged.
                    </p>
                  </div>
                )}

                <div className="space-y-1.5 rounded-2xl bg-slate-50/70 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs font-semibold text-slate-900">Summary</p>
                    {detail.grievance.sentiment && (
                      <Badge variant="outline" className="text-[10px] capitalize">
                        {detail.grievance.sentiment.toLowerCase()}
                      </Badge>
                    )}
                  </div>
                  <p className="break-words text-sm text-slate-800">
                    {detail.grievance.ai_summary || detail.grievance.complaint_text}
                  </p>
                  <p className="pt-1 text-[11px] text-slate-500">
                    Citizen wrote: {detail.grievance.complaint_text}
                  </p>
                </div>

                {detail.grievance.policy_rule && (() => {
                  const isAutoEligible = detail.grievance.policy_decision === "AUTO_RESOLVE_ELIGIBLE";
                  return (
                    <div className="space-y-2 rounded-2xl bg-slate-50/70 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                          <ShieldCheck className={`h-4 w-4 ${isAutoEligible ? "text-emerald-600" : "text-amber-600"}`} />
                          Safety & Rules
                        </span>
                        <Badge variant={isAutoEligible ? "success" : "warning"}>
                          {isAutoEligible ? "Can auto-draft" : "Human review only"}
                        </Badge>
                      </div>
                      <p className="text-xs leading-relaxed text-slate-700">
                        {getHandlingStatus(detail.grievance).reason}
                      </p>
                      {detail.grievance.sla_deadline && (
                        <p className="text-[11px] text-slate-500">
                          Target deadline: <span className="font-medium text-slate-700">{formatShortTime(detail.grievance.sla_deadline)}</span>
                          {detail.grievance.sla_days ? ` (${detail.grievance.sla_days}-day limit)` : ""}
                        </p>
                      )}
                      {Object.keys(detail.grievance.extra_fields || {}).length > 0 && (
                        <div className="pt-1 text-[11px] text-teal-900">
                          {Object.entries(detail.grievance.extra_fields || {}).map(([k, v]) => (
                            <p key={k}>
                              <span className="font-semibold capitalize">{k.replace(/_/g, " ")}:</span> {v}
                            </p>
                          ))}
                        </div>
                      )}
                      {(detail.grievance.missing_schema_fields || []).length > 0 && (
                        <p className="text-[11px] font-medium text-amber-800">
                          Waiting for citizen detail: {(detail.grievance.missing_schema_fields || []).join(", ")}
                        </p>
                      )}
                      <details className="pt-1">
                        <summary className="cursor-pointer text-[11px] font-medium text-slate-400 hover:text-slate-600">
                          Show technical rule
                        </summary>
                        <p className="mt-1 break-words rounded-lg bg-white p-2 font-mono text-[10px] text-slate-600 ring-1 ring-slate-200/70">
                          {detail.grievance.policy_rule}
                        </p>
                      </details>
                    </div>
                  );
                })()}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="space-y-2 rounded-xl bg-slate-50/70 p-3">
                    <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                      <GitBranch className="h-3.5 w-3.5 text-teal-700" />
                      Routing
                    </div>
                    <p className="text-slate-700">
                      {detail.grievance.department_name || detail.grievance.department_id || "Human Triage"}
                    </p>
                    {isAdmin && departments.length > 0 && (
                      <div className="flex flex-col gap-1.5 pt-1">
                        <select
                          value={assignDeptId}
                          onChange={(e) => setAssignDeptId(e.target.value)}
                          className="w-full rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-[11px] text-slate-800 focus:border-indigo-600 focus:outline-none"
                        >
                          <option value="">Select department...</option>
                          {departments.map((d) => (
                            <option key={d.department_id} value={d.department_id}>
                              {d.department_id} — {d.department_name}
                            </option>
                          ))}
                        </select>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={!assignDeptId || assigningDept || assignDeptId === detail.grievance.department_id}
                          onClick={async () => {
                            if (!assignDeptId || !detail) return;
                            setAssigningDept(true);
                            try {
                              await api.assignDepartment(
                                detail.grievance.grievance_code,
                                assignDeptId,
                                "Assigned from Admin portal for department redressal."
                              );
                              await Promise.all([loadDetail(detail.grievance.grievance_code), loadCore()]);
                              setToast({ kind: "success", text: `Assigned to ${assignDeptId}.` });
                            } catch (err) {
                              setToast({
                                kind: "error",
                                text: err instanceof Error ? err.message : "Could not assign department.",
                              });
                            } finally {
                              setAssigningDept(false);
                            }
                          }}
                          className="h-7 rounded-lg bg-white text-[11px] font-medium text-indigo-800 hover:bg-indigo-50"
                        >
                          {assigningDept ? "Assigning..." : "Assign Department"}
                        </Button>
                      </div>
                    )}
                  </div>

                  <div className="space-y-2 rounded-2xl bg-amber-50/60 p-3.5">
                    {(() => {
                      const roleLabel = (r: string | null | undefined) => {
                        const map: Record<string, string> = {
                          DUTY_OFFICER: "Duty Officer",
                          SUPERVISOR: "Supervisor",
                          SENIOR_OFFICER: "Senior Officer",
                          HUMAN_INTERVENTION: "Immediate Review",
                        };
                        return map[r || "DUTY_OFFICER"] || (r || "Duty Officer");
                      };
                      const riskScore = detail.grievance.breach_risk_score;
                      const riskText =
                        riskScore === null
                          ? "Not calculated yet"
                          : riskScore >= 0.7
                          ? `High risk (${Math.round(riskScore * 100)}%)`
                          : riskScore >= 0.45
                          ? `Medium risk (${Math.round(riskScore * 100)}%)`
                          : `Low risk (${Math.round(riskScore * 100)}%)`;

                      return (
                        <>
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-amber-950">
                              <Clock className="h-3.5 w-3.5 text-amber-700" />
                              Deadline Risk
                            </span>
                            <Badge variant={detail.grievance.needs_human_intervention ? "destructive" : "outline"} className="text-[10px]">
                              {roleLabel(detail.grievance.current_owner_role)}
                            </Badge>
                          </div>
                          <p className="text-xs font-semibold text-amber-950">{riskText}</p>
                          {detail.grievance.needs_human_intervention && (
                            <p className="text-[11px] font-semibold text-red-700">
                              Missed senior deadline — needs immediate attention.
                            </p>
                          )}
                          {(detail.grievance.escalation_deadline_history || []).length > 0 && (
                            <div className="space-y-1 border-t border-amber-200/70 pt-2 text-[11px] text-amber-900">
                              <p className="font-semibold text-amber-950">Escalation history</p>
                              {(detail.grievance.escalation_deadline_history || []).map((ev, i) => (
                                <p key={`${ev.trigger_key}-${i}`}>
                                  {roleLabel(ev.from_owner_role)} → {roleLabel(ev.to_owner_role)} · {ev.reason}
                                </p>
                              ))}
                            </div>
                          )}
                          {detail.grievance.breach_risk_reason && (
                            <details>
                              <summary className="cursor-pointer text-[11px] font-medium text-amber-800/70 hover:text-amber-950">
                                Why this estimate?
                              </summary>
                              <p className="mt-1 text-[11px] text-amber-900">
                                {detail.grievance.breach_risk_reason}
                              </p>
                            </details>
                          )}
                        </>
                      );
                    })()}
                  </div>
                </div>

                {/* Field Worker Status (Full controls for Department Officer; Read-only summary for Admin) */}
                {isAdmin ? (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200/80 bg-slate-50/70 px-4 py-3 text-xs">
                    <span className="flex items-center gap-2 font-semibold text-slate-800">
                      <UserCheck className="h-4 w-4 text-emerald-700" />
                      Field Worker
                    </span>
                    {dispatchState?.current ? (
                      <span className="text-slate-700">
                        <span className="font-semibold">{dispatchState.current.worker_name}</span> ·{" "}
                        <Badge
                          variant={
                            dispatchState.current.status === "ACCEPTED" || dispatchState.current.status === "COMPLETED"
                              ? "success"
                              : "warning"
                          }
                        >
                          {dispatchState.current.status}
                        </Badge>
                      </span>
                    ) : dispatchState?.linked_incident_worker ? (
                      <span className="text-indigo-800">
                        Linked to <strong>{dispatchState.linked_incident_worker.worker_name}</strong> (same incident)
                      </span>
                    ) : (
                      <span className="text-slate-500">Managed by Department Officer</span>
                    )}
                  </div>
                ) : (
                <div className="space-y-2.5 rounded-2xl border border-slate-200/80 bg-white p-4 shadow-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="flex items-center gap-2 text-xs font-bold text-slate-900">
                      <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                        <UserCheck className="h-4 w-4" />
                      </span>
                      Field Worker Dispatch
                    </span>
                    {dispatchState?.current && (
                      <Badge
                        variant={
                          dispatchState.current.status === "ACCEPTED" || dispatchState.current.status === "COMPLETED"
                            ? "success"
                            : "warning"
                        }
                      >
                        {dispatchState.current.status}
                      </Badge>
                    )}
                  </div>

                  {dispatchState?.linked_incident_worker && !dispatchState.current && (
                    <div className="rounded-xl bg-indigo-50/80 px-3 py-2 text-xs text-indigo-900 ring-1 ring-indigo-200/70">
                      Already assigned to{" "}
                      <span className="font-bold">{dispatchState.linked_incident_worker.worker_name}</span> via{" "}
                      <span className="font-mono">{dispatchState.linked_incident_worker.linked_grievance_code}</span>{" "}
                      — same incident, so no duplicate worker is dispatched.
                    </div>
                  )}

                  {!dispatchState?.current && !dispatchState?.linked_incident_worker && (
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs text-slate-500">
                        Auto-offer to the next available worker with a 45s accept timer.
                      </p>
                      <Button
                        size="sm"
                        disabled={dispatchBusy || !detail.grievance.department_id}
                        onClick={async () => {
                          setDispatchBusy(true);
                          try {
                            const r = await api.triggerWorkerDispatch(detail.grievance.grievance_code, 45);
                            const fresh = await api.getGrievanceDispatch(detail.grievance.grievance_code);
                            setDispatchState(fresh);
                            setNowMs(Date.now());
                            setToast({
                              kind: r.status === "NO_WORKERS_AVAILABLE" ? "error" : "success",
                              text: r.message,
                            });
                            void loadCore();
                          } catch (err) {
                            setToast({
                              kind: "error",
                              text: err instanceof Error ? err.message : "Could not dispatch worker.",
                            });
                          } finally {
                            setDispatchBusy(false);
                          }
                        }}
                        className="h-8 rounded-lg bg-emerald-600 px-3 text-xs font-semibold text-white hover:bg-emerald-700"
                      >
                        {dispatchBusy ? "Offering..." : "Auto-Assign Worker"}
                      </Button>
                    </div>
                  )}

                  {dispatchState?.current && dispatchState.current.status === "OFFERED" && (() => {
                    const leftSec = Math.max(
                      0,
                      Math.ceil((new Date(dispatchState.current.offer_expires_at).getTime() - nowMs) / 1000)
                    );
                    return (
                      <div className="space-y-2 rounded-xl bg-amber-50/80 p-3 ring-1 ring-amber-200">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-semibold text-amber-950">
                            Offered to {dispatchState.current.worker_name} (Attempt #{dispatchState.current.attempt_number})
                          </span>
                          <span className="font-mono text-xs font-bold text-amber-800">{leftSec}s left</span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Button
                            size="sm"
                            disabled={dispatchBusy}
                            onClick={async () => {
                              setDispatchBusy(true);
                              try {
                                const r = await api.acceptDispatch(dispatchState.current!.id);
                                const fresh = await api.getGrievanceDispatch(detail.grievance.grievance_code);
                                setDispatchState(fresh);
                                setToast({ kind: "success", text: r.message });
                                void loadCore();
                              } finally {
                                setDispatchBusy(false);
                              }
                            }}
                            className="h-7 rounded-lg bg-emerald-600 px-3 text-[11px] font-semibold text-white hover:bg-emerald-700"
                          >
                            Accept Task
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={dispatchBusy}
                            onClick={async () => {
                              setDispatchBusy(true);
                              try {
                                const r = await api.timeoutDispatch(dispatchState.current!.id);
                                const fresh = await api.getGrievanceDispatch(detail.grievance.grievance_code);
                                setDispatchState(fresh);
                                setNowMs(Date.now());
                                setToast({ kind: "success", text: r.message });
                                void loadCore();
                              } finally {
                                setDispatchBusy(false);
                              }
                            }}
                            className="h-7 rounded-lg border-amber-300 bg-white px-3 text-[11px] font-semibold text-amber-900 hover:bg-amber-100"
                          >
                            Simulate Timeout → Next Worker
                          </Button>
                        </div>
                      </div>
                    );
                  })()}

                  {dispatchState?.current && dispatchState.current.status === "ACCEPTED" && (
                    <div className="space-y-2.5 rounded-xl bg-emerald-50/80 p-3 text-xs ring-1 ring-emerald-200">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-emerald-950">
                          Assigned to {dispatchState.current.worker_name} (working on site)
                        </span>
                      </div>

                      {/* Worker uploads proof-of-work Before (if citizen didn't) & After photo right here */}
                      <div className="space-y-2 rounded-lg bg-white/80 p-2.5 ring-1 ring-emerald-200/70">
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          {citizenBeforePhoto ? (
                            <div className="flex items-center gap-2 text-[11px] text-emerald-800">
                              <img
                                src={citizenBeforePhoto.data_url}
                                alt="Citizen before photo"
                                className="h-8 w-10 rounded object-cover ring-1 ring-emerald-300"
                              />
                              <span className="truncate font-medium">Before photo (from citizen)</span>
                            </div>
                          ) : (
                            <label className="flex min-w-0 cursor-pointer items-center gap-2 rounded-md border border-dashed border-slate-300 px-2 py-1.5 text-[11px] text-slate-700 hover:border-emerald-500">
                              <Camera className="h-3.5 w-3.5 shrink-0 text-slate-500" />
                              <span className="truncate">
                                {beforeFile ? `Before: ${beforeFile.name}` : "Upload Before photo"}
                              </span>
                              <input
                                type="file"
                                accept="image/*"
                                onChange={(e) => setBeforeFile(e.target.files?.[0] || null)}
                                className="sr-only"
                              />
                            </label>
                          )}

                          <label className="flex min-w-0 cursor-pointer items-center gap-2 rounded-md border border-dashed border-emerald-400 px-2 py-1.5 text-[11px] text-slate-700 hover:bg-emerald-50/50">
                            <Camera className="h-3.5 w-3.5 shrink-0 text-emerald-700" />
                            <span className="truncate">
                              {afterFile ? `After: ${afterFile.name}` : "Upload After photo"}
                            </span>
                            <input
                              type="file"
                              accept="image/*"
                              onChange={(e) => setAfterFile(e.target.files?.[0] || null)}
                              className="sr-only"
                            />
                          </label>
                        </div>
                        <div className="flex justify-end">
                        <Button
                          size="sm"
                          disabled={dispatchBusy || verifyingPhotos}
                          onClick={async () => {
                            setDispatchBusy(true);
                            try {
                              // If worker attached an After photo and a Before photo exists, auto-run anti-spoofing verification!
                              if (afterFile && (citizenBeforePhoto || beforeFile)) {
                                setVerifyingPhotos(true);
                                const readB64 = (file: File) =>
                                  new Promise<string>((resolve, reject) => {
                                    const reader = new FileReader();
                                    reader.onload = () => resolve(String(reader.result || ""));
                                    reader.onerror = () => reject(new Error("Could not read file"));
                                    reader.readAsDataURL(file);
                                  });
                                const [b64Before, b64After] = await Promise.all([
                                  beforeFile ? readB64(beforeFile) : Promise.resolve(citizenBeforePhoto!.data_url),
                                  readB64(afterFile),
                                ]);
                                await api.verifyRepair(detail.grievance.grievance_code, {
                                  before_image_b64: b64Before,
                                  after_image_b64: b64After,
                                  before_filename: beforeFile ? beforeFile.name : citizenBeforePhoto!.filename,
                                  after_filename: afterFile.name,
                                });
                                const vers = await api.listVerifications(detail.grievance.grievance_code);
                                setVerifications(vers);
                                setShowPhotoPanel(true);
                                setAfterFile(null);
                              }
                              const r = await api.completeDispatch(dispatchState.current!.id);
                              const fresh = await api.getGrievanceDispatch(detail.grievance.grievance_code);
                              setDispatchState(fresh);
                              setToast({
                                kind: "success",
                                text: afterFile
                                  ? `${dispatchState.current!.worker_name} submitted proof photo & completed task — officer review ready!`
                                  : r.message,
                              });
                              void loadCore();
                            } catch (err) {
                              setToast({
                                kind: "error",
                                text: err instanceof Error ? err.message : "Could not complete worker task.",
                              });
                            } finally {
                              setVerifyingPhotos(false);
                              setDispatchBusy(false);
                            }
                          }}
                          className="h-7 shrink-0 rounded-lg bg-emerald-700 px-3 text-[11px] font-semibold text-white hover:bg-emerald-800"
                        >
                          {dispatchBusy || verifyingPhotos
                            ? "Submitting..."
                            : afterFile
                            ? "Submit Proof & Complete"
                            : "Mark Task Done"}
                        </Button>
                        </div>
                      </div>
                      <p className="text-[10px] text-emerald-900/80">
                        Worker submits Before (if missing) &amp; After photos here; the department officer reviews &amp; approves below.
                      </p>
                    </div>
                  )}

                  {dispatchState && dispatchState.history.length > 0 && (
                    <div className="space-y-1 pt-1 text-[11px] text-slate-600">
                      {dispatchState.history.map((h) => (
                        <p key={h.id}>
                          Attempt #{h.attempt_number}: <span className="font-medium text-slate-800">{h.worker_name}</span> —{" "}
                          {h.status}
                        </p>
                      ))}
                    </div>
                  )}
                </div>
                )}

                {/* Extension 03: Linked Department Tasks (Collapsible) */}
                <div className="rounded-2xl border border-slate-200/80 bg-white shadow-sm overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setShowTasksPanel((v) => !v)}
                    className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left transition-colors hover:bg-slate-50"
                  >
                    <span className="flex items-center gap-2 font-semibold text-slate-900">
                      <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-50 text-indigo-700">
                        <ListChecks className="h-4 w-4" />
                      </span>
                      <span>
                        Department Tasks
                        <span className="ml-1.5 text-xs font-normal text-slate-500">
                          {linkedTasks.length > 0 ? `${linkedTasks.length} linked` : "None yet"}
                        </span>
                      </span>
                    </span>
                    {showTasksPanel ? (
                      <ChevronUp className="h-4 w-4 text-slate-400" />
                    ) : (
                      <ChevronDown className="h-4 w-4 text-slate-400" />
                    )}
                  </button>

                  {showTasksPanel && (
                    <div className="space-y-3 border-t border-slate-100 px-4 py-3.5">
                      {linkedTasks.length === 0 ? (
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="text-xs text-slate-500">No multi-department tasks created yet.</p>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={async () => {
                              try {
                                await api.spawnBurstPipeTasks(detail.grievance.grievance_code);
                                const tks = await api.listTasks(detail.grievance.grievance_code);
                                setLinkedTasks(tks);
                                setToast({ kind: "success", text: "Created 3 linked burst-pipe department tasks." });
                              } catch {
                                setToast({ kind: "error", text: "Could not create linked tasks." });
                              }
                            }}
                            className="h-8 rounded-lg border-indigo-200 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                          >
                            Spawn Burst-Pipe Tasks
                          </Button>
                        </div>
                      ) : (
                        <div className="space-y-2.5">
                          {linkedTasks.map((tk) => (
                            <div
                              key={tk.id}
                              className={`rounded-xl p-3 text-xs ${
                                tk.loop_stopped
                                  ? "bg-red-50/80 ring-1 ring-red-200"
                                  : tk.status === "COMPLETED"
                                  ? "bg-emerald-50/70"
                                  : tk.status === "BLOCKED"
                                  ? "bg-amber-50/70"
                                  : "bg-slate-50/80"
                              }`}
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <span className="font-semibold text-slate-900">{tk.title}</span>
                                <Badge
                                  variant={
                                    tk.loop_stopped
                                      ? "destructive"
                                      : tk.status === "COMPLETED"
                                      ? "success"
                                      : tk.status === "BLOCKED"
                                      ? "warning"
                                      : "info"
                                  }
                                >
                                  {tk.loop_stopped
                                    ? `LOOP → ${tk.escalated_owner}`
                                    : tk.status === "BLOCKED"
                                    ? "Waiting"
                                    : tk.status}
                                </Badge>
                              </div>
                              <p className="mt-1 text-[11px] text-slate-600">
                                {tk.owner_name} ({tk.department_id || "—"})
                                {tk.blocking_task_title ? ` · Needs: ${tk.blocking_task_title}` : ""}
                              </p>
                              {tk.status !== "COMPLETED" && !tk.loop_stopped && (
                                <div className="mt-2 flex flex-wrap gap-1.5">
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    disabled={tk.status === "BLOCKED"}
                                    onClick={async () => {
                                      try {
                                        const r = await api.updateTaskStatus(tk.id, "COMPLETED");
                                        const tks = await api.listTasks(detail.grievance.grievance_code);
                                        setLinkedTasks(tks);
                                        setToast({
                                          kind: "success",
                                          text: r.unblocked_tasks?.length
                                            ? `Task completed! Unblocked: ${r.unblocked_tasks.join(", ")}`
                                            : "Task marked completed.",
                                        });
                                      } catch {
                                        setToast({ kind: "error", text: "Task is blocked until prerequisite finishes." });
                                      }
                                    }}
                                    className="h-7 rounded-lg bg-white px-2.5 text-[11px]"
                                  >
                                    Complete
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    onClick={async () => {
                                      const target = tk.department_id === "D001" ? "D002" : "D001";
                                      try {
                                        const r = await api.transferTask(tk.id, target, "Reassign unchanged task", false);
                                        const tks = await api.listTasks(detail.grievance.grievance_code);
                                        setLinkedTasks(tks);
                                        setToast({
                                          kind: r.status === "LOOP_DETECTED_STOPPED" ? "error" : "success",
                                          text: r.message || `Transferred to ${target}`,
                                        });
                                      } catch {
                                        setToast({ kind: "error", text: "Transfer failed." });
                                      }
                                    }}
                                    className="h-7 rounded-lg bg-white px-2.5 text-[11px]"
                                  >
                                    Transfer {tk.department_id === "D001" ? "→ D002" : "→ D001"}
                                  </Button>
                                </div>
                              )}
                              {tk.transfer_history.length > 0 && (
                                <p className="mt-1.5 text-[10px] text-slate-500">
                                  History: {tk.transfer_history.map((h) => `${h.from_dept}→${h.to_dept}`).join(" , ")}
                                </p>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {/* Extension 04: Field Photo Verification (Collapsible & Clean) */}
                <div className="rounded-2xl border border-slate-200/80 bg-white shadow-sm overflow-hidden">
                  <button
                    type="button"
                    onClick={() => setShowPhotoPanel((v) => !v)}
                    className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left transition-colors hover:bg-slate-50"
                  >
                    <span className="flex items-center gap-2 font-semibold text-slate-900">
                      <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-teal-50 text-teal-700">
                        <Camera className="h-4 w-4" />
                      </span>
                      <span>
                        Repair Proof Review
                        <span className="ml-1.5 text-xs font-normal text-slate-500">
                          {verifications.length > 0 ? `${verifications.length} checked` : "Worker proof check"}
                        </span>
                      </span>
                    </span>
                    {showPhotoPanel ? (
                      <ChevronUp className="h-4 w-4 text-slate-400" />
                    ) : (
                      <ChevronDown className="h-4 w-4 text-slate-400" />
                    )}
                  </button>

                  {showPhotoPanel && (
                    <div className="space-y-3 border-t border-slate-100 px-4 py-3.5">
                      {!isAdmin && (
                      <>
                      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                        <label className="flex cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-slate-300 bg-slate-50/60 px-3 py-3 text-center transition-colors hover:border-indigo-400 hover:bg-indigo-50/30">
                          <span className="text-xs font-semibold text-slate-700">Before photo</span>
                          {citizenBeforePhoto && !beforeFile ? (
                            <>
                              <img
                                src={citizenBeforePhoto.data_url}
                                alt="Citizen before photo"
                                className="h-14 w-20 rounded-lg object-cover ring-1 ring-emerald-300"
                              />
                              <span className="text-[10px] font-medium text-emerald-700">
                                Attached by citizen (click to replace)
                              </span>
                            </>
                          ) : (
                            <span className="max-w-full truncate text-[11px] text-slate-500">
                              {beforeFile ? beforeFile.name : "Click to choose image"}
                            </span>
                          )}
                          <input
                            type="file"
                            accept="image/*"
                            onChange={(e) => setBeforeFile(e.target.files?.[0] || null)}
                            className="sr-only"
                          />
                        </label>
                        <label className="flex cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-slate-300 bg-slate-50/60 px-3 py-3 text-center transition-colors hover:border-teal-400 hover:bg-teal-50/30">
                          <span className="text-xs font-semibold text-slate-700">After photo</span>
                          <span className="max-w-full truncate text-[11px] text-slate-500">
                            {afterFile ? afterFile.name : "Click to choose image"}
                          </span>
                          <input
                            type="file"
                            accept="image/*"
                            onChange={(e) => setAfterFile(e.target.files?.[0] || null)}
                            className="sr-only"
                          />
                        </label>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => setShowGpsFields((v) => !v)}
                          className="text-[11px] font-medium text-indigo-700 hover:underline"
                        >
                          {showGpsFields ? "Hide GPS coordinates" : "+ Add GPS coordinates (optional)"}
                        </button>
                        <Button
                          size="sm"
                          disabled={(!beforeFile && !citizenBeforePhoto) || !afterFile || verifyingPhotos}
                          onClick={async () => {
                            if ((!beforeFile && !citizenBeforePhoto) || !afterFile || !detail) return;
                            setVerifyingPhotos(true);
                            const readB64 = (file: File) =>
                              new Promise<string>((resolve, reject) => {
                                const reader = new FileReader();
                                reader.onload = () => resolve(String(reader.result || ""));
                                reader.onerror = () => reject(new Error("Could not read file"));
                                reader.readAsDataURL(file);
                              });
                            try {
                              const [b64Before, b64After] = await Promise.all([
                                beforeFile ? readB64(beforeFile) : Promise.resolve(citizenBeforePhoto!.data_url),
                                readB64(afterFile),
                              ]);
                              const beforeGps =
                                beforeLat.trim() && beforeLon.trim()
                                  ? { lat: Number(beforeLat), lon: Number(beforeLon) }
                                  : null;
                              const afterGps =
                                afterLat.trim() && afterLon.trim()
                                  ? { lat: Number(afterLat), lon: Number(afterLon) }
                                  : null;
                              await api.verifyRepair(detail.grievance.grievance_code, {
                                before_image_b64: b64Before,
                                after_image_b64: b64After,
                                before_filename: beforeFile ? beforeFile.name : citizenBeforePhoto!.filename,
                                after_filename: afterFile.name,
                                before_gps: beforeGps,
                                after_gps: afterGps,
                              });
                              const vers = await api.listVerifications(detail.grievance.grievance_code);
                              setVerifications(vers);
                              setToast({ kind: "success", text: "Repair photos analyzed (human review required)." });
                            } catch (err) {
                              const msg = err instanceof Error ? err.message : "Could not inspect uploaded photos.";
                              console.error("Photo verification error:", err);
                              setToast({
                                kind: "error",
                                text:
                                  msg.includes("404") || msg.toLowerCase().includes("not found")
                                    ? "Backend is still deploying or endpoint not ready yet. Please retry in a minute."
                                    : msg || "Could not inspect uploaded photos.",
                              });
                            } finally {
                              setVerifyingPhotos(false);
                            }
                          }}
                          className="h-8 rounded-lg bg-teal-700 px-3.5 text-xs font-semibold text-white hover:bg-teal-800"
                        >
                          {verifyingPhotos ? "Checking..." : "Verify Photos"}
                        </Button>
                      </div>

                      {showGpsFields && (
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 text-[11px]">
                          <input
                            type="text"
                            value={beforeLat}
                            onChange={(e) => setBeforeLat(e.target.value)}
                            placeholder="Before lat"
                            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                          />
                          <input
                            type="text"
                            value={beforeLon}
                            onChange={(e) => setBeforeLon(e.target.value)}
                            placeholder="Before lon"
                            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                          />
                          <input
                            type="text"
                            value={afterLat}
                            onChange={(e) => setAfterLat(e.target.value)}
                            placeholder="After lat"
                            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                          />
                          <input
                            type="text"
                            value={afterLon}
                            onChange={(e) => setAfterLon(e.target.value)}
                            placeholder="After lon"
                            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5"
                          />
                        </div>
                      )}

                      <p className="text-[11px] text-slate-400">
                        AI checks assist review only — a human officer must approve every repair.
                      </p>
                      </>
                      )}

                      {isAdmin && verifications.length === 0 && (
                        <p className="text-xs text-slate-500">
                          Waiting for field worker proof photos and department officer review.
                        </p>
                      )}

                      {!isAdmin && verifications.length > 0 && (
                        <div className="flex flex-wrap justify-end gap-2 pt-1">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={async () => {
                              try {
                                const r = await api.sendBackToWorker(
                                  detail.grievance.grievance_code,
                                  "Officer review requested re-work / clearer proof photos."
                                );
                                await Promise.all([loadDetail(detail.grievance.grievance_code), loadCore()]);
                                setToast({
                                  kind: "success",
                                  text: r.dispatch?.message || "Sent back to field worker.",
                                });
                              } catch {
                                setToast({ kind: "error", text: "Could not send back to worker." });
                              }
                            }}
                            className="h-8 rounded-lg border-red-200 bg-red-50 text-xs font-semibold text-red-800 hover:bg-red-100"
                          >
                            Send Back to Worker
                          </Button>
                        </div>
                      )}

                      {verifications.length > 0 && (
                        <div className="space-y-2 pt-1">
                          {verifications.map((v) => (
                            <div
                              key={v.id}
                              className={`space-y-2 rounded-xl p-3 text-xs ${
                                v.verdict === "SUSPICIOUS_HUMAN_REVIEW"
                                  ? "bg-red-50/80 ring-1 ring-red-200"
                                  : v.verdict === "NEEDS_MORE_EVIDENCE"
                                  ? "bg-amber-50/80 ring-1 ring-amber-200"
                                  : "bg-emerald-50/80 ring-1 ring-emerald-200"
                              }`}
                            >
                              <div className="flex flex-wrap items-center justify-between gap-1.5">
                                <span className="font-mono text-[10px] text-slate-500">
                                  #{v.before_sha256} → #{v.after_sha256}
                                </span>
                                <Badge
                                  variant={
                                    v.verdict === "SUSPICIOUS_HUMAN_REVIEW"
                                      ? "destructive"
                                      : v.verdict === "NEEDS_MORE_EVIDENCE"
                                      ? "warning"
                                      : "success"
                                  }
                                >
                                  {v.verdict === "SUSPICIOUS_HUMAN_REVIEW"
                                    ? "Suspicious"
                                    : v.verdict === "NEEDS_MORE_EVIDENCE"
                                    ? "Uncertain"
                                    : "Matched"}
                                </Badge>
                              </div>
                              {v.matched.length > 0 && (
                                <div className="space-y-0.5 text-[11px] text-emerald-900">
                                  {v.matched.map((m, i) => (
                                    <p key={`m-${i}`}>✓ {m}</p>
                                  ))}
                                </div>
                              )}
                              {v.suspicious.length > 0 && (
                                <div className="space-y-0.5 text-[11px] text-red-900">
                                  {v.suspicious.map((s, i) => (
                                    <p key={`s-${i}`}>! {s}</p>
                                  ))}
                                </div>
                              )}
                              {v.uncertain.length > 0 && (
                                <div className="space-y-0.5 text-[11px] text-amber-900">
                                  {v.uncertain.map((u, i) => (
                                    <p key={`u-${i}`}>? {u}</p>
                                  ))}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </div>

                {(TRANSITION_OPTIONS[detail.grievance.status] || []).length > 0 && (() => {
                  const isRoutineAutoResolved =
                    detail.grievance.status === "RESOLUTION_SUBMITTED" &&
                    !detail.grievance.sensitive &&
                    !detail.grievance.identity_hiding;
                  const heading = isAdmin ? "Supervisor Override (Validated Transition)" : t(lang, "officerAction");
                  const toggleLabel = isAdmin ? "Supervisor Override" : "Escalate / Override";

                  return (
                    <div className="space-y-2.5">
                      {isRoutineAutoResolved && (
                        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-emerald-50/80 px-3.5 py-2.5 text-emerald-900 ring-1 ring-emerald-200/70">
                          <span className="inline-flex items-center gap-1.5 font-medium">
                            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                            Handled automatically by AI — awaiting citizen confirmation. No manual action needed.
                          </span>
                        </div>
                      )}

                      {(isAdmin || isRoutineAutoResolved) && (
                        <button
                          type="button"
                          onClick={() => setShowManualAction((v) => !v)}
                          className="flex w-full items-center justify-between rounded-xl bg-slate-100/80 px-3.5 py-2 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-200/70"
                        >
                          <span>{showManualAction ? `Hide ${toggleLabel}` : `Open ${toggleLabel}`}</span>
                          <span className="text-[11px] font-normal text-slate-500">
                            {isAdmin ? "Optional override" : "If issue needs escalation"}
                          </span>
                        </button>
                      )}

                      {showManualAction && (
                        <form
                          onSubmit={handleStatusUpdate}
                          className="space-y-2.5 rounded-xl bg-indigo-50/40 p-3.5 ring-1 ring-indigo-100"
                        >
                          <p className="font-semibold text-slate-900">{heading}</p>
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
                            placeholder={
                              isAdmin
                                ? "Supervisor reason (logged in audit trail)"
                                : "Officer reason (logged in audit trail)"
                            }
                            required
                            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-900 focus:border-indigo-600 focus:outline-none"
                          />
                          <input
                            type="text"
                            value={resolutionText}
                            onChange={(e) => setResolutionText(e.target.value)}
                            placeholder="Resolution note for citizen (optional)"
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
                    </div>
                  );
                })()}

                <div className="space-y-2">
                  <p className="font-semibold text-slate-900">{t(lang, "auditLogTitle")}</p>
                  {detail.audit_logs.map((a, idx) => {
                    const isAi = a.actor === "AI_SYSTEM";
                    return (
                      <div
                        key={`${a.timestamp}-${idx}`}
                        className={`rounded-xl p-3 ${isAi ? "bg-indigo-50/50" : "bg-teal-50/50"}`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1">
                          <span
                            className={`inline-flex items-center gap-1 font-semibold ${
                              isAi ? "text-indigo-900" : "text-teal-900"
                            }`}
                          >
                            {isAi ? <Bot className="h-3.5 w-3.5" /> : <UserCheck className="h-3.5 w-3.5" />}
                            {a.actor} · {a.action}
                          </span>
                          {a.confidence !== null && (
                            <span className="text-[11px] text-slate-500">
                              {Math.round(a.confidence * 100)}%
                            </span>
                          )}
                        </div>
                        <p className="mt-1 break-words text-slate-700">{a.reasoning}</p>
                      </div>
                    );
                  })}
                </div>
              </div>
            </motion.aside>
          </div>
        )}
      </AnimatePresence>

      <ToastBanner toast={toast} onClose={() => setToast(null)} />
    </div>
  );
}
