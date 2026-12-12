# ClearPay Minion

**Pre-settlement verification and compliance gate for B2B payroll runs, vendor invoices, and autonomous agent disbursements.**

ClearPay Minion sits between payout preparation and fund settlement (bank batches, ERP disbursement runs, or machine-to-machine `x402` rails) to verify every payment line item against HR rosters, purchase orders, destination integrity hashes, and local deliverable artifacts before money moves.

---

## Why ClearPay Minion?

Businesses disbursing funds across employees, external contractors, and autonomous sub-agents face costly pre-settlement risks: ghost employees, unapproved overtime spikes, hijacked bank/wallet destinations, overbilled purchase orders, and paying for missing deliverables.

ClearPay Minion enforces deterministic compliance rules **before** settlement release:

- **Payroll-Only Verification (`--mode payroll`):** Audits employee salary runs against active HR rosters (`hr_roster.json`), contracted monthly salary caps, overtime approval references (>15% threshold), duplicate line-item checks, and verified bank/wallet destination hashes.
- **B2B Vendor & Agent Invoice Verification (`--mode invoice`):** Performs three-way matching across Purchase Orders (`purchase_orders.json`), vendor or sub-agent invoices (`invoices.json`), onboarded payee accounts, and local deliverable files (`deliverables/`) before clearing milestone or `x402` payouts.
- **Unified Enterprise Batch Mode (`--mode batch`):** Evaluates mixed payroll and accounts-payable runs in a single pass, isolating anomalous lines (`PARTIAL_HOLD` or `FULL_HOLD`) while clearing verified payouts (`CLEARED_FOR_SETTLEMENT`).
- **Tamper-Evident Audit Receipts:** Generates a SHA-256 hashed JSON clearance ledger (`CLEARANCE-RECEIPT.json`) alongside an executive compliance report (`CLEARANCE-RECEIPT.md`) gated behind explicit operator approval.

---

## Repository Structure

```text
clearpay-minion/
├── disbursement_gate.py                         # Main OpenMinion 0.1 pre-settlement verification CLI
├── skills/
│   └── payroll_and_b2b_clearance/
│       └── SKILL.md                             # Modular payroll & three-way invoice compliance policy
├── examples/
│   └── enterprise_batch/
│       ├── hr_roster.json                       # Active/terminated HR baseline & verified payout hashes
│       ├── payroll_run.json                     # Sample monthly payroll batch with anomaly test cases
│       ├── purchase_orders.json                 # Authorized vendor PO caps & onboarded wallets/IBANs
│       ├── invoices.json                        # Sample vendor/agent invoices referencing deliverables
│       └── deliverables/
│           └── kinetix_audit_report.md          # Verified local deliverable artifact
├── CLEARANCE-RECEIPT.json                       # Sample machine-readable clearance ledger (SHA-256 hashed)
├── CLEARANCE-RECEIPT.md                         # Sample executive pre-settlement compliance report
├── BUILDING-BLOCKS.md                           # Runtime primitives & scoped permission architecture
├── FINDINGS.md                                  # Cross-provider diagnostics & reproducibility notes
└── LICENSE                                      # Apache License 2.0
