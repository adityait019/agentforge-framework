```markdown
# Change Request Document (CRD)  
**CRD ID:** CRD-DW-2026-001  
**Version:** 1.0  
**Target Application:** Cortex Digital Withdrawal Service  

---

## 1. Executive Summary & Business Problem Statement  
During peak hours, the Cortex Digital Withdrawal Service experiences a 32% customer drop-off rate on mobile withdrawal transactions due to batch clearing cycles that take between 2 to 6 hours. Retail users demand immediate fund availability in their designated accounts. To address this, the bank proposes launching **Instant Micro-Withdrawals** (transactions under $2,500 USD equivalent) enabling authenticated retail users to disburse funds instantly across real-time payment rails such as FedNow and RTP. This enhancement requires real-time balance holds on the core double-entry ledger and sub-second fraud and AML risk evaluation to ensure compliance and operational integrity.

---

## 2. In-Scope Functional Capabilities  
1. **Real-Time Balance Hold Reservation**  
   - Prior to external disbursement execution, the Withdrawal Service must invoke the Core Ledger to place a balance hold in the `PENDING_DISBURSEMENT` state.  
   - Mechanisms to prevent account overdraft and race conditions from concurrent transactions must be implemented.  

2. **Automated Real-Time Fraud & AML Risk Scoring**  
   - Integrate with the Cortex Fraud Engine via `POST /risk/evaluate` API.  
   - Auto-approve transactions with risk scores below 25.  
   - Escalate transactions with scores between 25 and 74 for biometric step-up authentication.  
   - Auto-cancel transactions and release holds for scores 75 and above.  

3. **Daily Velocity Policy Enforcement**  
   - Enforce 24-hour cumulative withdrawal limits aligned with KYC tiers, specifically $5,000 USD for Tier 2 verified accounts, to comply with anti-smurfing regulations.  

4. **Idempotency & Resiliency**  
   - Enforce client request idempotency using mandatory `X-Idempotency-Key` headers (UUIDv4 format), with keys cached in Redis for 24 hours to prevent duplicate processing.  

5. **Event Streaming**  
   - Publish immutable Change Data Capture (CDC) state change events to Kafka topics: `withdrawal.initiated`, `withdrawal.reserved`, and `withdrawal.completed` for downstream processing and auditability.  

---

## 3. Explicit Out-of-Scope Demarcations  
- Over-the-counter teller cash withdrawals at physical bank branches.  
- Direct cryptocurrency or stablecoin disbursements (planned for Phase 3).  
- Manual override workflows for account holds exceeding $50,000 USD.  

---

## 4. Impacted Stakeholders & Actors  
- **Product Owner:** Jane Doe (Head of Retail Banking Products)  
- **Enterprise Architect:** Alex Vance (Principal Enterprise Architect)  
- **Compliance Officer:** Marcus Sterling (Chief Risk & Compliance Officer)  
- **Core Banking Ledger Tech Lead:** Sarah Chen  
- **Security Architect** (for PCI-DSS and encryption compliance)  
- **AML Officer** (for real-time AML risk scoring and policy enforcement)  
- **Fraud Detection Team** (Cortex Fraud Engine integration)  
- **Retail Customers** (end users of instant micro-withdrawals)  

---

## 5. Referenced Jira Tickets & Baseline Citations  
- **DW-1024:** Instant Micro-Disbursement Engine & Hold Management  
- **DW-1025:** Real-Time Risk Scoring Integration with Cortex Fraud Engine  
- **AES-256:** Encryption and Security Compliance Implementation  
- **KB-005:** Digital Withdrawal Architecture Contracts Alignment  

**Baseline Evidence:**  
- [DW-KB-001] Digital Withdrawal System Context and Business Capabilities  
- [DW-KB-002] Withdrawal Limits, Tiers, and Velocity Rules  
- [DW-KB-005] Digital Withdrawal Architecture Contracts  

---

## 6. Non-Functional Constraints & Assumptions  

### Constraints  
- **Latency:** P99 end-to-end response time must be under 850 milliseconds to meet user experience SLAs.  
- **Security & Compliance:**  
  - PCI-DSS Level 1 compliance mandatory.  
  - Zero-trust TLS 1.3 encryption in transit.  
  - AES-256 encryption for account numbers and Personally Identifiable Information (PII).  
- **Auditing:** Full double-entry ledger reconciliation with immutable transaction audit reference numbers.  
- **Real-Time AML Scoring:** Must be integrated and operational with sub-second latency.  

### Assumptions  
- The double-entry ledger system supports reservation holds in the `PENDING_DISBURSEMENT` state without impacting ledger integrity.  
- The upstream Cortex Fraud Engine maintains latency below 150 milliseconds to support real-time risk scoring.  
- Redis infrastructure is available and performant to support idempotency key caching for 24 hours.  

---

## 7. Key Action Items  
- Align this CRD with existing Digital Withdrawal architecture contracts as per [DW-KB-005].  
- Produce INVEST-compliant user stories with Given-When-Then BDD test specifications for development and QA teams.  
- Generate comprehensive solution architecture documentation including component and sequence diagrams using Mermaid syntax for stakeholder review.  

---
```