export interface UserSummary {
  id: number;
  name: string;
  mobile: string;
  email?: string | null;
  role: "citizen" | "worker" | "officer" | "admin";
  department_id: string | null;
  department_name?: string | null;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: UserSummary;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface IntakeDraft {
  language: "en" | "hi" | "mr";
  category_id: string | null;
  category: string | null;
  subcategory: string | null;
  description: string;
  broad_location_taluka: string | null;
  broad_location_locality: string | null;
  urgency: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  affected_population: "INDIVIDUAL" | "HOUSEHOLD" | "LOCALITY" | "COMMUNITY_WIDE";
  sentiment: string;
  missing_details: string[];
  confidence: number;
  ready_for_confirmation: boolean;
  reply: string;
}

export interface IntakeTurnResponse {
  draft: IntakeDraft;
  provider: string;
  model: string;
  latency_ms: number;
  fallback_used: boolean;
  trace_id: string | null;
  trace_url: string | null;
  ai_disclaimer: string;
}

export interface GrievanceItem {
  id: number;
  grievance_code: string;
  citizen_id: number | null;
  complaint_text: string;
  language: string;
  category_id: string | null;
  department_id: string | null;
  department_name?: string | null;
  broad_location_taluka: string | null;
  broad_location_locality: string | null;
  status: string;
  awaiting_human_review: boolean;
  review_status_label: string;
  priority: string;
  priority_score: number | null;
  urgency: string | null;
  sensitive: boolean;
  identity_hiding: boolean;
  security_flagged?: boolean;
  security_alerts?: Array<{
    source: string;
    risk_level: string;
    categories: string[];
    blocked_actions: string[];
    matched_rule_ids: string[];
    reasoning: string;
    timestamp: string;
  }>;
  policy_version?: string | null;
  extra_fields?: Record<string, string>;
  missing_schema_fields?: string[];
  missing_schema_prompts?: Array<{
    field_key: string;
    label: string;
    prompt_question: string;
    required: boolean;
    version_added: string;
  }>;
  reminder_count?: number;
  last_citizen_reminder_at?: string | null;
  escalation_level?: number;
  current_owner_role?: string;
  needs_human_intervention?: boolean;
  escalation_deadline_history?: Array<{
    from_level: number;
    from_owner_role: string;
    to_level: number;
    to_owner_role: string;
    previous_deadline: string | null;
    new_deadline: string | null;
    reason: string;
    trigger_key: string;
    escalated_at: string;
  }>;
  ai_status: string;
  sentiment: string | null;
  ai_summary: string | null;
  draft_resolution: string | null;
  resolution_text: string | null;
  confidence: number | null;
  policy_decision: string | null;
  policy_rule: string | null;
  incident_id: number | null;
  incident_code: string | null;
  worker_status?: string | null;
  worker_name?: string | null;
  sla_days: number | null;
  sla_deadline: string | null;
  breach_risk_score: number | null;
  breach_risk_reason: string | null;
  trace_id: string | null;
  trace_url: string | null;
  ai_disclaimer: string;
  created_at: string | null;
  updated_at: string | null;
  resolved_at: string | null;
}

export interface GrievanceDetailResponse {
  grievance: GrievanceItem;
  status_history: Array<{
    from_status: string | null;
    to_status: string;
    actor: string;
    reason: string | null;
    created_at: string;
  }>;
  audit_logs: Array<{
    actor: string;
    action: string;
    model: string | null;
    confidence: number | null;
    timestamp: string;
    reasoning: string;
    metadata: Record<string, unknown> | null;
  }>;
  escalations: Array<{
    id: number;
    reason: string;
    risk_score: number | null;
    escalated_by: string;
    status: string;
    created_at: string;
  }>;
  disputes: Array<{
    id: number;
    reason: string;
    status: string;
    created_at: string;
  }>;
  notifications?: Array<{
    channel: string;
    status: string;
    message: string;
    event?: string | null;
    created_at: string;
  }>;
}

export interface DepartmentBottleneck {
  department_id: string;
  department_name: string;
  open_count: number;
  historical_breach_rate: number;
  historical_median_days: number | null;
  bottleneck_score: number;
  insight: string;
}

export interface DashboardStats {
  total_grievances: number;
  by_status: Record<string, number>;
  sensitive_grievances: number;
  open_escalations: number;
  duplicate_incidents: number;
  department_open_load: Array<{ department_id: string; open_count: number }>;
  department_bottlenecks: DepartmentBottleneck[];
}

export interface IncidentGroup {
  id: number;
  incident_code: string;
  title: string;
  category_id: string | null;
  broad_location_taluka: string | null;
  broad_location_locality: string | null;
  status: string;
  grievance_count: number;
  grievances: Array<{
    grievance_code: string;
    status: string;
    awaiting_human_review: boolean;
    review_status_label: string;
    priority: string;
    complaint_text: string;
    similarity_score: number | null;
    created_at: string | null;
  }>;
  created_at: string | null;
}

export interface AgentEvent {
  event: string;
  grievance_code: string;
  agent: string;
  message: string;
  timestamp: string;
}

export interface DepartmentItem {
  department_id: string;
  department_name: string;
  service_scope: string;
  jurisdiction_type: string;
  is_real_contact: boolean;
}

export interface AdminAuditLogItem {
  id: number;
  grievance_code: string | null;
  department_id: string | null;
  actor: string;
  action: string;
  model: string | null;
  confidence: number | null;
  timestamp: string;
  reasoning: string;
}

export interface AdminAiMonitoring {
  langfuse_configured: boolean;
  langfuse_project_url: string | null;
  date: string;
  llm_today: {
    calls: number;
    cache_hits: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    fallbacks: number;
  };
  fallback_events: Array<{
    timestamp: string;
    resolved_provider: string;
    resolved_model: string;
    attempts: number;
    latency_ms: number;
    prior_errors: string[];
  }>;
  providers: {
    primary: string;
    secondary: string;
    tertiary: string;
  };
  ai_actions_today: number;
  pending_ai_grievances: number;
}

const TOKEN_KEY = "complain_solver_jwt";
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const resp = await fetch(apiUrl(path), { ...options, headers });
  if (!resp.ok) {
    const errBody = await resp.json().catch(() => ({ detail: resp.statusText }));
    const detail =
      typeof errBody.detail === "string"
        ? errBody.detail
        : JSON.stringify(errBody.detail || resp.statusText);
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const api = {
  login(mobile: string, password: string, email?: string) {
    return request<LoginResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ mobile, password, email: email || null }),
    });
  },
  firebaseLogin(id_token: string, name?: string, email?: string) {
    return request<LoginResponse>("/api/auth/firebase-login", {
      method: "POST",
      body: JSON.stringify({ id_token, name: name || null, email: email || null }),
    });
  },
  register(name: string, mobile: string, password: string, email?: string) {
    return request<LoginResponse>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ name, mobile, password, email: email || null }),
    });
  },
  me() {
    return request<UserSummary>("/api/auth/me");
  },
  intakeTurn(messages: ChatMessage[]) {
    return request<IntakeTurnResponse>("/api/intake/turn", {
      method: "POST",
      body: JSON.stringify({ messages }),
    });
  },
  createGrievance(payload: {
    complaint_text: string;
    language: string;
    category_id: string | null;
    broad_location_taluka: string | null;
    broad_location_locality: string | null;
    urgency: string;
    affected_population: string;
    sentiment: string;
    ai_summary: string;
    citizen_email?: string;
    confidence: number;
    confirmed: boolean;
    run_async?: boolean;
    client_request_id?: string;
  }) {
    return request<{
      grievance: GrievanceItem;
      pipeline: Record<string, unknown>;
      idempotent_replay?: boolean;
    }>("/api/grievances", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  listGrievances(params?: { status?: string; department_id?: string; sensitive?: boolean; mine?: boolean }) {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.department_id) qs.set("department_id", params.department_id);
    if (params?.sensitive !== undefined) qs.set("sensitive", String(params.sensitive));
    if (params?.mine) qs.set("mine", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<GrievanceItem[]>(`/api/grievances${suffix}`);
  },
  listDepartments() {
    return request<DepartmentItem[]>("/api/departments");
  },
  getGrievanceDetail(code: string) {
    return request<GrievanceDetailResponse>(`/api/grievances/${encodeURIComponent(code)}`);
  },
  confirmResolution(code: string) {
    return request<{ grievance: GrievanceItem }>(`/api/grievances/${encodeURIComponent(code)}/confirm`, {
      method: "POST",
    });
  },
  disputeResolution(code: string, reason: string) {
    return request<{ grievance: GrievanceItem; dispute_id: number }>(
      `/api/grievances/${encodeURIComponent(code)}/dispute`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
      }
    );
  },
  updateStatus(code: string, to_status: string, reason: string, resolution_text?: string) {
    return request<{ grievance: GrievanceItem }>(`/api/grievances/${encodeURIComponent(code)}/status`, {
      method: "PATCH",
      body: JSON.stringify({ to_status, reason, resolution_text: resolution_text || null }),
    });
  },
  assignDepartment(code: string, department_id: string, reason: string) {
    return request<{ grievance: GrievanceItem }>(`/api/grievances/${encodeURIComponent(code)}/assign`, {
      method: "PATCH",
      body: JSON.stringify({ department_id, reason }),
    });
  },
  dashboardStats() {
    return request<DashboardStats>("/api/dashboard/stats");
  },
  listIncidents() {
    return request<IncidentGroup[]>("/api/incidents");
  },
  runSlaScan(near_deadline_hours = 24.0, advance_hours = 0.0) {
    return request<{ escalated_count: number; escalated: Array<Record<string, unknown>> }>(
      `/api/admin/run-sla-scan?near_deadline_hours=${near_deadline_hours}&advance_hours=${advance_hours}`,
      { method: "POST" }
    );
  },
  adminAuditLogs(actorType: "all" | "ai" | "human" = "all") {
    return request<AdminAuditLogItem[]>(`/api/admin/audit-logs?actor_type=${actorType}&limit=100`);
  },
  adminAiMonitoring() {
    return request<AdminAiMonitoring>("/api/admin/ai-monitoring");
  },
  listPolicyVersions() {
    return request<{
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
    }>("/api/policies/versions");
  },
  getLiveSchema(categoryId: string, taluka: string | null) {
    const qs = new URLSearchParams({ category_id: categoryId });
    if (taluka) qs.set("taluka", taluka);
    return request<{
      active_version: string;
      fields: Array<{
        field_key: string;
        label: string;
        prompt_question: string;
        required: boolean;
        version_added: string;
      }>;
    }>(`/api/policies/schema?${qs.toString()}`);
  },
  applyPolicyPreset(preset: string) {
    return request<{
      status: string;
      version: string;
      message: string;
      updated_open_cases?: number;
      work_orders_created?: number;
      errors?: string[];
    }>("/api/policies/apply", {
      method: "POST",
      body: JSON.stringify({ preset }),
    });
  },
  submitMissingFields(code: string, fields: Record<string, string>) {
    return request<{
      grievance_code: string;
      extra_fields: Record<string, string>;
      missing_schema_fields: string[];
      policy_version: string;
    }>(`/api/grievances/${encodeURIComponent(code)}/fields`, {
      method: "POST",
      body: JSON.stringify({ fields }),
    });
  },
  getCurrentDraft() {
    return request<{
      draft: {
        id: number;
        messages: ChatMessage[];
        draft: IntakeDraft | null;
        urgency: string;
        status: string;
        reminder_count: number;
        updated_at: string | null;
      } | null;
    }>("/api/drafts/current");
  },
  saveCurrentDraft(messages: ChatMessage[], draft: IntakeDraft | null, urgency = "MEDIUM") {
    return request<{ draft: { id: number; status: string } }>("/api/drafts/current", {
      method: "PUT",
      body: JSON.stringify({ messages, draft, urgency }),
    });
  },
  discardCurrentDraft() {
    return request<{ discarded: number }>("/api/drafts/current", { method: "DELETE" });
  },
  runSilenceScan(silenceHours = 24.0) {
    return request<{
      reminded_grievance_count: number;
      urgent_flagged_codes: string[];
      reminded_draft_count: number;
      note: string;
    }>(`/api/admin/run-silence-scan?silence_hours=${silenceHours}`, { method: "POST" });
  },
  getHotspots() {
    return request<{
      summary: string;
      recurring_hotspots: Array<{
        hotspot_id: string;
        pattern_type: string;
        taluka: string;
        locality: string;
        episode_count: number;
        total_reports: number;
        span_days: number;
        returned_after_prior_repair: boolean;
        categories: string[];
        cited_cases: Array<{
          id: string;
          date: string;
          status: string;
          category: string;
          location: string;
        }>;
        possible_root_cause: string;
        uncertainty_note: string;
        recommended_action: string;
      }>;
      single_incident_clusters: Array<{
        pattern_type: string;
        taluka: string;
        locality: string;
        report_count: number;
        span_days: number;
        cited_cases: Array<{
          id: string;
          date: string;
          status: string;
          category: string;
          location: string;
        }>;
        explanation: string;
      }>;
    }>("/api/admin/hotspots");
  },
  listTasks(code: string) {
    return request<
      Array<{
        id: number;
        title: string;
        department_id: string | null;
        department_name: string | null;
        owner_name: string;
        deadline: string | null;
        status: string;
        blocking_task_title: string | null;
        can_start_now: boolean;
        required: boolean;
        loop_stopped: boolean;
        escalated_owner: string | null;
        transfer_history: Array<{
          from_dept: string;
          to_dept: string;
          reason: string;
          progress_made: boolean;
          loop_detected?: boolean;
        }>;
      }>
    >(`/api/grievances/${encodeURIComponent(code)}/tasks`);
  },
  spawnBurstPipeTasks(code: string) {
    return request<{ created: number }>(`/api/grievances/${encodeURIComponent(code)}/tasks`, {
      method: "POST",
      body: JSON.stringify({ preset: "burst_pipe" }),
    });
  },
  updateTaskStatus(taskId: number, status: "READY" | "IN_PROGRESS" | "COMPLETED") {
    return request<{ unblocked_tasks?: string[] }>(`/api/tasks/${taskId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  },
  transferTask(taskId: number, toDepartmentId: string, reason: string, progressMade = false) {
    return request<{ status: string; escalated_owner?: string; message?: string }>(
      `/api/tasks/${taskId}/transfer`,
      {
        method: "POST",
        body: JSON.stringify({
          to_department_id: toDepartmentId,
          reason,
          progress_made: progressMade,
        }),
      }
    );
  },
  retryGrievanceAi(code: string) {
    return request<{ grievance: GrievanceItem; pipeline: Record<string, unknown> }>(
      `/api/grievances/${encodeURIComponent(code)}/retry-ai`,
      { method: "POST" }
    );
  },
  listVerifications(code: string) {
    return request<
      Array<{
        id: number;
        grievance_id: number;
        before_sha256: string;
        after_sha256: string;
        verdict: string;
        matched: string[];
        suspicious: string[];
        uncertain: string[];
        change_summary: string;
        needs_human_review: boolean;
        uploaded_by: string;
        created_at: string | null;
        disclaimer: string;
      }>
    >(`/api/grievances/${encodeURIComponent(code)}/verifications`);
  },
  verifyRepair(
    code: string,
    payload: {
      before_image_b64: string;
      after_image_b64: string;
      before_filename?: string;
      after_filename?: string;
      before_gps?: { lat: number; lon: number } | null;
      after_gps?: { lat: number; lon: number } | null;
      before_taken_at?: string | null;
      after_taken_at?: string | null;
    }
  ) {
    return request<{
      verification: {
        id: number;
        grievance_id: number;
        before_sha256: string;
        after_sha256: string;
        verdict: string;
        matched: string[];
        suspicious: string[];
        uncertain: string[];
        change_summary: string;
        needs_human_review: boolean;
        uploaded_by: string;
        created_at: string | null;
        disclaimer: string;
      };
    }>(`/api/grievances/${encodeURIComponent(code)}/verify-repair`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  uploadBeforePhoto(code: string, image_b64: string, filename: string) {
    return request<{ attachment_id: number; filename: string; media_type: string; created_at: string | null }>(
      `/api/grievances/${encodeURIComponent(code)}/before-photo`,
      {
        method: "POST",
        body: JSON.stringify({ image_b64, filename }),
      }
    );
  },
  getBeforePhoto(code: string) {
    return request<{
      before_photo: {
        attachment_id: number;
        filename: string;
        media_type: string;
        data_url: string;
        uploaded_by: string | null;
        created_at: string | null;
      } | null;
    }>(`/api/grievances/${encodeURIComponent(code)}/before-photo`);
  },
  listWorkers(department_id?: string) {
    const qs = department_id ? `?department_id=${encodeURIComponent(department_id)}` : "";
    return request<
      Array<{
        id: number;
        name: string;
        department_id: string;
        mobile: string;
        status: "AVAILABLE" | "BUSY" | "OFFLINE";
        completed_count: number;
      }>
    >(`/api/workers${qs}`);
  },
  updateWorkerStatus(workerId: number, status: "AVAILABLE" | "BUSY" | "OFFLINE") {
    return request<{
      worker: {
        id: number;
        name: string;
        department_id: string;
        mobile: string;
        status: "AVAILABLE" | "BUSY" | "OFFLINE";
        completed_count: number;
      };
    }>(`/api/workers/${workerId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  },
  getGrievanceDispatch(code: string) {
    return request<{
      current: {
        id: number;
        worker_id: number;
        worker_name: string;
        status: string;
        attempt_number: number;
        offer_expires_at: string;
        work_deadline?: string | null;
        responded_at: string | null;
      } | null;
      linked_incident_worker: {
        worker_name: string;
        status: string;
        linked_grievance_code: string;
      } | null;
      history: Array<{
        id: number;
        worker_id: number;
        worker_name: string;
        status: string;
        attempt_number: number;
        offer_expires_at: string;
        work_deadline?: string | null;
        responded_at: string | null;
      }>;
    }>(`/api/grievances/${encodeURIComponent(code)}/dispatch`);
  },
  triggerWorkerDispatch(code: string, timeout_seconds = 45, work_deadline?: string | null) {
    return request<{ status: string; message: string; worker_name?: string; offer_expires_at?: string; work_deadline?: string | null }>(
      `/api/grievances/${encodeURIComponent(code)}/dispatch`,
      {
        method: "POST",
        body: JSON.stringify({ timeout_seconds, work_deadline: work_deadline || null }),
      }
    );
  },
  manualAssignWorker(code: string, worker_id: number, work_deadline?: string | null) {
    return request<{ status: string; worker_name: string; work_deadline: string; message: string }>(
      `/api/grievances/${encodeURIComponent(code)}/manual-assign-worker`,
      {
        method: "POST",
        body: JSON.stringify({ worker_id, work_deadline: work_deadline || null }),
      }
    );
  },
  manualApproveProof(code: string, note?: string) {
    return request<{ status: string; message: string }>(
      `/api/grievances/${encodeURIComponent(code)}/manual-approve`,
      {
        method: "POST",
        body: JSON.stringify({ note: note || null }),
      }
    );
  },
  acceptDispatch(dispatchId: number) {
    return request<{ status: string; message: string }>(`/api/dispatches/${dispatchId}/accept`, {
      method: "POST",
    });
  },
  timeoutDispatch(dispatchId: number) {
    return request<{ message: string; next?: { status: string; message: string } }>(
      `/api/dispatches/${dispatchId}/timeout`,
      { method: "POST" }
    );
  },
  completeDispatch(dispatchId: number, resolution_note?: string) {
    return request<{ status: string; message: string }>(`/api/dispatches/${dispatchId}/complete`, {
      method: "POST",
      body: JSON.stringify({ resolution_note: resolution_note || null }),
    });
  },
  sendBackToWorker(code: string, reason: string) {
    return request<{ status: string; message?: string; dispatch?: { message: string } }>(
      `/api/grievances/${encodeURIComponent(code)}/send-back-to-worker`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
      }
    );
  },
  adminDecision(code: string, action: "HOLD" | "REJECT", reason: string) {
    return request<{ status: string; message: string }>(
      `/api/grievances/${encodeURIComponent(code)}/admin-decision`,
      {
        method: "POST",
        body: JSON.stringify({ action, reason }),
      }
    );
  },
  getMyWorkerPortal() {
    return request<{
      worker: {
        id: number;
        name: string;
        department_id: string;
        department_name: string;
        mobile: string;
        status: "AVAILABLE" | "BUSY" | "OFFLINE";
        completed_count: number;
      };
      jobs: Array<{
        dispatch_id: number;
        status: string;
        attempt_number: number;
        offer_expires_at: string;
        work_deadline?: string | null;
        responded_at: string | null;
        grievance_code: string;
        ai_summary: string;
        complaint_text: string;
        taluka: string | null;
        locality: string | null;
        grievance_status: string;
        priority: string;
        sla_deadline: string | null;
        verification: {
          verdict: string;
          matched: string[];
          suspicious: string[];
          uncertain: string[];
          change_summary: string;
        } | null;
      }>;
    }>("/api/worker/me");
  },
  updateMyWorkerStatus(status: "AVAILABLE" | "BUSY" | "OFFLINE") {
    return request<{ worker: { status: string } }>("/api/worker/me/status", {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  },
  mockWebhookEvents() {
    return request<{ count: number; events: Array<Record<string, unknown>> }>(
      "/api/webhooks/mock-receiver/events"
    );
  },
};
