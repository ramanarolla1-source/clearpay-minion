# ClearPay Minion

**Pre-settlement verification and compliance gate for B2B payroll runs, vendor invoices, and autonomous agent disbursements.**

ClearPay Minion sits between payout preparation and fund settlement (bank batches, ERP disbursement runs, or machine-to-machine `x402` rails) to verify every payment line item against HR rosters, purchase orders, destination integrity hashes, and local deliverable artifacts before money moves.

---

## Core Capabilities

- **Payroll-Only Verification (`--mode payroll`):** Audits employee salary runs against active HR rosters, contracted compensation caps, overtime approval references, duplicate line-item checks, and verified bank/wallet destination hashes.
- **B2B Vendor & Agent Invoice Verification (`--mode invoice`):** Performs deterministic three-way matching across Purchase Orders (POs), vendor or sub-agent invoices, onboarded payee accounts, and local deliverable files before clearing milestone or `x402` payouts.
- **Unified Enterprise Batch Mode (`--mode batch`):** Evaluates mixed payroll and accounts-payable runs in a single pass, isolating anomalous lines (`PARTIAL_HOLD` / `FULL_HOLD`) while clearing verified payouts (`CLEARED_FOR_SETTLEMENT`).
- **Tamper-Evident Audit Receipts:** Generates a SHA-256 hashed JSON clearance ledger (`CLEARANCE-RECEIPT.json`) alongside an executive compliance summary (`CLEARANCE-RECEIPT.md`) gated behind explicit operator approval.

---

## Architecture

1. **Deterministic Inspection (`READ_ONLY` Tools):** `inspect_payroll_packet` and `inspect_invoice_packet` evaluate local financial registers, HR records, POs, and deliverable artifacts without write access to treasury rails.
2. **Modular Policy Skill (`skills/payroll_and_b2b_clearance/SKILL.md`):** Separates business compliance rules (overtime thresholds, roster status checks, three-way match rules) from runtime execution so finance teams can customize thresholds without modifying Python code.
3. **Human-in-the-Loop Sign-Off:** Requires explicit operator confirmation before issuing final settlement clearance receipts, with an `--offline` deterministic mode for air-gapped or CI audit pipelines.

---

## Quick Start

1. **Verify Runtime Configuration:**
   ```bash
   openminion doctor
