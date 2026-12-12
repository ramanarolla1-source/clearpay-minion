# OpenMinion 0.1 Building Blocks Exercised

1. **Agent Runtime (`openminion.Agent`):** Executes policy-guided compliance synthesis with explicit `config_path`, `agent_id`, `session_id`, and `tools=[]` isolation.
2. **Scoped Read-Only Tools (`@tool`):** `inspect_payroll_packet` and `inspect_invoice_packet` declare `min_scope="READ_ONLY"`, `idempotent=True`, and domain tags (`payroll`, `invoices`, `x402`).
3. **Reusable Domain Skill (`skills/payroll_and_b2b_clearance/SKILL.md`):** Encodes enterprise payroll and three-way invoice matching rules separate from runtime code.
4. **Human-in-the-Loop Approval Gate:** Requires explicit operator confirmation before writing settlement clearance receipts (`CLEARANCE-RECEIPT.json` and `CLEARANCE-RECEIPT.md`).
5. **Diagnostics & Reproducibility (`openminion doctor` + `--offline`):** Verified against OpenMinion `0.1.26` diagnostics with zero-secret deterministic replay.
