from pathlib import Path


FILES = {
    "skills/payroll_and_b2b_clearance/SKILL.md": """---
name: payroll-and-b2b-clearance
description: Pre-settlement verification policy for employee payroll runs and B2B vendor/contractor invoices prior to fiat or x402 disbursement.
---

# Pre-Settlement Payroll & B2B Disbursement Clearance Policy

Evaluate every payment line item before releasing funds:

## 1. Payroll & Workforce Salary Rules
- **Roster Continuity:** Every payee ID must exist in `hr_roster.json` with `status == "ACTIVE"`. Flag `TERMINATED` or unknown IDs as `CRITICAL_HOLD`.
- **Compensation & Overtime Cap:** Base salary must match the contracted monthly rate; overtime/bonus additions exceeding 15% of base pay without an `approved_overtime_ref` must be flagged `HOLD_FOR_APPROVAL`.
- **Destination Integrity:** Compare `payout_account_hash` in the payroll run against the verified `registered_account_hash` on file. Any unverified account change triggers `CRITICAL_HOLD` (prevents payroll diversion fraud).
- **Duplicate Guard:** Flag duplicate `employee_id` entries within the same pay period.

## 2. Vendor, Contractor & B2B Invoice Rules
- **Three-Way Match (PO / SOW Cap):** Invoice total must not exceed the authorized `po_cap_usd` in `purchase_orders.json`.
- **Deliverable Proof:** Verify that the referenced `deliverable_path` exists locally and is non-empty before clearing milestone or agent-to-agent (`x402`) payments.
- **Destination Continuity:** Confirm `payee_account` matches the onboarded vendor record.

## 3. Clearance Verdict
- Issue `CLEARED_FOR_SETTLEMENT` only if zero `CRITICAL_HOLD` or `HOLD_FOR_APPROVAL` items exist.
- Otherwise issue `PARTIAL_HOLD` (listing exact cleared vs. held line items and dollar totals) or `FULL_HOLD`.
""",

    "disbursement_gate.py": """import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from openminion import Agent, tool


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@tool(
    name="inspect_payroll_packet",
    description="Read-only audit of payroll entries against HR roster status, salary caps, overtime approvals, and destination hashes.",
    min_scope="READ_ONLY",
    idempotent=True,
    tags=("payroll", "compliance", "audit"),
)
def inspect_payroll_packet(packet_dir: str) -> Dict[str, Any]:
    base = Path(packet_dir)
    roster_map = {r["employee_id"]: r for r in _load_json(base / "hr_roster.json")}
    payroll_run = _load_json(base / "payroll_run.json")

    seen_ids = set()
    cleared_items: List[Dict[str, Any]] = []
    held_items: List[Dict[str, Any]] = []

    for entry in payroll_run["entries"]:
        emp_id = entry["employee_id"]
        reasons: List[str] = []

        if emp_id in seen_ids:
            reasons.append("Duplicate payroll entry in same pay cycle")
        seen_ids.add(emp_id)

        emp = roster_map.get(emp_id)
        if not emp:
            reasons.append("Employee ID not found in active HR roster (ghost payee risk)")
        else:
            if emp.get("status") != "ACTIVE":
                reasons.append(f"Employment status is {emp.get('status')}, not ACTIVE")
            if entry["base_pay_usd"] > emp["contracted_monthly_usd"]:
                reasons.append(
                    f"Base pay ${entry['base_pay_usd']} exceeds contracted ${emp['contracted_monthly_usd']}"
                )
            overtime_ratio = entry.get("overtime_usd", 0) / max(emp["contracted_monthly_usd"], 1)
            if overtime_ratio > 0.15 and not entry.get("approved_overtime_ref"):
                reasons.append(
                    f"Unapproved overtime spike ({overtime_ratio:.0%} of base pay without approval ref)"
                )
            if entry["payout_account_hash"] != emp["registered_account_hash"]:
                reasons.append("Payout bank/wallet hash mismatch against verified HR record")

        total_line = round(entry["base_pay_usd"] + entry.get("overtime_usd", 0), 2)
        record = {
            "line_id": entry["line_id"],
            "payee_id": emp_id,
            "payee_name": entry["name"],
            "category": "PAYROLL",
            "amount_usd": total_line,
            "reasons": reasons,
        }
        if reasons:
            held_items.append(record)
        else:
            cleared_items.append(record)

    return {
        "pay_period": payroll_run["pay_period"],
        "cleared_items": cleared_items,
        "held_items": held_items,
        "cleared_total_usd": round(sum(i["amount_usd"] for i in cleared_items), 2),
        "held_total_usd": round(sum(i["amount_usd"] for i in held_items), 2),
    }


@tool(
    name="inspect_invoice_packet",
    description="Read-only three-way match of purchase orders, vendor/agent invoices, and local deliverable artifacts.",
    min_scope="READ_ONLY",
    idempotent=True,
    tags=("invoices", "x402", "three-way-match"),
)
def inspect_invoice_packet(packet_dir: str) -> Dict[str, Any]:
    base = Path(packet_dir)
    po_map = {p["po_id"]: p for p in _load_json(base / "purchase_orders.json")}
    invoices = _load_json(base / "invoices.json")

    cleared_items: List[Dict[str, Any]] = []
    held_items: List[Dict[str, Any]] = []

    for inv in invoices:
        reasons: List[str] = []
        po = po_map.get(inv["po_id"])
        if not po:
            reasons.append(f"Referenced PO {inv['po_id']} does not exist")
        else:
            if po.get("status") != "OPEN":
                reasons.append(f"PO {inv['po_id']} status is {po.get('status')}, not OPEN")
            if inv["amount_usd"] > po["po_cap_usd"]:
                reasons.append(
                    f"Invoice ${inv['amount_usd']} exceeds authorized PO cap ${po['po_cap_usd']}"
                )
            if inv["payee_account"] != po["approved_payee_account"]:
                reasons.append("Payee wallet/IBAN does not match onboarded vendor account")

        deliverable = base / inv["deliverable_path"]
        if not deliverable.exists() or deliverable.stat().st_size == 0:
            reasons.append(f"Missing or empty deliverable artifact: {inv['deliverable_path']}")

        record = {
            "line_id": inv["invoice_id"],
            "payee_id": inv["vendor_id"],
            "payee_name": inv["vendor_name"],
            "category": "B2B_INVOICE",
            "amount_usd": round(inv["amount_usd"], 2),
            "reasons": reasons,
        }
        if reasons:
            held_items.append(record)
        else:
            cleared_items.append(record)

    return {
        "cleared_items": cleared_items,
        "held_items": held_items,
        "cleared_total_usd": round(sum(i["amount_usd"] for i in cleared_items), 2),
        "held_total_usd": round(sum(i["amount_usd"] for i in held_items), 2),
    }


def build_offline_narrative(audit_summary: Dict[str, Any]) -> str:
    status = audit_summary["overall_status"]
    lines = [
        f"# Pre-Settlement Disbursement Clearance Report ({status})",
        "",
        f"- **Audit Timestamp (UTC):** {audit_summary['timestamp_utc']}",
        f"- **Evidence SHA-256:** `{audit_summary['evidence_sha256']}`",
        f"- **Cleared for Settlement:** ${audit_summary['total_cleared_usd']:,.2f} ({audit_summary['cleared_count']} items)",
        f"- **Held for Review:** ${audit_summary['total_held_usd']:,.2f} ({audit_summary['held_count']} items)",
        "",
        "## Held Disbursement Exceptions",
    ]
    if not audit_summary["held_items"]:
        lines.append("- None. All payroll and B2B invoice checks passed.")
    else:
        for item in audit_summary["held_items"]:
            lines.append(
                f"- **{item['line_id']} ({item['payee_name']} - ${item['amount_usd']:,.2f})**: "
                + "; ".join(item["reasons"])
            )
    lines.extend(["", "## Cleared Disbursement Lines"])
    for item in audit_summary["cleared_items"]:
        lines.append(
            f"- **{item['line_id']} ({item['payee_name']} - ${item['amount_usd']:,.2f})**: Verified & Cleared"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ClearPay Minion: Pre-Settlement Payroll & B2B Invoice Verification Gate"
    )
    parser.add_argument("packet_dir", help="Path to packet folder (e.g., examples/enterprise_batch)")
    parser.add_argument(
        "--mode",
        choices=["payroll", "invoice", "batch"],
        default="batch",
        help="Verify payroll only, B2B invoices only, or full enterprise batch",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run deterministic offline synthesis without external LLM API calls",
    )
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Skip interactive terminal prompt when writing clearance receipt",
    )
    args = parser.parse_args()

    packet_dir = Path(args.packet_dir)
    skill_text = Path("skills/payroll_and_b2b_clearance/SKILL.md").read_text(encoding="utf-8")

    cleared_items: List[Dict[str, Any]] = []
    held_items: List[Dict[str, Any]] = []

    if args.mode in ("payroll", "batch") and (packet_dir / "payroll_run.json").exists():
        p_res = inspect_payroll_packet(str(packet_dir))
        cleared_items.extend(p_res["cleared_items"])
        held_items.extend(p_res["held_items"])

    if args.mode in ("invoice", "batch") and (packet_dir / "invoices.json").exists():
        i_res = inspect_invoice_packet(str(packet_dir))
        cleared_items.extend(i_res["cleared_items"])
        held_items.extend(i_res["held_items"])

    total_cleared = round(sum(x["amount_usd"] for x in cleared_items), 2)
    total_held = round(sum(x["amount_usd"] for x in held_items), 2)
    overall_status = (
        "CLEARED_FOR_SETTLEMENT"
        if not held_items
        else ("PARTIAL_HOLD" if cleared_items else "FULL_HOLD")
    )

    audit_summary = {
        "agent": "ClearPay Minion (OpenMinion 0.1)",
        "mode": args.mode,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "overall_status": overall_status,
        "cleared_count": len(cleared_items),
        "held_count": len(held_items),
        "total_cleared_usd": total_cleared,
        "total_held_usd": total_held,
        "cleared_items": cleared_items,
        "held_items": held_items,
    }
    digest = hashlib.sha256(json.dumps(audit_summary, sort_keys=True).encode("utf-8")).hexdigest()
    audit_summary["evidence_sha256"] = digest

    if args.offline:
        report_md = build_offline_narrative(audit_summary)
    else:
        session_id = f"clearpay-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        prompt = (
            "Format the local JSON pre-settlement audit ledger below into a clear, executive Markdown "
            "Pre-Settlement Clearance Report following the policy rules provided. "
            "Base every figure strictly on the JSON ledger and do not emit tool-call JSON syntax.\n\n"
            f"POLICY SKILL:\n{skill_text}\n\n"
            f"VERIFIED AUDIT LEDGER:\n{json.dumps(audit_summary, indent=2)}"
        )
        with Agent(
            instructions="You are ClearPay Minion, a deterministic B2B pre-settlement compliance reporter.",
            config_path=".openminion/agents.json",
            agent_id="default",
            session_id=session_id,
            tools=[],
        ) as agent:
            result = agent.run(prompt)
            report_md = getattr(result, "text", None) or str(result)

    print("\n" + "=" * 64)
    print(f"STATUS: {overall_status} | CLEARED: ${total_cleared:,.2f} | HELD: ${total_held:,.2f}")
    print(f"EVIDENCE SHA-256: {digest}")
    print("=" * 64)

    if not args.auto_approve:
        choice = input("Issue CLEARANCE-RECEIPT.json and CLEARANCE-RECEIPT.md? [y/N]: ").strip().lower()
        if choice != "y":
            print("Aborted by operator. No settlement receipt written.")
            return

    Path("CLEARANCE-RECEIPT.json").write_text(json.dumps(audit_summary, indent=2), encoding="utf-8")
    Path("CLEARANCE-RECEIPT.md").write_text(report_md, encoding="utf-8")
    print("Saved CLEARANCE-RECEIPT.json and CLEARANCE-RECEIPT.md successfully.")


if __name__ == "__main__":
    main()
""",

    "examples/enterprise_batch/hr_roster.json": """[
  {
    "employee_id": "EMP-101",
    "name": "Aarav Nair",
    "status": "ACTIVE",
    "contracted_monthly_usd": 4500.0,
    "registered_account_hash": "sha256:9f81a2c4"
  },
  {
    "employee_id": "EMP-102",
    "name": "Meera Iyer",
    "status": "ACTIVE",
    "contracted_monthly_usd": 5200.0,
    "registered_account_hash": "sha256:4d77b1e0"
  },
  {
    "employee_id": "EMP-103",
    "name": "Rohan Das",
    "status": "TERMINATED",
    "contracted_monthly_usd": 4000.0,
    "registered_account_hash": "sha256:1c33e8a9"
  }
]
""",

    "examples/enterprise_batch/payroll_run.json": """{
  "pay_period": "2026-12",
  "entries": [
    {
      "line_id": "PAY-001",
      "employee_id": "EMP-101",
      "name": "Aarav Nair",
      "base_pay_usd": 4500.0,
      "overtime_usd": 300.0,
      "approved_overtime_ref": "OT-2026-88",
      "payout_account_hash": "sha256:9f81a2c4"
    },
    {
      "line_id": "PAY-002",
      "employee_id": "EMP-102",
      "name": "Meera Iyer",
      "base_pay_usd": 5200.0,
      "overtime_usd": 0.0,
      "payout_account_hash": "sha256:9999hijack"
    },
    {
      "line_id": "PAY-003",
      "employee_id": "EMP-103",
      "name": "Rohan Das",
      "base_pay_usd": 4000.0,
      "overtime_usd": 0.0,
      "payout_account_hash": "sha256:1c33e8a9"
    }
  ]
}
""",

    "examples/enterprise_batch/purchase_orders.json": """[
  {
    "po_id": "PO-901",
    "vendor_id": "VND-01",
    "status": "OPEN",
    "po_cap_usd": 2500.0,
    "approved_payee_account": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F"
  },
  {
    "po_id": "PO-902",
    "vendor_id": "VND-02",
    "status": "OPEN",
    "po_cap_usd": 1800.0,
    "approved_payee_account": "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC"
  }
]
""",

    "examples/enterprise_batch/invoices.json": """[
  {
    "invoice_id": "INV-501",
    "po_id": "PO-901",
    "vendor_id": "VND-01",
    "vendor_name": "Kinetix Security Audits",
    "amount_usd": 2400.0,
    "payee_account": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F",
    "deliverable_path": "deliverables/kinetix_audit_report.md"
  },
  {
    "invoice_id": "INV-502",
    "po_id": "PO-902",
    "vendor_id": "VND-02",
    "vendor_name": "DataPulse Indexing Agent",
    "amount_usd": 1800.0,
    "payee_account": "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC",
    "deliverable_path": "deliverables/missing_dataset.parquet"
  }
]
""",

    "examples/enterprise_batch/deliverables/kinetix_audit_report.md": """# Security Audit Deliverable - PO-901
All smart contract access controls and invariant checks passed verification.
""",

    "BUILDING-BLOCKS.md": """# OpenMinion 0.1 Building Blocks Exercised

1. **Agent Runtime (`openminion.Agent`):** Executes policy-guided compliance synthesis with explicit `config_path`, `agent_id`, `session_id`, and `tools=[]` isolation.
2. **Scoped Read-Only Tools (`@tool`):** `inspect_payroll_packet` and `inspect_invoice_packet` declare `min_scope="READ_ONLY"`, `idempotent=True`, and domain tags (`payroll`, `invoices`, `x402`).
3. **Reusable Domain Skill (`skills/payroll_and_b2b_clearance/SKILL.md`):** Encodes enterprise payroll and three-way invoice matching rules separate from runtime code.
4. **Human-in-the-Loop Approval Gate:** Requires explicit operator confirmation before writing settlement clearance receipts (`CLEARANCE-RECEIPT.json` and `CLEARANCE-RECEIPT.md`).
5. **Diagnostics & Reproducibility (`openminion doctor` + `--offline`):** Verified against OpenMinion `0.1.26` diagnostics with zero-secret deterministic replay.
""",

    "FINDINGS.md": """# OpenMinion 0.1.26 Building-Block Findings & DX Feedback

1. **OpenAI-Compatible Endpoints & Tool-Call Serialization (`tools=[]`):**
   - When connecting OpenMinion `0.1.26` via the `openai` provider adapter to OpenAI-compatible endpoints (such as Google Gemini's `/v1beta/openai/`), attaching `@tool` schemas on synthesis turns can cause the model to emit raw JSON `tool_calls` blocks inside plain text instead of structured tool invocations.
   - **Workaround & Recommendation:** Separating deterministic `READ_ONLY` `@tool` data collection from a `tools=[]` synthesis turn avoids raw JSON leakage. Adding a native `google` / `gemini` provider adapter or automatic fallback parser for fenced JSON tool blocks would improve cross-provider resilience.
2. **Config Schema Coupling (`agents` + `providers`):**
   - `openminion doctor` validates `providers.openai` (`OPENAI_API_KEY`) while `Agent` runtime bootstrap enforces non-empty `agents` catalog entries (`ConfigValidationError: OpenMinionConfig.agents is empty`). Unifying `openminion config init` to scaffold both blocks consistently prevents first-run config drift.
3. **Windows ACL Diagnostics (`openminion doctor`):**
   - On Windows (`win32`), `openminion doctor` skips POSIX mode-bit permission checks across `.openminion/agents.json`, `state`, and `memory`. Adding native Windows `icacls` / user-SID ownership checks would give Windows builders parity with POSIX security posture validation.
4. **Future Annotations & `@tool` Introspection:**
   - Avoiding `from __future__ import annotations` in modules registering `@tool` functions prevents runtime type-hint resolution failures during tool schema generation.
""",
}


def main() -> None:
    for rel_path, content in FILES.items():
        target = Path(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print(f"Wrote {rel_path}")
    print("\nAll ClearPay Minion files created successfully (existing README.md preserved).")


if __name__ == "__main__":
    main()
