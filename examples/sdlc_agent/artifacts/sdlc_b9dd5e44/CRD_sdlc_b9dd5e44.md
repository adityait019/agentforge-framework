# Change Request Document (CRD)

- **Change Request ID/title:** CRD-DW-2026-001 - Instant Micro-Withdrawals Enhancement for Cortex Digital Withdrawal Service

- **Business problem and objective:**  
  Customer churn analysis reveals a 32% drop-off in retail mobile banking withdrawals due to delayed disbursement. The bank requires introduction of Instant Micro-Withdrawals (less than $2,500 USD equivalent) with sub-second ledger balance reservation while maintaining automated real-time fraud scoring to improve customer experience and reduce churn.

- **Requested change and in-scope behavior:**  
  - Real-time balance holds on the core double-entry ledger before external payment rail dispatch.  
  - Integration with Cortex Real-Time Fraud Engine via `POST /risk/evaluate`.  
  - Daily velocity threshold checks with a $5,000 cumulative limit for Tier 2 KYC accounts.  
  - Idempotent API execution enforced via mandatory `X-Idempotency-Key` headers.  
  - Kafka event publication for withdrawal lifecycle events: `withdrawal.initiated`, `withdrawal.reserved`, and `withdrawal.completed`.

- **Out-of-scope items (if stated):**  
  - Physical ATM cash dispensed via NFC.  
  - Cryptocurrency or stablecoin settlement (deferred to Phase 3).

- **Actors / impacted users (if stated):**  
  - Product Owner  
  - Tech Lead  
  - Compliance Officer  
  - Security Architect

- **Acceptance criteria / business rules (as supplied):**  
  - P99 latency for instant micro-withdrawals must remain strictly under 850ms.  
  - PCI-DSS Level 1 compliance and immutable Change Data Capture (CDC) audit logging must be maintained.  
  - Real-time AML scoring must be integrated and operational.  
  - Withdrawal velocity limits enforced according to KYC tiers, specifically $5,000 daily limit for Tier 2 accounts.

- **Referenced Jira tickets:**  
  - DW-1024  
  - DW-1025  
  (Details not verified; tickets referenced in source input.)

- **Dependencies and constraints:**  
  - Double-entry ledger must support reservation holds.  
  - Upstream fraud engine latency assumed to be less than 150ms.  
  - P99 latency constraint of under 850ms for instant micro-withdrawals.  
  - PCI-DSS Level 1 compliance required.  
  - Real-time AML scoring integration mandatory.

- **Missing information / open questions:**  
  - Verification and detailed scope of Jira tickets DW-1024 and DW-1025 not available.  
  - Specific implementation details for Kafka event schema and topics not provided.  
  - Detailed security and compliance audit logging mechanisms not specified.

- **Explicit assumptions:**  
  - The double-entry ledger supports reservation holds as required for real-time balance holds.  
  - The Cortex Real-Time Fraud Engine responds within 150ms latency to support sub-second processing.

- **Knowledge regarding application architecture, policy, or current-state (if supplied):**  
  - Cortex Digital Withdrawal platform supports multiple channels including Mobile iOS, Android, Web Portal, and Open Banking APIs [DW-KB-001].  
  - Withdrawal velocity governed by KYC tiers with thresholds including Tier 2 max $5,000/day [DW-KB-002].  
  - Instant micro-withdrawals (< $2,500) bypass batch processing if fraud score < 25/100 and balance hold succeeds within 200ms [DW-KB-002].