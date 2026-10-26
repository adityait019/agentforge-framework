# System Design Document (SDD)  
**Artifact ID:** SDD-DW-2026-001  
**Version:** 1.0  
**Traceability:** REQ-DW-2026-001, CRD-DW-2026-001, Jira Tickets: DW-1024, DW-1025

---

## 1. Introduction  
This document specifies the solution architecture and system design for the Cortex Digital Withdrawal Service enhancement to support instant micro-withdrawals with real-time fraud screening, velocity enforcement, and ledger integration. It aligns with the approved user stories and architecture contracts.

---

## 2. System Component Architecture

```mermaid
flowchart TB
  subgraph External Systems
    MobileApp[Mobile iOS/Android Clients]
    WebPortal[Web Portal]
    OpenBankingAPI[Open Banking API Clients]
    CortexFraudEngine["Cortex Fraud Engine (POST /risk/evaluate)"]
    PaymentRail["External Payment Rail"]
    AMLDashboard["AML Officer Dashboard"]
  end

  subgraph Cortex Digital Withdrawal Platform
    API_Gateway["Kong API Gateway"]
    WithdrawalOrchestrator["Withdrawal Orchestrator Microservice"]
    LedgerService["Core Double-Entry Ledger Service"]
    KafkaCluster["Kafka Event Streaming"]
    PostgresDB["PostgreSQL Database with Read Replicas"]
    MFAService["Step-Up MFA Service"]
  end

  MobileApp -->|OAuth2 + X-Idempotency-Key| API_Gateway
  WebPortal -->|OAuth2 + X-Idempotency-Key| API_Gateway
  OpenBankingAPI -->|OAuth2 + X-Idempotency-Key| API_Gateway

  API_Gateway --> WithdrawalOrchestrator
  WithdrawalOrchestrator --> CortexFraudEngine
  WithdrawalOrchestrator --> MFAService
  WithdrawalOrchestrator --> LedgerService
  WithdrawalOrchestrator --> KafkaCluster
  WithdrawalOrchestrator --> PostgresDB
  LedgerService --> PostgresDB
  LedgerService --> PaymentRail
  PaymentRail --> LedgerService
  WithdrawalOrchestrator --> AMLDashboard

  KafkaCluster -->|withdrawal.initiated, withdrawal.reserved, withdrawal.completed| ExternalSystems

  style API_Gateway fill:#f9f,stroke:#333,stroke-width:2px
  style WithdrawalOrchestrator fill:#bbf,stroke:#333,stroke-width:2px
  style LedgerService fill:#bfb,stroke:#333,stroke-width:2px
  style KafkaCluster fill:#ffb,stroke:#333,stroke-width:2px
  style PostgresDB fill:#fbf,stroke:#333,stroke-width:2px
```

---

## 3. End-to-End Sequence Diagram

```mermaid
sequenceDiagram
  participant Client as Client (Mobile/Web/API)
  participant API as Kong API Gateway
  participant WO as Withdrawal Orchestrator
  participant Fraud as Cortex Fraud Engine
  participant MFA as Step-Up MFA Service
  participant Ledger as Ledger Service
  participant Kafka as Kafka Event Stream
  participant Payment as Payment Rail
  participant AML as AML Officer Dashboard

  Client->>API: POST /api/v1/withdrawals/instant (with OAuth2 + X-Idempotency-Key)
  API->>WO: Forward withdrawal request
  WO->>Kafka: Publish withdrawal.initiated event
  WO->>Fraud: POST /risk/evaluate (withdrawal details)
  Fraud-->>WO: Return risk score

  alt Risk < 25 (Auto-approve)
    WO->>Ledger: POST /ledger/holds/reserve (amount, account_id)
    alt Ledger reservation success < 200ms
      Ledger-->>WO: Hold reserved (hold_id)
      WO->>Kafka: Publish withdrawal.reserved event
      WO->>Payment: Dispatch withdrawal to Payment Rail
      Payment-->>WO: Confirm disbursement
      WO->>Ledger: POST /ledger/holds/commit (hold_id)
      WO->>Kafka: Publish withdrawal.completed event
      WO-->>API: HTTP 200 OK (withdrawal_id, hold_id, settled_at)
      API-->>Client: HTTP 200 OK response
    else Ledger reservation timeout or failure
      WO-->>API: HTTP 503 Service Unavailable (ledger timeout)
      API-->>Client: HTTP 503 response
    end
  else Risk 25-74 (Step-up MFA)
    WO->>MFA: Request step-up authentication
    MFA-->>WO: MFA success
    WO->>Ledger: POST /ledger/holds/reserve
    ... (same as auto-approve flow)
  else Risk >= 75 (High Risk)
    WO->>AML: Trigger AML alert
    WO-->>API: HTTP 403 Forbidden (withdrawal hold due to risk)
    API-->>Client: HTTP 403 response
  end
```

---

## 4. REST API Contract Specifications

### Endpoint: Instant Withdrawal Request

- **Method:** POST  
- **URL:** /api/v1/withdrawals/instant  
- **Headers:**  
  - Authorization: Bearer {OAuth2 Token}  
  - X-Idempotency-Key: string (required, unique per request)  
- **Request Body (JSON):**

```json
{
  "account_id": "string",
  "amount": 2000.00,
  "currency": "USD",
  "destination": {
    "type": "external_bank_account",
    "account_number": "string",
    "routing_number": "string",
    "bank_name": "string"
  }
}
```

- **Successful Response (HTTP 200):**

```json
{
  "withdrawal_id": "string",
  "hold_id": "string",
  "settled_at": "2026-01-01T12:00:00Z"
}
```

- **Error Responses:**

| HTTP Code | Condition                                  | Response Body Example                              |
|-----------|--------------------------------------------|---------------------------------------------------|
| 400       | Missing X-Idempotency-Key header           | `{ "error": "Missing X-Idempotency-Key header" }`|
| 422       | Withdrawal exceeds daily velocity limit    | `{ "error": "Daily withdrawal limit exceeded" }` |
| 403       | Withdrawal hold due to high fraud risk     | `{ "error": "Withdrawal on hold due to high risk" }` |
| 503       | Ledger reservation timeout or service down | `{ "error": "Ledger service unavailable" }`       |

---

## 5. Persistence, Hold Protocol, and Double-Entry Ledger State Model

- **Ledger Holds:**  
  - Created via `POST /ledger/holds/reserve` with state `PENDING_DISBURSEMENT`.  
  - No debit to liability account until commit.  
  - Hold expires or is committed based on payment rail confirmation.

- **Double-Entry Ledger Principles:**  
  - Every hold and commit operation follows double-entry bookkeeping.  
  - Holds lock funds without debiting until commit.  
  - Commit finalizes the debit and credit entries.

- **Database Persistence:**  
  - PostgreSQL stores withdrawal requests, hold states, user KYC tiers, and velocity tracking.  
  - Kafka CDC events provide immutable audit trail and event sourcing.

---

## 6. Security, Zero-Trust Tenancy, and Immutable Audit Trail Guardrails

- **Security:**  
  - All API calls require OAuth2 Bearer tokens.  
  - Mandatory `X-Idempotency-Key` header to prevent duplicate processing.  
  - Step-up MFA enforced for medium risk fraud scores (25-74).  
  - High risk (>=75) triggers AML alerts and withdrawal holds.

- **Zero-Trust Tenancy:**  
  - Microservices run in Kubernetes pods with strict network policies.  
  - Mutual TLS 1.3 enforced between internal services.  
  - Role-based access control (RBAC) for all components.

- **Immutable Audit Trail:**  
  - Kafka event streaming captures all withdrawal lifecycle events (`withdrawal.initiated`, `withdrawal.reserved`, `withdrawal.completed`).  
  - Kafka CDC streams from PostgreSQL ensure immutable ledger state changes are logged.  
  - Audit logs are tamper-evident and retained per compliance policies.

---

# Summary

This design document synthesizes the approved user stories and architecture contracts to deliver a secure, scalable, and compliant instant micro-withdrawal capability within the Cortex Digital Withdrawal platform. It ensures real-time fraud risk evaluation, velocity enforcement by KYC tier, ledger hold and commit protocols, idempotent API execution, and comprehensive event publication for downstream integration and auditability.

---

## 6. Financial Ledger, Tenancy & Security Compliance Guardrails (SDLC-04)

# Solution Architecture & System Design Document

## 1. Security Architecture & Threat Surface Matrix (STRIDE Analysis)

| Threat Category | Description | Mitigation Controls |
|-----------------|-------------|---------------------|
| **Spoofing** | Unauthorized actors attempting to impersonate users or services to initiate withdrawals. | OAuth 2.0 Bearer token authentication; mandatory X-Idempotency-Key header to prevent replay; JWT scoping for fine-grained access control. |
| **Tampering** | Modification of withdrawal requests or ledger holds in transit or at rest. | MTLS for service-to-service communication; HTTPS/TLS for API calls; Kafka event encryption and signing; ledger double-entry bookkeeping ensures transaction integrity. |
| **Repudiation** | Users or systems denying withdrawal requests or ledger transactions. | Immutable audit trail with CDC event logging; Kafka event publication with redacted PII; idempotency key validation to track request uniqueness. |
| **Information Disclosure** | Leakage of sensitive PII or financial data during processing or logging. | GDPR-compliant PII encryption at rest and in transit; Kafka event schemas with PII redaction; access controls on audit logs. |
| **Denial of Service** | Overloading the withdrawal API or ledger services causing service unavailability. | Kubernetes Horizontal Pod Autoscaling (HPA) for scaling; rate limiting at Kong API Gateway; velocity limits enforced per KYC tier. |
| **Elevation of Privilege** | Unauthorized escalation to higher KYC tiers or bypassing fraud/AML controls. | Step-up MFA for fraud risk scores between 25-74; AML officer alerts and manual holds for scores >= 75; strict role-based access control (RBAC) in orchestration services. |

---

## 2. Zero-Trust Access & Tenancy Isolation

- **Authentication & Authorization**:  
  - OAuth 2.0 Bearer tokens issued per user session with JWT claims scoped to user identity and KYC tier.  
  - API Gateway (Kong) enforces token validation and scopes.  
- **Mutual TLS (MTLS)**:  
  - Service-to-service communication secured with MTLS certificates to ensure trusted microservices interaction (e.g., Withdrawal Orchestrator to Ledger Service and Cortex Fraud Engine).  
- **Tenancy Isolation**:  
  - Logical tenancy enforced by account_id scoping in JWT tokens and ledger entries.  
  - Database row-level security policies restrict access to data by tenant/account.  
- **Idempotency Key Validation**:  
  - Mandatory X-Idempotency-Key header on withdrawal API requests to prevent duplicate processing.  
  - Idempotency keys stored and validated in the orchestrator to return consistent responses for retries.  

---

## 3. Financial Ledger Double-Entry Hold-and-Release Protocol & Idempotency Key Validation

- **Double-Entry Ledger Protocol**:  
  - All balance adjustments follow double-entry bookkeeping principles.  
  - Fund reservation via `POST /ledger/holds/reserve` places amount in `PENDING_DISBURSEMENT` state without debiting liability account.  
  - Upon payment rail confirmation, `POST /ledger/holds/commit` finalizes the transaction, debiting the liability account and crediting the destination.  
- **Hold Timeout & Latency**:  
  - Ledger hold reservation must complete within 200ms to meet latency SLAs.  
  - Failure or timeout results in withdrawal rejection with HTTP 503.  
- **Idempotency Key Handling**:  
  - Withdrawal API requires `X-Idempotency-Key` header.  
  - Duplicate requests with the same key return the original withdrawal response without re-processing.  
  - Missing idempotency key results in HTTP 400 Bad Request.  

---

## 4. Regulatory Compliance Checklist

| Regulation | Requirements | Compliance Status / Notes |
|------------|--------------|---------------------------|
| **PCI-DSS Level 1** | Secure handling of payment data, encryption in transit and at rest, access controls, audit logging. | Compliance assumed; API uses OAuth 2.0 and MTLS; ledger and Kafka events encrypted; audit logs immutable. |
| **SOX** | Financial transaction integrity, audit trails, segregation of duties. | Double-entry ledger protocol ensures transaction integrity; immutable audit trail with CDC events; RBAC enforced. |
| **AML Velocity Limits** | Daily withdrawal limits enforced per KYC tier; AML alerts on high-risk transactions. | Velocity limits strictly enforced ($1,000/day Tier 1, $5,000/day Tier 2, $50,000/day Tier 3); Cortex Fraud Engine integration triggers AML alerts for risk >= 75. |
| **GDPR PII Encryption** | Encryption of personally identifiable information at rest and in transit; data minimization and redaction. | Kafka event schemas redact PII; data encrypted in PostgreSQL; access controls restrict PII exposure. |

---

## 5. Immutable Audit Trail & CDC Event Specification

- **Audit Trail**:  
  - All withdrawal lifecycle events are logged immutably using Change Data Capture (CDC) from PostgreSQL.  
  - Audit logs include withdrawal initiation, reservation, completion, and rejection events.  
- **Kafka Event Schema**:  
  - Events published on Kafka topics:  
    - `withdrawal.initiated` — when withdrawal request is received.  
    - `withdrawal.reserved` — when ledger hold is successfully placed.  
    - `withdrawal.completed` — when withdrawal is finalized after payment rail confirmation.  
  - Events exclude or redact PII fields such as user name, account number, and destination details.  
  - Event schema includes:  
    ```json
    {
      "withdrawal_id": "string",
      "hold_id": "string",
      "account_id": "string",
      "amount": "decimal",
      "currency": "string",
      "status": "enum (initiated, reserved, completed, rejected)",
      "timestamp": "ISO8601",
      "fraud_risk_score": "integer",
      "aml_alert": "boolean"
    }
    ```  
- **Access Controls**:  
  - Audit logs and Kafka topics access restricted to authorized compliance and security teams.  

---

## 6. System Architecture Diagrams

### 6.1 Context Diagram

```mermaid
graph LR
  User[Retail Mobile Banking User]
  API[API Gateway (Kong)]
  Orchestrator[Withdrawal Orchestrator Microservices]
  Ledger[Core Double-Entry Ledger Service]
  FraudEngine[Cortex Fraud Engine]
  AML[AML Officer Dashboard]
  PaymentRail[External Payment Rail]
  Kafka[Kafka Event Stream]
  DB[PostgreSQL Database with CDC]

  User -->|OAuth2 Bearer Token + X-Idempotency-Key| API
  API --> Orchestrator
  Orchestrator --> Ledger
  Orchestrator --> FraudEngine
  Orchestrator --> Kafka
  Orchestrator --> DB
  Ledger --> Kafka
  Ledger --> PaymentRail
  FraudEngine --> AML
  PaymentRail --> Orchestrator
```

### 6.2 Sequence Diagram for Instant Micro-Withdrawal

```mermaid
sequenceDiagram
  participant User
  participant API
  participant Orchestrator
  participant FraudEngine
  participant Ledger
  participant Kafka
  participant PaymentRail
  participant AML

  User->>API: POST /api/v1/withdrawals/instant (with X-Idempotency-Key)
  API->>Orchestrator: Validate request, idempotency key
  Orchestrator->>FraudEngine: POST /risk/evaluate
  FraudEngine-->>Orchestrator: Risk score
  alt Risk score < 25
    Orchestrator->>Ledger: POST /ledger/holds/reserve
    Ledger-->>Orchestrator: Hold reserved (within 200ms)
    Orchestrator->>Kafka: Publish withdrawal.initiated
    Orchestrator->>Kafka: Publish withdrawal.reserved
    Orchestrator->>PaymentRail: Initiate disbursement
    PaymentRail-->>Orchestrator: Confirmation
    Orchestrator->>Ledger: POST /ledger/holds/commit
    Ledger-->>Orchestrator: Commit confirmed
    Orchestrator->>Kafka: Publish withdrawal.completed
    Orchestrator-->>API: HTTP 200 OK with withdrawal_id, hold_id, settled_at
  else Risk score 25-74
    Orchestrator-->>API: Require step-up MFA (withdrawal paused)
  else Risk score >= 75
    Orchestrator->>AML: Trigger AML alert
    Orchestrator-->>API: HTTP 403 Forbidden (withdrawal hold)
  end
```

### 6.3 Component Diagram

```mermaid
graph TD
  subgraph Client Layer
    MobileApp[Mobile iOS/Android]
    WebPortal[Web Portal]
    OpenBankingAPI[Open Banking APIs]
  end

  subgraph API Layer
    KongGateway[Kong API Gateway]
  end

  subgraph Service Layer
    WithdrawalOrchestrator[Withdrawal Orchestrator Microservices]
    CortexFraudEngine[Cortex Fraud Engine]
    AMLDashboard[AML Officer Dashboard]
  end

  subgraph Data Layer
    LedgerService[Core Double-Entry Ledger Service]
    PostgresDB[PostgreSQL with CDC]
    KafkaStream[Kafka Event Stream]
  end

  MobileApp -->|OAuth2 + Idempotency| KongGateway
  WebPortal -->|OAuth2 + Idempotency| KongGateway
  OpenBankingAPI -->|OAuth2 + Idempotency| KongGateway
  KongGateway --> WithdrawalOrchestrator
  WithdrawalOrchestrator --> CortexFraudEngine
  WithdrawalOrchestrator --> LedgerService
  WithdrawalOrchestrator --> KafkaStream
  WithdrawalOrchestrator --> PostgresDB
  LedgerService --> KafkaStream
  CortexFraudEngine --> AMLDashboard
  KafkaStream --> AMLDashboard
```

---

# Summary

This solution architecture ensures secure, compliant, and performant instant micro-withdrawals with real-time fraud and AML screening, strict ledger double-entry hold protocols, zero-trust access controls, and immutable audit trails. The system meets PCI-DSS Level 1, SOX, AML velocity limits, and GDPR PII encryption requirements with robust security guardrails and event-driven transparency.