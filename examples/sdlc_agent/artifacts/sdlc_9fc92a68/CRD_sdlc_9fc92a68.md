# Change Request Document (CRD)

## Document Title
Instant Micro-Withdrawals Enhancement for Cortex Digital Withdrawal Service

## CRD ID
CRD-DW-2026-001

## Version
1.0

## Target Application
Cortex Digital Withdrawal Service (`digital_withdrawal`)

---

## 1. Executive Summary & Business Problem Statement
During peak hours, the Cortex Digital Withdrawal Service experiences a 32% customer drop-off rate on mobile banking withdrawal transactions due to batch clearing cycles that take between 2 to 6 hours. Retail users demand immediate fund availability in their designated accounts. The bank requires launching **Instant Micro-Withdrawals** for amounts less than $2,500 USD equivalent, enabling authenticated retail users to disburse funds instantly across real-time payment rails such as FedNow and RTP. This capability must be supported by real-time balance holds on the core double-entry ledger and sub-second fraud evaluation to ensure security and compliance.

---

## 2. In-Scope Functional Capabilities
1. **Real-Time Balance Hold Reservation**
   - Prior to executing external disbursement, the Withdrawal Service must call the Core Ledger to place a balance hold in the state `PENDING_DISBURSEMENT`.
   - Prevent account overdraft and race conditions from concurrent transactions.

2. **Automated Real-Time Fraud & AML Risk Scoring**
   - Integrate with Cortex Fraud Engine via `POST /risk/evaluate`.
   - Auto-approve risk scores below 25.
   - Escalate risk scores between 25 and 74 for biometric step-up authentication.
   - Auto-cancel transactions and release holds for risk scores 75 and above.

3. **Daily Velocity Policy Enforcement**
   - Enforce 24-hour cumulative withdrawal limits of $5,000 USD for Tier 2 KYC accounts, consistent with anti-smurfing compliance policies.

4. **Idempotency & Resiliency**
   - Enforce client idempotency using mandatory `X-Idempotency-Key` headers (UUIDv4), cached in Redis for 24 hours to prevent duplicate processing.

5. **Event Streaming**
   - Publish immutable Change Data Capture (CDC) state change events to Kafka topics: `withdrawal.initiated`, `withdrawal.reserved`, and `withdrawal.completed`.

---

## 3. Explicit Out-of-Scope Demarcations
- Over-the-counter teller cash withdrawals at physical branches.
- Direct cryptocurrency or stablecoin disbursements (deferred to Phase 3).
- Manual override workflows for account holds exceeding $50,000 USD.

---

## 4. Impacted Stakeholders & Actors
- Product Owner (Jane Doe, Head of Retail Banking Products)
- Principal Enterprise Architect (Alex Vance)
- Chief Risk & Compliance Officer (Marcus Sterling)
- Core Banking Ledger Technical Lead (Sarah Chen)
- Compliance Officer
- Security Architect
- Retail authenticated users initiating withdrawals

---

## 5. Referenced Jira Tickets & Work Items
- `DW-1024`: Instant Micro-Disbursement Engine & Hold Management
- `DW-1025`: Real-Time Risk Scoring Integration with Cortex Fraud Engine
- `AES-256`: Encryption standards (referenced for PCI-DSS compliance)
- `KB-005`: Digital Withdrawal architecture contracts alignment

---

## 6. Non-Functional Constraints
- P99 end-to-end latency must be under 850 milliseconds.
- PCI-DSS Level 1 compliance.
- Zero-trust TLS 1.3 encryption in transit.
- AES-256 field encryption for account numbers and Personally Identifiable Information (PII).
- Real-time AML scoring with sub-second response times.
- Full double-entry ledger reconciliation with immutable transaction audit reference numbers.

---

## 7. Explicit Assumptions
- The double-entry ledger supports reservation holds in the `PENDING_DISBURSEMENT` state.
- Upstream fraud engine latency is less than 150 milliseconds.
- Real-time payment rails (FedNow, RTP) support instant settlement for micro-withdrawals.
- Redis caching infrastructure is available and reliable for idempotency key storage.

---

## 8. Open Questions / Missing Information
- None explicitly stated in the source input.

---

## 9. Knowledge & Architecture References
- The Cortex Digital Withdrawal platform supports multiple channels including Mobile iOS, Mobile Android, Web Portal, and Open Banking APIs [DW-KB-001].
- Withdrawal velocity and tier limits are governed by KYC tiers, with Tier 2 accounts capped at $5,000/day [DW-KB-002].
- The CRD must align with existing Digital Withdrawal architecture contracts [KB-005].

---

# End of Document