@PLT-805 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking business entity and data ownership alignment: concurrency (follow-up 11)
  As the owner operating the BDAT-BA delivery stream
  I want Banking business entity and data ownership alignment: concurrency (follow-up 11)
  So that Business, Data, Application and Technology architecture alignment preserves single-owner data boundaries under concurrent updates

  @p0 @happy @concurrency
  Scenario: Concurrent independent business entity ownership alignments commit atomically without lost updates
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    When 6 concurrent valid ownership alignment requests for "PLT-805" targeting distinct banking entities are processed
    Then all 6 operations complete atomically with contiguous audit sequences and zero lost updates

  @p0 @negative @concurrency
  Scenario: Concurrent conflicting updates to the same banking business entity fail closed via optimistic locking
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    And banking business entity "ENT-LOAN-ACCOUNT" is registered at version 1 under service "svc-ln-loan-lifecycle"
    When 2 concurrent updates for "PLT-805" target entity "ENT-LOAN-ACCOUNT" expecting version 1
    Then exactly 1 update commits at version 2 and 1 update fails closed with conflict code "OPTIMISTIC_LOCK_CONFLICT" and zero state corruption

  @p0 @negative @concurrency
  Scenario: Concurrent dual-owner claims on the same database schema fail closed preserving single data ownership
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    When 2 concurrent requests for "PLT-805" claim schema "sc_pay_initiation" for different owning services
    Then exactly 1 claim commits atomically and 1 claim fails closed with conflict code "SHARED_DATA_STORE_CONFLICT" and zero state corruption

  @p1 @negative @concurrency
  Scenario: Concurrent duplicate submissions with the same request ID are deduplicated idempotently
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    When 4 concurrent identical requests with request ID "REQ-PLT-805-IDEMPOTENT" are submitted
    Then exactly 1 request commits atomically and 3 requests fail closed with conflict code "DUPLICATE_REQUEST_ID" and zero duplicate audit entries

  @p1 @negative @concurrency
  Scenario: A request encountering lock contention beyond the configured timeout fails closed without corruption
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    And the ownership store write lock is held by another transaction with lock timeout 0.05 seconds
    When a valid ownership alignment request for "PLT-805" is submitted during lock contention
    Then it fails closed with conflict code "CONCURRENCY_LOCK_TIMEOUT" and zero state corruption

  @p1 @negative
  Scenario: Cross-context direct database access policy is rejected as a data ownership violation
    Given an ownership alignment request for "PLT-805" specifying access policy "direct_db"
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "DIRECT_DB_ACCESS_FORBIDDEN" and zero state corruption

  @p1 @negative
  Scenario: An ownership alignment request containing personal identifiers is rejected by anonymity policy
    Given an ownership alignment request for "PLT-805" containing a personal identifier in owner role metadata
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption

  @p1 @negative
  Scenario: An ownership alignment request with a path-traversing choreography reference is rejected
    Given an ownership alignment request for "PLT-805" with choreography reference "../outside.md"
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "INVALID_CHOREOGRAPHY_REF" and zero state corruption
