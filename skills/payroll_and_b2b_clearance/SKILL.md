---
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
