@PLT-770 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking service continuity requirements catalog: idempotency (follow-up 3)
  As the owner operating the BDAT-BA delivery stream
  I want Banking service continuity requirements catalog: idempotency (follow-up 3)
  So that Business, Data, Application and Technology architecture alignment across banking capabilities

  @p0 @happy @idempotency
  Scenario: Replaying a valid continuity catalog request with the same idempotency key returns the original auditable outcome without duplicate writes
    Given the BDAT-BA continuity catalog domain follows choreography reference "docs/README.md"
    When a valid continuity catalog request for "PLT-770" with idempotency key "IDEM-PLT-770-001" is submitted twice with identical payload
    Then the first submission commits atomically and the replay returns the same audit record with zero duplicate state

  @p0 @negative @idempotency
  Scenario: Reusing an idempotency key with a mutated continuity payload fails closed as an idempotency conflict
    Given the BDAT-BA continuity catalog domain follows choreography reference "docs/README.md"
    And a valid continuity catalog request for "PLT-770" with idempotency key "IDEM-PLT-770-CONFLICT" has been recorded
    When a mutated continuity catalog request for "PLT-770" reuses idempotency key "IDEM-PLT-770-CONFLICT"
    Then it fails closed with conflict code "IDEMPOTENCY_CONFLICT" and zero state corruption

  @p1 @negative
  Scenario: A continuity catalog request missing an idempotency key is rejected fail-closed
    Given a continuity catalog request for "PLT-770" missing an idempotency key
    When the BDAT-BA continuity domain validates the request
    Then it fails closed with violation code "MISSING_IDEMPOTENCY_KEY" and zero state corruption

  @p1 @negative
  Scenario: A continuity requirement exceeding its tier RTO or RPO ceiling is rejected as a continuity gap
    Given a continuity catalog request for "PLT-770" whose tier-0 requirement exceeds the RTO ceiling
    When the BDAT-BA continuity domain validates the request
    Then it fails closed with continuity gap code "RTO_EXCEEDS_TIER_LIMIT" and zero state corruption

  @p1 @negative
  Scenario: A continuity requirement missing an accountable owner is rejected as a continuity gap
    Given a continuity catalog request for "PLT-770" missing an accountable continuity owner
    When the BDAT-BA continuity domain validates the request
    Then it fails closed with continuity gap code "MISSING_CONTINUITY_OWNER" and zero state corruption

  @p1 @negative
  Scenario: A continuity catalog request containing personal identifiers or path traversal is rejected
    Given a continuity catalog request for "PLT-770" containing a personal identifier in owner metadata
    When the BDAT-BA continuity domain validates the request
    Then it fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption
