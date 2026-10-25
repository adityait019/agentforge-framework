```markdown
# Change Request Document (CRD)

## Document Title
Design and Implementation of Multi-Currency Instant Micro-Withdrawals

## CRD ID
CRD-DW-2026-001

## Version
1.0

## Target Application
Cortex Digital Withdrawal Service

---

## 1. Executive Summary & Business Problem Statement
The Cortex Digital Withdrawal Service currently supports instant micro-withdrawals limited to single-currency transactions under strict velocity and fraud screening rules [DW-KB-002]. To enhance customer experience and expand service capabilities, this change request proposes the design and implementation of multi-currency instant micro-withdrawals. This enhancement aims to enable retail and corporate customers to perform instant fund disbursements across multiple currencies while maintaining real-time fraud screening, ledger reservation, and compliance with existing operational constraints.

---

## 2. In-Scope Functional Capabilities & Explicit Out-of-Scope Demarcations

### In-Scope Functional Capabilities
- Support for instant micro-withdrawals in multiple currencies.
- Real-time fraud screening integration with latency under 150ms.
- Ledger reservation (balance hold) for multi-currency transactions with P99 latency under 850ms.
- Compliance with withdrawal velocity limits per KYC tier as defined in [DW-KB-002].
- Extension of existing orchestration workflows to handle multi-currency disbursements.
- Integration with supported payment rails (RTP, ACH, FedNow) for multi-currency settlement.

### Out-of-Scope
- Changes to core KYC tier definitions or withdrawal limit thresholds.
- Modifications to non-instant batch withdrawal processing.
- Expansion of supported payment rails beyond current scope.
- Changes to AML risk scoring algorithms beyond latency and integration requirements.

---

## 3. Impacted Stakeholders & Actors
- Retail Banking Customer: End users initiating multi-currency instant micro-withdrawals.
- AML Risk Officer: Responsible for real-time fraud and AML velocity screening oversight.
- Core Banking Architect: Ensures ledger reservation and double-entry settlement integrity.
- Fraud Risk Engine Team: Provides real-time fraud scoring with required latency.
- Payment Rails Integration Team: Supports multi-currency disbursement dispatch.

---

## 4. Referenced Jira Tickets & Work Items
- DW-1024: Multi-Currency Instant Micro-Withdrawal Functional Design
- DW-1025: Fraud Screening and Ledger Reservation Enhancements for Multi-Currency

Baseline citations:
- System overview and capabilities [DW-KB-001]
- Withdrawal limits and velocity rules [DW-KB-002]

---

## 5. Non-Functional Constraints & Explicit Assumptions

### Non-Functional Constraints
- P99 end-to-end latency for instant micro-withdrawal processing must be less than 850 milliseconds.
- Fraud engine latency must remain below 150 milliseconds to support real-time decisioning.
- Compliance with PCI-DSS Level 1 security standards for all transaction processing.
- System must maintain ledger hold reservation capabilities for multi-currency transactions without degradation.

### Explicit Assumptions
- The underlying ledger system supports multi-currency hold reservations.
- Fraud risk engine can be extended or configured to handle multi-currency transaction scoring within latency constraints.
- Existing payment rails can process multi-currency disbursements or appropriate FX conversion mechanisms are in place.

---
```