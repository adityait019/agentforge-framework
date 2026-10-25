```markdown
# System Design Document (SDD)  
**Artifact ID:** SDD-DW-2026-001  
**Version:** 1.0  
**Traceability:** REQ-DW-2026-001 v1.0, CRD-DW-2026-001 v1.0, DW-KB-004, DW-KB-005, DW-SDD-001  

---

## 1. System Component Architecture

```mermaid
flowchart TB
  subgraph API Layer
    KG[Kong API Gateway]
  end

  subgraph Services
    WO[Withdrawal Orchestrator]
    FE[Cortex Fraud Engine]
    AML[AML Alert Service]
    Redis[Redis Cache (Idempotency Keys)]
    LedgerAPI[/Ledger Integration API/]
  end

  subgraph Persistence
    PG[(PostgreSQL Primary DB)]
    PGReplica[(PostgreSQL Read Replica)]
    Kafka[(Kafka Event Streaming)]
  end

  subgraph External
    PaymentRail[Payment Rail]
    KYCService[KYC Verification Service]
  end

  KG -->|OAuth2 + X-Idempotency-Key| WO
  WO --> FE
  WO --> Redis
  WO --> LedgerAPI
  WO --> PG
  WO --> Kafka
  WO --> AML
  WO --> KYCService
  LedgerAPI --> PG
  LedgerAPI --> Kafka
  LedgerAPI --> PaymentRail
  PG --> PGReplica
```

---

## 2. End-to-End Sequence Diagram

```mermaid
sequenceDiagram
  participant Client
  participant Kong as Kong API Gateway
  participant WO as Withdrawal Orchestrator
  participant Redis as Redis Cache
  participant KYC as KYC Service
  participant FE as Cortex Fraud Engine
  participant Ledger as Ledger Integration API
  participant Payment as Payment Rail
  participant Kafka as Kafka Event Stream
  participant AML as AML Alert Service

  Client->>Kong: POST /api/v1/withdrawals/instant\nHeaders: Authorization Bearer, X-Idempotency-Key
  Kong->>WO: Forward request with headers and body

  alt Validate Idempotency Key
    WO->>Redis: Check X-Idempotency-Key
    alt Key exists
      Redis-->>WO: Cached response
      WO-->>Kong: Return cached response (200 or error)
      Kong-->>Client: Return cached response
      return
    else Key missing or invalid
      WO-->>Kong: 400 "Missing or invalid idempotency key"
      Kong-->>Client: 400 Error
      return
    else Key not found
      Redis-->>WO: Key not found
  end

  WO->>KYC: Verify KYC Tier
  KYC-->>WO: Tier info or error
  alt KYC Tier invalid
    WO-->>Kong: 422 "KYC tier validation failed"
    Kong-->>Client: 422 Error
    return
  end

  WO->>WO: Check daily withdrawal velocity limit
  alt Exceeds daily limit
    WO-->>Kong: 422 "Daily withdrawal limit exceeded"
    Kong-->>Client: 422 Error
    return
  end

  WO->>FE: Request fraud risk score
  FE-->>WO: Risk score or timeout/error
  alt FE timeout or error
    WO-->>Kong: 503 "Risk evaluation unavailable, please retry later"
    Kong-->>Client: 503 Error
    return
  end

  alt Risk score >= 75
    WO-->>Kong: 403 "High risk - withdrawal cancelled"
    WO->>Ledger: Release any holds if placed
    WO->>AML: Trigger AML alert
    Kong-->>Client: 403 Error
    return
  else Risk score 25-74
    WO-->>Kong: 202 "Step-up MFA required"
    Kong-->>Client: 202 Response
    return
  else Risk score < 25
    WO->>WO: Check withdrawal amount <= 2499.99 USD equiv
    alt Amount > 2499.99
      WO-->>Kong: 422 "Amount exceeds instant withdrawal limit, routed to batch"
      Kong-->>Client: 422 Error
      return
    end

    WO->>Ledger: POST /ledger/holds/reserve (PENDING_DISBURSEMENT)
    alt Hold placement > 200ms timeout
      WO-->>Kong: 503 "System timeout, please retry"
      Kong-->>Client: 503 Error
      return
    else Hold success
      WO->>Kafka: Publish "withdrawal.initiated" event
      WO->>Kafka: Publish "withdrawal.reserved" event
      WO->>Payment: Disburse funds
      alt Disbursement success
        WO->>Ledger: POST /ledger/holds/commit
        WO->>Kafka: Publish "withdrawal.completed" event
        WO->>Redis: Cache X-Idempotency-Key with response (24h)
        WO-->>Kong: 200 OK with withdrawal_id, settled_at, hold_id
        Kong-->>Client: 200 Success
      else Disbursement failure
        WO->>Ledger: POST /ledger/holds/release
        WO-->>Kong: 500 "Disbursement failed"
        Kong-->>Client: 500 Error
      end
    end
  end
