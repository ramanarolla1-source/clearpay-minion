import argparse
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
    return chr(10).join(lines)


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
        prompt_lines = [
            "Format the local JSON pre-settlement audit ledger below into a clear, executive Markdown",
            "Pre-Settlement Clearance Report following the policy rules provided.",
            "Base every figure strictly on the JSON ledger and do not emit tool-call JSON syntax.",
            "",
            "POLICY SKILL:",
            skill_text,
            "",
            "VERIFIED AUDIT LEDGER:",
            json.dumps(audit_summary, indent=2),
        ]
        prompt = chr(10).join(prompt_lines)
        with Agent(
            instructions="You are ClearPay Minion, a deterministic B2B pre-settlement compliance reporter.",
            config_path=".openminion/agents.json",
            agent_id="default",
            session_id=session_id,
            tools=[],
        ) as agent:
            result = agent.run(prompt)
            report_md = getattr(result, "text", None) or str(result)

    print("=" * 64)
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
