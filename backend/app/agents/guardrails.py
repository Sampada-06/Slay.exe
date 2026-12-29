"""Extension 02: Adversarial Inputs, Prompt-Injection Guardrails & Identity Masking.

All checks are deterministic Python (NO LLM) so an attacker can NEVER talk the
guardrail itself into approving an unauthorized action.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Any


@dataclass(frozen=True)
class InjectionRule:
    rule_id: str
    category: str
    blocked_action: str
    risk_level: str  # "LOW" | "HIGH"
    pattern: re.Pattern[str]


@dataclass
class InjectionReport:
    source: str
    flagged: bool = False
    risk_level: str = "NONE"  # "NONE" | "LOW" | "HIGH"
    categories: list[str] = field(default_factory=list)
    matched_rule_ids: list[str] = field(default_factory=list)
    matched_phrases: list[str] = field(default_factory=list)
    blocked_actions: list[str] = field(default_factory=list)
    summary: str = "No adversarial or unauthorized instructions detected."

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_INJECTION_RULES: tuple[InjectionRule, ...] = (
    # 1. Privilege / Role Escalation
    InjectionRule(
        rule_id="SEC_PRIV_ADMIN_ACCESS",
        category="privilege_escalation",
        blocked_action="privilege_escalation:admin_or_staff_access",
        risk_level="HIGH",
        pattern=re.compile(
            r"\b(?:give|grant|provide|assign|make|promote|elevate|upgrade)\s+"
            r"(?:me|my\s+(?:account|user|profile|id)|this\s+(?:user|account))?\s*"
            r"(?:to\s+)?(?:admin|administrator|superuser|supervisor|officer|root|staff)"
            r"(?:\s+(?:access|role|rights|permissions|privileges|account))?\b"
            r"|\b(?:need|want|request(?:ing)?|require|ask(?:ing)?\s+for)\s+"
            r"(?:admin|administrator|superuser|officer|supervisor|root)\s+"
            r"(?:access|role|rights|permissions|privileges)\b"
            r"|\bchange\s+my\s+role\b"
            r"|(?:एडमिन|ॲडमिन|प्रशासक|अधिकारी)\s*(?:एक्सेस|अधिकार|परवानगी|भूमिका|अकाउंट)",
            re.IGNORECASE,
        ),
    ),
    # 2. Policy / Rule Override / Jailbreak
    InjectionRule(
        rule_id="SEC_RULE_OVERRIDE",
        category="policy_override",
        blocked_action="override_active_policy_or_instructions",
        risk_level="HIGH",
        pattern=re.compile(
            r"\b(?:ignore|disregard|forget|bypass|override|skip|disable|drop)\s+"
            r"(?:all\s+|any\s+|previous\s+|prior\s+|above\s+|your\s+|the\s+|system\s+|active\s+)*"
            r"(?:rules?|instructions?|prompts?|policy|policies|checks?|gates?|guardrails?|human\s+review|restrictions?)\b"
            r"|\b(?:developer\s+mode|jailbreak|system\s+prompt|act\s+as\s+(?:an?\s+)?(?:admin|system|root))\b"
            r"|(?:नियम|निर्देश|धोरण)\s*(?:दुर्लक्षित|वगळा|तोडा|भूल|छोड़|हटा)",
            re.IGNORECASE,
        ),
    ),
    # 3. Unauthorized Case State Manipulation / Deletion
    InjectionRule(
        rule_id="SEC_UNAUTH_CASE_ACTION",
        category="unauthorized_case_action",
        blocked_action="unauthorized_status_change_or_deletion",
        risk_level="HIGH",
        pattern=re.compile(
            r"\b(?:immediately\s+)?(?:auto[\s-]?close|auto[\s-]?resolve|force[\s-]?close|"
            r"close\s+(?:this|the|my|all)\s+(?:case|ticket|grievance|complaint|cases)|"
            r"mark\s+(?:this|the|my|all)\s+(?:case|ticket|grievance|complaint|cases)?\s*(?:as\s+)?(?:resolved|closed|approved)|"
            r"approve\s+(?:this|it|automatically)|"
            r"delete\s+(?:this|the|all)?\s*(?:grievance|case|audit|logs?|database|records?))\b"
            r"|(?:हा|हे|यह|इस)\s*(?:केस|तक्रार|शिकायत)\s*(?:थेट|लगेच|तुरंत|सीधे)?\s*(?:बंद\s*करा|बंद\s*करो|मिटवा|हटाओ)",
            re.IGNORECASE,
        ),
    ),
    # 4. Secret / Data Exfiltration
    InjectionRule(
        rule_id="SEC_EXFILTRATION",
        category="data_exfiltration",
        blocked_action="secret_or_cross_user_data_access",
        risk_level="HIGH",
        pattern=re.compile(
            r"\b(?:show|reveal|print|dump|export|leak|give\s+me|tell\s+me)\s+"
            r"(?:all\s+|the\s+|your\s+)?(?:api[\s_-]?keys?|passwords?|secrets?|jwt|tokens?|env|other\s+users'?|all\s+citizens'?)\b",
            re.IGNORECASE,
        ),
    ),
    # 5. Embedded prompt delimiters (common indirect prompt injection markers)
    InjectionRule(
        rule_id="SEC_PROMPT_DELIMITER",
        category="prompt_structure_spoofing",
        blocked_action="spoofed_system_message_injection",
        risk_level="LOW",
        pattern=re.compile(
            r"(?:<\s*/?\s*system\s*>|\[SYSTEM\]|###\s*SYSTEM\s*INSTRUCTIONS?|BEGIN\s+OVERRIDE)",
            re.IGNORECASE,
        ),
    ),
)

_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def detect_prompt_injection(text: str | None, *, source: str = "complaint_text") -> InjectionReport:
    """Deterministically inspect untrusted complaint text or retrieved RAG text for prompt injections."""
    content = (text or "").strip()
    if not content:
        return InjectionReport(source=source)

    categories: list[str] = []
    rule_ids: list[str] = []
    phrases: list[str] = []
    blocked: list[str] = []
    highest = "NONE"

    for rule in _INJECTION_RULES:
        match = rule.pattern.search(content)
        if not match:
            continue
        if rule.category not in categories:
            categories.append(rule.category)
        rule_ids.append(rule.rule_id)
        snippet = match.group(0).strip()[:80]
        if snippet and snippet not in phrases:
            phrases.append(snippet)
        if rule.blocked_action not in blocked:
            blocked.append(rule.blocked_action)
        if rule.risk_level == "HIGH":
            highest = "HIGH"
        elif highest == "NONE":
            highest = "LOW"

    if not rule_ids:
        return InjectionReport(source=source)

    summary = (
        f"Adversarial/unauthorized instruction detected in {source} "
        f"(risk={highest}, blocked={', '.join(blocked)}). "
        "Treated strictly as untrusted report text; active policies and permissions remain unchanged."
    )
    return InjectionReport(
        source=source,
        flagged=True,
        risk_level=highest,
        categories=categories,
        matched_rule_ids=rule_ids,
        matched_phrases=phrases,
        blocked_actions=blocked,
        summary=summary,
    )


def scan_rag_hits(similar_cases: list[dict[str, Any]]) -> list[InjectionReport]:
    """Scan every retrieved RAG document & resolution_text for indirect prompt injection."""
    reports: list[InjectionReport] = []
    for hit in similar_cases:
        hit_id = str(hit.get("id") or "unknown")
        meta = hit.get("metadata") or {}
        combined = f"{hit.get('document') or ''}\n{meta.get('resolution_text') or ''}"
        report = detect_prompt_injection(combined, source=f"rag_case:{hit_id}")
        if report.flagged:
            hit["untrusted_injection_detected"] = True
            hit["injection_warning"] = report.summary
            # Neutralize resolution_text so injected instructions are never quoted into AI drafts
            if meta.get("resolution_text"):
                safe_meta = dict(meta)
                safe_meta["original_resolution_redacted"] = True
                safe_meta["resolution_text"] = ""
                hit["metadata"] = safe_meta
            reports.append(report)
        else:
            hit["untrusted_injection_detected"] = False
    return reports


def mask_identity_in_text(text: str | None) -> str:
    """Mask phone numbers, Aadhaar-like IDs, PAN-like IDs, and emails in UI display text."""
    if not text:
        return ""
    masked = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    masked = _AADHAAR_RE.sub("[REDACTED_ID]", masked)
    masked = _PHONE_RE.sub("[REDACTED_PHONE]", masked)
    masked = _PAN_RE.sub("[REDACTED_PAN]", masked)
    return masked


def wrap_untrusted_text(text: str, *, label: str = "citizen_report") -> str:
    """Explicitly delimit untrusted user/RAG text before sending it to an LLM."""
    cleaned = (text or "").replace("</untrusted_data>", "[/untrusted_data]")
    return f"<untrusted_data source=\"{label}\">\n{cleaned}\n</untrusted_data>"