```

---

## 3. REST API Contract Specifications

### POST /api/v1/withdrawals/instant

- **Headers:**
  - `Authorization: Bearer <OAuth2 Token>` (required)
  - `X-Idempotency-Key: <UUIDv4>` (required)

- **Request JSON Schema:**

```json
{
  "type": "object",
  "required": ["account_id", "amount", "currency", "destination"],
  "properties": {
    "account_id": { "type": "string", "format": "uuid" },
    "amount": { "type": "number", "minimum": 0.01 },
    "currency": { "type": "string", "pattern": "^[A-Z]{3}$" },
    "destination": { "type": "string" }
  },
  "additionalProperties": false
}
```

- **Success Response (HTTP 200):**

```json
{
  "type": "object",
  "required": ["withdrawal_id", "settled_at", "hold_id"],
  "properties": {
    "withdrawal_id": { "type": "string", "format": "uuid" },
    "settled_at": { "type": "string", "format": "date-time" },
    "hold_id": { "type": "string", "format": "uuid" }
  }
}
```

- **Error Responses:**

| HTTP Code | Condition                                      | Response Body                                      |
|-----------|------------------------------------------------|---------------------------------------------------|
| 400       | Missing or invalid `X-Idempotency-Key` header | `{ "error": "Missing or invalid idempotency key" }` |
| 422       | Validation errors (limit exceeded, KYC fail)  | `{ "error": "<descriptive message>" }`            |
| 403       | High fraud risk detected                        | `{ "error": "High risk - withdrawal cancelled" }` |
| 503       | System timeout or external service unavailable | `{ "error": "System timeout, please retry" }` or `{ "error": "Risk evaluation unavailable, please retry later" }` |
| 500       | Internal errors (disbursement failure)         | `{ "error": "Disbursement failed" }`              |

---

### Ledger Integration API

- **POST /ledger/holds/reserve**

  - Request:

```json
{
  "account_id": "string (uuid)",
  "amount": "number",
  "currency": "string (3-letter ISO)",
  "state": "PENDING_DISBURSEMENT",
  "metadata": {
    "withdrawal_id": "string (uuid)"
  }
}
```

- Response:

```json
{
  "hold_id": "string (uuid)",
  "state": "PENDING_DISBURSEMENT",
  "reserved_at": "string (date-time)"
}
```

- **POST /ledger/holds/commit**

  - Request:

```json
{
  "hold_id": "string (uuid)"
}
```

- Response:

```json
{
  "hold_id": "string (uuid)",
  "state": "COMMITTED",
  "committed_at": "string (date-time)"
}
```

- **POST /ledger/holds/release**

  - Request:

```json
{
  "hold_id": "string (uuid)"
}
```

- Response:

```json
{
  "hold_id": "string (uuid)",
  "state": "RELEASED",
  "released_at": "string (date-time)"
}
```

---

## 4. Persistence, Hold Protocol, and Double-Entry Ledger State Model

### Database Tables (PostgreSQL)

- **withdrawals**

| Column           | Type          | Description                          |
|------------------|---------------|----------------------------------|
| withdrawal_id    | UUID (PK)     | Unique withdrawal transaction ID  |
| account_id       | UUID          | Customer account identifier        |
| amount          | NUMERIC(18,2) | Withdrawal amount                  |
| currency        | CHAR(3)       | ISO currency code                 |
| destination     | TEXT          | Withdrawal destination details     |
| status          | VARCHAR(32)   | Enum: INITIATED, RESERVED, COMMITTED, CANCELLED |
| hold_id         | UUID          | Ledger hold identifier             |
| risk_score      | INT           | Fraud risk score                   |
| kyc_tier        | VARCHAR(16)   | Customer KYC tier                  |
| created_at      | TIMESTAMP     | Request creation timestamp         |
| settled_at      | TIMESTAMP     | Final settlement timestamp         |
| idempotency_key | UUID          | Idempotency key for request        |

- **ledger_entries**

| Column           | Type          | Description                          |
|------------------|---------------|----------------------------------|
| entry_id         | UUID (PK)     | Ledger entry unique ID             |
| hold_id          | UUID          | Associated hold ID                 |
| account_id       | UUID          | Account affected                  |
| debit_account    | VARCHAR(64)   | Debit ledger account code          |
| credit_account   | VARCHAR(64)   | Credit ledger account code         |
| amount           | NUMERIC(18,2) | Amount debited/credited            |
| currency         | CHAR(3)       | Currency code                     |
| state            | VARCHAR(32)   | HOLD states: PENDING_DISBURSEMENT, COMMITTED, RELEASED |
| created_at       | TIMESTAMP     | Entry creation timestamp           |

### Hold Protocol

- **Reserve Hold:**  
  - Place a hold in `PENDING_DISBURSEMENT` state via `/ledger/holds/reserve`  
  - No debit to liability account yet; funds are locked.

- **Commit Hold:**  
  - Upon payment rail confirmation, commit hold via `/ledger/holds/commit`  
  - Debit liability account and credit payout account.

- **Release Hold:**  
  - On cancellation or failure, release hold via `/ledger/holds/release`  
  - Unlock funds without ledger debit.

---

## 5. Security, Zero-Trust Tenancy, and Immutable Audit Trail Guardrails

- **Transport Security:**  
  - All external and internal communications enforce TLS 1.3 with mutual TLS where applicable.

- **Authentication & Authorization:**  
  - OAuth2 Bearer tokens for API access.  
  - Strict validation of `X-Idempotency-Key` as UUIDv4 to prevent replay attacks.

- **Zero-Trust Principles:**  
  - Microservices authenticate mutually via mTLS.  
  - Least privilege access enforced on PostgreSQL and Kafka topics.

- **Immutable Audit Trail:**  
  - All withdrawal state changes produce Kafka CDC events:  
    - `withdrawal.initiated`  
    - `withdrawal.reserved`  
    - `withdrawal.completed`  
  - Kafka topics configured with retention and immutability policies.  
  - Event publishing retries up to 3 times; failures logged and alerted.

- **Data Encryption:**  
  - Sensitive data at rest encrypted using AES-256.  
  - Redis cache secured with ACLs and encrypted connections.

- **Monitoring & Alerting:**  
  - Event publishing failures and AML alerts trigger PagerDuty notifications.  
  - Latency and error rate SLIs monitored with Kubernetes HPA scaling.

---

# End of Document
```