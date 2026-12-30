@PLT-772 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking capability to service catalog traceability: audit trail (follow-up 4)
  As the owner operating the BDAT-BA delivery stream
  I want an immutable, hash-chained audit trail with idempotent request handling for banking capability to service catalog traceability
  So that Business, Data, Application and Technology architecture alignment across banking capabilities is verifiable and tamper-evident

  @p0 @happy @audit
  Scenario: Recording an initial capability mapping appends a genesis hash-chained audit entry
    Given the BDAT-BA traceability registry follows choreography reference "docs/README.md" with an empty audit trail
    When "Architecture Enablement Squad" records request "REQ-PLT-772-001" for card "PLT-772" mapping capability "CAP-PAYMENTS-01" to service "svc-payment-initiation"
    Then the audit trail contains 1 verified entry with transition type "CREATED" linked from the genesis hash
    And the audit entry records capability "CAP-PAYMENTS-01", service "svc-payment-initiation", and actor role "Architecture Enablement Squad"

  @p0 @happy @audit
  Scenario: Updating a capability mapping chains a new audit entry to the prior entry hash
    Given "Architecture Enablement Squad" has recorded request "REQ-PLT-772-001" for card "PLT-772" mapping capability "CAP-PAYMENTS-01" to service "svc-payment-initiation"
    When "Architecture Enablement Squad" records request "REQ-PLT-772-002" for card "PLT-772" mapping capability "CAP-PAYMENTS-01" to services "svc-payment-initiation" and "svc-payment-ledger"
    Then the audit trail contains 2 verified entries with transition types "CREATED" and "UPDATED"
    And audit entry 2 links its previous hash to audit entry 1 entry hash and records changed capability "CAP-PAYMENTS-01"

  @p0 @happy @idempotency
  Scenario: Replaying an identical capability traceability request returns the original audit outcome idempotently
    Given "Architecture Enablement Squad" has recorded idempotent request "REQ-PLT-772-IDEM-001" for card "PLT-772" mapping capability "CAP-OPENFINANCE-01" to service "svc-consent-authorization"
    When "Architecture Enablement Squad" replays the identical idempotent request "REQ-PLT-772-IDEM-001"
    Then the replay succeeds with status "IDEMPOTENT_REPLAY" and returns the original audit ID and evidence digest
    And the audit trail still contains 1 verified entry and the catalog state is unchanged

  @p0 @negative @idempotency
  Scenario: Replaying a request ID with a conflicting capability mapping fails closed without mutating the audit trail
    Given "Architecture Enablement Squad" has recorded idempotent request "REQ-PLT-772-IDEM-002" for card "PLT-772" mapping capability "CAP-OPENFINANCE-01" to service "svc-consent-authorization"
    When "Architecture Enablement Squad" replays request "REQ-PLT-772-IDEM-002" with a different supporting service "svc-payment-initiation"
    Then the domain rejects the request with violation code "IDEMPOTENCY_CONFLICT" and zero state corruption
    And the audit trail still contains 1 verified entry and passes chain verification

  @p0 @negative @audit
  Scenario: A banking capability without a supporting service or owner is rejected as a traceability gap without corrupting the audit trail
    Given "Architecture Enablement Squad" has recorded request "REQ-PLT-772-BASE-001" for card "PLT-772" mapping capability "CAP-PAYMENTS-01" to service "svc-payment-initiation"
    When "Architecture Enablement Squad" submits request "REQ-PLT-772-GAP-001" for card "PLT-772" where capability "CAP-LENDING-01" has no supporting service and no owner
    Then the domain rejects the request with traceability gaps "MISSING_SUPPORTING_SERVICE" and "MISSING_OWNER" and zero state corruption
    And the audit trail still contains 1 verified entry and passes chain verification

  @p1 @happy @audit
  Scenario: Querying the audit trail by capability ID returns ordered transition history
    Given "Architecture Enablement Squad" has recorded request "REQ-PLT-772-QRY-001" for card "PLT-772" mapping capability "CAP-PAYMENTS-01" to service "svc-payment-initiation"
    And "Governance Guild" has recorded request "REQ-PLT-772-QRY-002" for card "PLT-772" mapping capability "CAP-RISK-01" to service "svc-fraud-scoring"
    When the audit trail is queried for capability "CAP-PAYMENTS-01"
    Then the query returns 1 audit entry for capability "CAP-PAYMENTS-01" with actor role "Architecture Enablement Squad"

  @p1 @negative @tamper
  Scenario: Tampering with a persisted audit trail entry is detected during chain integrity verification
    Given "Architecture Enablement Squad" has recorded request "REQ-PLT-772-TMP-001" for card "PLT-772" mapping capability "CAP-PAYMENTS-01" to service "svc-payment-initiation"
    And "Architecture Enablement Squad" has recorded request "REQ-PLT-772-TMP-002" for card "PLT-772" mapping capability "CAP-PAYMENTS-01" to services "svc-payment-initiation" and "svc-payment-ledger"
    When persisted audit entry 1 is tampered with by altering its actor role
    Then audit trail chain verification fails with violation code "AUDIT_CHAIN_TAMPERED"
