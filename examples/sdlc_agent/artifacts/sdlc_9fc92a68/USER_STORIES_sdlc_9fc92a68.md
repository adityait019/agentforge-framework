# Requirements Artifacts: User Stories & BDD Acceptance Criteria  
**Artifact ID:** REQ-DW-2026-001  
**Version:** 1.0  
**Traceability:** CRD-DW-2026-001, Jira Tickets DW-1024, DW-1025, KB-005  

---

## Epic 1: Instant Micro-Withdrawal Processing  

### User Story 1.1: Real-Time Balance Hold Reservation  
**As a** retail authenticated user  
**I want to** have my withdrawal amount instantly reserved on my ledger balance before disbursement  
**So that** I can avoid overdrafts and race conditions during instant micro-withdrawals  

#### Acceptance Criteria  
**Scenario: Successful balance hold reservation for micro-withdrawal**  
Given the user initiates a withdrawal less than $2,500  
And the user has sufficient available balance  
When the Withdrawal Service requests a balance hold in state `PENDING_DISBURSEMENT` from the Core Ledger  
Then the ledger reserves the requested amount instantly  
And the withdrawal proceeds to fraud evaluation  

**Scenario: Insufficient available balance for balance hold**  
Given the user initiates a withdrawal less than $2,500  
And the user does not have sufficient available balance  
When the Withdrawal Service requests a balance hold  
Then the ledger rejects the hold request  
And the withdrawal is declined with an insufficient funds error  

**Scenario: Ledger timeout or failure during balance hold request**  
Given the user initiates a withdrawal less than $2,500  
When the Withdrawal Service requests a balance hold  
And the ledger does not respond within 200ms or returns an error  
Then the withdrawal is declined with a system error message  
And no funds are reserved  

---

### User Story 1.2: Idempotency Enforcement for Withdrawal Requests  
**As a** Withdrawal Service client  
**I want to** submit withdrawal requests with a unique idempotency key  
**So that** duplicate withdrawal processing is prevented within 24 hours  

#### Acceptance Criteria  
**Scenario: Successful processing of a unique withdrawal request**  
Given a withdrawal request with a unique `X-Idempotency-Key` header  
When the request is received by the Withdrawal Service  
Then the request is processed normally  
And the idempotency key is cached for 24 hours  

**Scenario: Duplicate withdrawal request with same idempotency key**  
Given a withdrawal request with an `X-Idempotency-Key` that was used within the last 24 hours  
When the request is received by the Withdrawal Service  
Then the service returns the original response without re-processing the withdrawal  

**Scenario: Missing or invalid idempotency key header**  
Given a withdrawal request without an `X-Idempotency-Key` header or with an invalid UUIDv4 format  
When the request is received by the Withdrawal Service  
Then the service rejects the request with a validation error  

---

## Epic 2: Real-Time Fraud & AML Risk Scoring  

### User Story 2.1: Automated Fraud Risk Evaluation Integration  
**As a** retail authenticated user  
**I want to** have my withdrawal request evaluated by the Cortex Fraud Engine in real-time  
**So that** high-risk transactions are detected and handled appropriately  

#### Acceptance Criteria  
**Scenario: Fraud risk score below 25 - auto-approve**  
Given the withdrawal amount is less than $2,500  
When the Withdrawal Service calls Cortex Fraud Engine with the transaction details  
And the returned risk score is below 25  
Then the withdrawal is auto-approved without additional authentication  

**Scenario: Fraud risk score between 25 and 74 - step-up MFA required**  
Given the withdrawal amount is less than $2,500  
When the Withdrawal Service calls Cortex Fraud Engine  
And the returned risk score is between 25 and 74 inclusive  
Then the user is prompted for biometric step-up authentication  
And the withdrawal proceeds only upon successful authentication  

**Scenario: Fraud risk score 75 or above - automatic hold and AML alert**  
Given the withdrawal amount is less than $2,500  
When the Withdrawal Service calls Cortex Fraud Engine  
And the returned risk score is 75 or above  
Then the withdrawal is automatically cancelled  
And any ledger holds are released  
And an alert is sent to the AML officer for investigation  

**Scenario: Cortex Fraud Engine timeout or error**  
Given the withdrawal amount is less than $2,500  
When the Withdrawal Service calls Cortex Fraud Engine  
And the fraud engine does not respond within 150ms or returns an error  
Then the withdrawal is declined with a system error message  
And no funds are disbursed  

---

## Epic 3: Daily Velocity Policy Enforcement  

### User Story 3.1: Enforce Daily Withdrawal Limits Based on KYC Tier  
**As a** retail authenticated user with Tier 2 KYC status  
**I want to** have my daily cumulative withdrawals capped at $5,000  
**So that** anti-smurfing compliance policies are enforced  

#### Acceptance Criteria  
**Scenario: Withdrawal within daily limit**  
Given the user has withdrawn less than $5,000 in the last 24 hours  
When the user initiates a withdrawal request  
And the requested amount plus prior withdrawals do not exceed $5,000  
Then the withdrawal is allowed to proceed  

**Scenario: Withdrawal exceeding daily limit**  
Given the user has withdrawn $4,800 in the last 24 hours  
When the user initiates a withdrawal request for $300  
Then the withdrawal is declined with a daily limit exceeded error  

**Scenario: Withdrawal exactly at daily limit boundary**  
Given the user has withdrawn $4,000 in the last 24 hours  
When the user initiates a withdrawal request for $1,000  
Then the withdrawal is allowed and the daily limit is reached  

---

## Epic 4: Event Streaming and Audit Trail  

### User Story 4.1: Publish Immutable Withdrawal State Change Events  
**As a** system integrator  
**I want to** receive immutable CDC events for withdrawal state changes  
**So that** downstream systems can process and audit withdrawal lifecycle events  

#### Acceptance Criteria  
**Scenario: Withdrawal initiated event published**  
Given a withdrawal request is received and validated  
When the withdrawal is created in the system  
Then an immutable event is published to Kafka topic `withdrawal.initiated`  

**Scenario: Withdrawal reserved event published**  
Given the ledger balance hold is successfully placed  
When the withdrawal state changes to reserved  
Then an immutable event is published to Kafka topic `withdrawal.reserved`  

**Scenario: Withdrawal completed event published**  
Given the withdrawal funds are disbursed successfully  
When the withdrawal state changes to completed  
Then an immutable event is published to Kafka topic `withdrawal.completed`  

---

# End of Requirements Artifacts