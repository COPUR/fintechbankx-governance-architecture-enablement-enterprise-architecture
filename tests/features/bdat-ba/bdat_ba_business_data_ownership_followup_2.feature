@PLT-768 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking business entity and data ownership alignment: idempotency (follow-up 2)
  As the owner operating the BDAT-BA delivery stream
  I want Banking business entity and data ownership alignment: idempotency (follow-up 2)
  So that Business, Data, Application and Technology architecture alignment across banking capabilities enforces single-owner data governance with idempotent replay safety

  @p0 @happy @idempotency
  Scenario: Replaying an identical business entity data ownership request with the same idempotency key returns the original outcome without duplicating state
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    When a valid data ownership alignment request for "PLT-768" with idempotency key "IDEM-PLT-768-001" is processed
    And the same data ownership alignment request for "PLT-768" with idempotency key "IDEM-PLT-768-001" is replayed
    Then the replay returns the original auditable outcome with zero duplicate mutations

  @p0 @negative @idempotency
  Scenario: Reusing an idempotency key with a modified business entity payload fails closed with zero state corruption
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    And a valid data ownership alignment request for "PLT-768" with idempotency key "IDEM-PLT-768-002" has been committed
    When a modified data ownership alignment request for "PLT-768" reuses idempotency key "IDEM-PLT-768-002"
    Then it fails closed with violation code "IDEMPOTENCY_KEY_CONFLICT" and zero state corruption

  @p1 @negative
  Scenario: A data ownership request without an idempotency key is rejected fail-closed
    Given a data ownership alignment request for "PLT-768" missing an idempotency key
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "MISSING_IDEMPOTENCY_KEY" and zero state corruption

  @p1 @negative
  Scenario: Two services claiming ownership of the same database schema are rejected as a single-owner violation
    Given a data ownership alignment request for "PLT-768" where two services claim the same schema
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "SHARED_SCHEMA_OWNERSHIP_CONFLICT" and zero state corruption

  @p1 @negative
  Scenario: Direct cross-service database access policy is rejected fail-closed
    Given a data ownership alignment request for "PLT-768" declaring direct database access
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "DIRECT_DB_ACCESS_FORBIDDEN" and zero state corruption

  @p1 @negative
  Scenario: A data ownership request containing a personal identifier in data owner metadata is rejected by anonymity policy
    Given a data ownership alignment request for "PLT-768" containing a personal identifier in data owner metadata
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption
