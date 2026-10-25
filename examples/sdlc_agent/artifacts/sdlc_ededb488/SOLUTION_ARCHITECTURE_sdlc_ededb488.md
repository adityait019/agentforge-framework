```markdown
# System Design Document (SDD) for Multi-Currency Instant Micro-Withdrawals  
**Artifact ID:** SDD-DW-2026-001  
**Version:** 1.0  
**Traceability:**  
- User Stories: REQ-DW-2026-001 (Epic 1, 2, 3)  
- Change Request Document: CRD-DW-2026-001  
- Knowledge Bases: DW-KB-004 (Ledger & Hold Protocol), DW-KB-005 (API Contracts), DW-SDD-001 (Architecture Contracts)  

---

## 1. System Component Architecture

```mermaid
flowchart TB
    subgraph API Layer
        KG[Kong API Gateway]
    end

    subgraph Orchestrator Layer
        WO[Withdrawal Orchestrator Microservices]
        FE[Cortex Fraud Engine]
        VC[Velocity Check Service]
        FX[FX Rate Service]
        AML[AML Alert Service]
    end

    subgraph Ledger Layer
        LEDGER[Core Double-Entry Ledger System]
    end

    subgraph Persistence Layer
        PG[PostgreSQL Primary DB]
        PG_R[PostgreSQL Read Replicas]
        KAFKA[Kafka Event Streaming]
    end

    KG -->|OAuth2 Bearer + X-Idempotency-Key| WO
    WO -->|POST /risk/evaluate| FE
    WO -->|Velocity Check Requests| VC
    WO -->|FX Rate Queries| FX
    WO -->|Ledger Holds & Commits| LEDGER
    WO -->|AML Alerts| AML
    LEDGER --> PG
    PG --> PG_R
    LEDGER -->|Change Data Capture Events| KAFKA
    KAFKA --> WO
    KAFKA --> AML

    style KG fill:#f9f,stroke:#333,stroke-width:2px
    style WO fill:#bbf,stroke:#333,stroke-width:2px
    style FE fill:#afa,stroke:#333,stroke-width:2px
    style VC fill:#ffa,stroke:#333,stroke-width:2px
    style FX fill:#ffa,stroke:#333,stroke-width:2px
    style AML fill:#faa,stroke:#333,stroke-width:2px
    style LEDGER fill:#aff,stroke:#333,stroke-width:2px
    style PG fill:#ddd,stroke:#333,stroke-width:2px
    style PG_R fill:#eee,stroke:#333,stroke-width:1px
    style KAFKA fill:#fcc,stroke:#333,stroke-width:2px
```

---

## 2. End-to-End Sequence Diagram for Instant Multi-Currency Micro-Withdrawal

```mermaid
sequenceDiagram
    participant Customer
    participant API as Kong API Gateway
    participant WO as Withdrawal Orchestrator
    participant FE as Cortex Fraud Engine
    participant VC as Velocity Check Service
    participant FX as FX Rate Service
    participant LEDGER as Double-Entry Ledger
    participant AML as AML Alert Service
    participant PaymentRail as Payment Rail

    Customer->>API: POST /api/v1/withdrawals/instant\n{account_id, amount, currency, destination}\nHeaders: Authorization Bearer, X-Idempotency-Key
    API->>WO: Forward withdrawal request
    WO->>FE: POST /risk/evaluate {transaction details}
    FE-->>WO: Risk score (within 150ms)

    alt Risk score < 25 (Happy Path)
        WO->>VC: Check daily velocity limits {account_id, amount, currency}
        VC->>FX: Get FX rate for currency to base
        FX-->>VC: FX rate
        VC-->>WO: Velocity check result (within latency)
        alt Velocity within limit
            WO->>LEDGER: POST /ledger/holds/reserve {account_id, amount, currency, hold_type: PENDING_DISBURSEMENT}
            LEDGER-->>WO: hold_id (within 200ms)
            alt Hold success within latency
                WO->>PaymentRail: Dispatch funds {amount, currency, destination}
                PaymentRail-->>WO: Confirmation
                WO->>LEDGER: POST /ledger/holds/commit {hold_id}
                LEDGER-->>WO: Commit confirmation
                WO-->>API: HTTP 200 OK {withdrawal_id, settled_at, hold_id}
                API-->>Customer: Success response
            else Hold reservation latency > 200ms or failure
                WO-->>API: Reject instant withdrawal\nRoute to batch processing
                API-->>Customer: Inform processing delay
            end
        else Velocity limit exceeded
            WO-->>API: Reject withdrawal\nExceeded daily limit
            API-->>Customer: Inform limit exceeded
        end
    else Risk score 25-74 (Step-up MFA)
        WO-->>API: Request MFA from customer
        Customer->>API: Complete MFA
        API->>WO: MFA success
        WO->>...: Proceed as Happy Path
    else Risk score >= 75 (AML Hold)
        WO->>LEDGER: POST /ledger/holds/reserve {hold_type: AML_HOLD}
        LEDGER-->>WO: hold_id
        WO->>AML: Send AML alert {transaction details, risk score}
        AML-->>WO: Ack
        WO-->>API: Inform customer withdrawal under review
        API-->>Customer: Notification
    end
```

---

## 3. REST API Contract Specifications

### 3.1 POST /api/v1/withdrawals/instant

- **Headers:**  
  - Authorization: Bearer \<OAuth2 Token\>  
  - X-Idempotency-Key: \<UUID\> (mandatory for idempotency)  
  - Content-Type: application/json  

- **Request Body:**

```json
{
  "account_id": "string",
  "amount": "number",
  "currency": "string", 
  "destination": "string"
}
```

- **Response (HTTP 200 OK):**

```json
{
  "withdrawal_id": "string",
  "settled_at": "string (ISO8601 timestamp)",
  "hold_id": "string"
}
```

- **Error Responses:**

| HTTP Code | Condition                              | Response Body                                      |
|-----------|-------------------------------------|---------------------------------------------------|
| 422       | Limit violation or unsupported currency | `{ "error": "LimitExceeded" \| "UnsupportedCurrency", "message": "string" }` |
| 503       | Velocity check or FX rate service unavailable | `{ "error": "ServiceUnavailable", "message": "string" }` |
| 409       | Duplicate request (idempotency key conflict) | `{ "error": "DuplicateRequest", "message": "string" }` |

---

### 3.2 POST /ledger/holds/reserve

- **Headers:**  
  - Authorization: Bearer \<OAuth2 Token\>  
  - Content-Type: application/json  

- **Request Body:**

```json
{
  "account_id": "string",
  "amount": "number",
  "currency": "string",
  "hold_type": "PENDING_DISBURSEMENT" | "AML_HOLD"
}
```

- **Response (HTTP 200 OK):**

```json
{
  "hold_id": "string",
  "status": "PENDING_DISBURSEMENT" | "AML_HOLD"
}
```

- **Error Responses:**

| HTTP Code | Condition                  | Response Body                                  |
|-----------|----------------------------|-----------------------------------------------|
| 400       | Unsupported currency       | `{ "error": "UnsupportedCurrency", "message": "string" }` |
| 408       | Timeout                   | `{ "error": "Timeout", "message": "Hold reservation timed out" }` |

---

### 3.3 POST /ledger/holds/commit

- **Headers:**  
  - Authorization: Bearer \<OAuth2 Token\>  
  - Content-Type: application/json  

- **Request Body:**

```json
{
  "hold_id": "string"
}
```

- **Response (HTTP 200 OK):**

```json
{
  "hold_id": "string",
  "status": "COMMITTED"
}
```

---

### 3.4 POST /risk/evaluate (Cortex Fraud Engine)

- **Headers:**  
  - Authorization: Bearer \<OAuth2 Token\>  
  - Content-Type: application/json  

- **Request Body:**

```json
{
  "account_id": "string",
  "amount": "number",
  "currency": "string",
  "transaction_type": "withdrawal",
  "destination": "string"
}
```

- **Response (HTTP 200 OK):**

```json
{
  "risk_score": "number (0-100)",
  "evaluation_time_ms": "number"
}
```

---

### 3.5 POST /alerts/aml

- **Headers:**  
  - Authorization: Bearer \<OAuth2 Token\>  
  - Content-Type: application/json  

- **Request Body:**

```json
{
  "withdrawal_id": "string",
  "account_id": "string",
  "amount": "number",
  "currency": "string",
  "risk_score": "number",
  "timestamp": "string (ISO8601)"
}
```

- **Response (HTTP 200 OK):**

```json
{
  "alert_id": "string",
  "status": "SENT"
}
```

---

## 4. Persistence, Hold Protocol, and Double-Entry Ledger State Model

### 4.1 Ledger State Model

| Field            | Type       | Description                                  |
|------------------|------------|----------------------------------------------|
| hold_id          | UUID       | Unique hold identifier                        |
| account_id       | UUID       | Customer account identifier                   |
| amount           | Decimal    | Amount held                                  |
| currency         | String     | ISO 4217 currency code                        |
| hold_type        | Enum       | PENDING_DISBURSEMENT, AML_HOLD                |
| status           | Enum       | PENDING, COMMITTED, CANCELLED                 |
| created_at       | Timestamp  | Hold creation timestamp                        |
| committed_at     | Timestamp  | Hold commit timestamp (nullable)              |

### 4.2 Double-Entry Ledger Principles

- **Hold Reservation:**  
  - Debit: No immediate debit to liability account  
  - Credit: Lock amount in 'PENDING_DISBURSEMENT' hold account (off-ledger or ledger sub-account)  
- **Commit:**  
  - Debit: Liability account debited for amount  
  - Credit: Customer account balance debited  
  - Hold status updated to COMMITTED  
- **AML Hold:**  
  - Similar hold reservation with hold_type AML_HOLD, blocking disbursement until release  

### 4.3 Persistence

- PostgreSQL stores ledger entries, holds, withdrawal transactions, and audit logs.  
- Kafka streams ledger CDC events for asynchronous processing and audit.  
- Read replicas serve query loads for velocity checks and reporting.

---

## 5. Security, Zero-Trust Tenancy, and Immutable Audit Trail Guardrails

- **Transport Security:**  
  - All communication secured with TLS 1.3  
  - Mutual TLS enforced between microservices where applicable  

- **Authentication & Authorization:**  
  - OAuth2 Bearer tokens for API access  
  - Idempotency enforced via X-Idempotency-Key header to prevent duplicate processing  

- **Zero-Trust Tenancy:**  
  - Microservices run in isolated Kubernetes namespaces with strict network policies  
  - Role-based access control (RBAC) for service accounts and users  
  - Secrets managed via Vault or Kubernetes Secrets with encryption at rest  

- **Immutable Audit Trail:**  
  - Kafka CDC events capture all ledger state changes immutably  
  - Ledger entries are append-only with cryptographic hashes linking entries  
  - Audit logs stored in write-once-read-many (WORM) storage for compliance  

- **Fraud & AML Alerting:**  
  - Alerts sent asynchronously with retry logic (up to 3 retries in 5 minutes)  
  - Failure escalations to system administrators logged and monitored  

---

# End of Document
```