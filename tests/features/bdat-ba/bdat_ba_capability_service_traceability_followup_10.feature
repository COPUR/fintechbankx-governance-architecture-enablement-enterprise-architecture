@PLT-788 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking capability to service catalog traceability: concurrency (follow-up 10)
  As the Architecture Enablement Squad operating the BDAT-BA delivery stream
  I want concurrent capability-to-service traceability registrations and updates to execute safely and atomically
  So that Business, Data, Application, and Technology catalog alignment never suffers lost updates, duplicate audit sequences, or torn reads under concurrent load

  @p0 @happy
  Scenario: Concurrent distinct capability-to-service registrations commit atomically without lost updates
    Given the BDAT-BA traceability catalog is initialized against choreography reference "docs/README.md" at catalog version 0
    When 6 concurrent squad writers register distinct banking capabilities "CAP-PAYMENTS-01" through "CAP-PAYMENTS-06" mapped to services "svc-payment-core-1" through "svc-payment-core-6"
    Then all 6 registrations commit atomically with unique monotonic audit sequences 1 through 6
    And the catalog advances to version 6 with all 6 capabilities and 6 services queryable and 6 valid JSON audit log entries

  @p0 @negative
  Scenario: Concurrent duplicate request submissions enforce idempotency and reject duplicates fail-closed
    Given the BDAT-BA traceability catalog is initialized against choreography reference "docs/README.md" at catalog version 0
    When 4 concurrent workers submit the identical request ID "REQ-PAYMENTS-DUP-001" for capability "CAP-PAYMENTS-01" mapped to "svc-payment-initiation"
    Then exactly 1 submission records an auditable outcome at catalog version 1
    And the remaining 3 submissions fail closed with concurrency code "DUPLICATE_REQUEST_ID" and zero state corruption

  @p0 @negative
  Scenario: Optimistic concurrency control rejects stale catalog version updates without overwriting newer commits
    Given capability "CAP-OPENFINANCE-01" owned by "Open Finance Tribe" is recorded at catalog version 1
    When 2 concurrent architects submit updates for "CAP-OPENFINANCE-01" both expecting catalog version 1
    Then exactly 1 update commits at catalog version 2
    And the stale update fails closed with concurrency code "CONCURRENT_MODIFICATION_CONFLICT" without altering the committed capability owner

  @p1 @negative
  Scenario: Lock contention exceeding the configured timeout fails closed with zero state corruption
    Given the BDAT-BA traceability catalog has a configured lock timeout of 0.05 seconds and is held by an active writer
    When a concurrent registration for capability "CAP-LENDING-01" mapped to "svc-loan-origination" attempts to commit
    Then the blocked registration fails closed with concurrency code "CONCURRENCY_LOCK_TIMEOUT"
    And the catalog remains unchanged at its pre-contention snapshot

  @p1 @happy
  Scenario: Concurrent readers observe linearizable snapshots without torn state during active commits
    Given the BDAT-BA traceability catalog is initialized against choreography reference "docs/README.md" at catalog version 0
    When 4 writers commit capabilities "CAP-RISK-01" through "CAP-RISK-04" concurrently while 4 readers inspect catalog snapshots
    Then every observed snapshot has matching catalog version, audit trail length, and complete capability-to-service references

  @p1 @happy
  Scenario: File-backed traceability store serializes concurrent multi-instance commits crash-safely
    Given a shared file-backed BDAT-BA traceability store initialized against choreography reference "docs/README.md"
    When 4 concurrent store instances commit distinct capabilities "CAP-TREASURY-01" through "CAP-TREASURY-04" to the same state file
    Then reloading the state file from disk recovers all 4 capabilities, 4 services, and monotonic audit sequences 1 through 4
