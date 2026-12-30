@PLT-777 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking service continuity requirements catalog: audit trail (follow-up 6)
  As the owner operating the BDAT-BA delivery stream
  I want Banking service continuity requirements catalog: audit trail (follow-up 6)
  So that Business, Data, Application and Technology architecture alignment across banking capabilities maintains an immutable, tamper-evident continuity audit trail

  @p0 @happy
  Scenario: Registering banking service continuity requirements records an atomic hash-chained audit entry
    Given the BDAT-BA continuity catalog follows choreography reference "docs/README.md"
    When a valid continuity catalog registration request for "PLT-777" is processed
    Then the continuity operation completes atomically and appends a verified audit trail entry

  @p0 @happy
  Scenario: Updating and retiring a continuity requirement preserves cryptographic audit chain continuity
    Given the BDAT-BA continuity catalog follows choreography reference "docs/README.md"
    When a valid continuity catalog registration request for "PLT-777" is processed
    And a valid continuity catalog update request for "PLT-777" is processed
    And a valid continuity catalog retirement request for "PLT-777" is processed
    Then the continuity audit trail contains 3 linked entries and passes integrity verification

  @p0 @negative
  Scenario: A malformed or out-of-policy continuity catalog request fails closed with zero state corruption
    Given a malformed or out-of-policy continuity request for "PLT-777"
    When the BDAT-BA continuity domain processes the request
    Then the continuity request fails closed with an explicit error and zero state corruption

  @p1 @negative
  Scenario: A continuity requirement with RPO exceeding RTO is rejected without mutating the audit trail
    Given a continuity request for "PLT-777" where RPO exceeds RTO
    When the BDAT-BA continuity domain processes the request
    Then the continuity request fails closed with violation code "RPO_EXCEEDS_RTO" and zero state corruption

  @p1 @negative
  Scenario: Updating an unknown continuity requirement fails closed with zero state corruption
    Given a continuity update request for "PLT-777" targeting an unknown requirement ID
    When the BDAT-BA continuity domain processes the request
    Then the continuity request fails closed with violation code "UNKNOWN_REQUIREMENT_ID" and zero state corruption

  @p1 @negative
  Scenario: Tampering with a recorded audit trail entry is detected by integrity verification
    Given the BDAT-BA continuity catalog follows choreography reference "docs/README.md"
    When a valid continuity catalog registration request for "PLT-777" is processed
    And an audit trail record is tampered with in storage
    Then audit trail integrity verification fails with violation code "AUDIT_HASH_MISMATCH"

  @p1 @negative
  Scenario: A continuity request containing personal identifiers or path traversal is rejected by policy
    Given a continuity request for "PLT-777" containing a personal identifier and path traversal
    When the BDAT-BA continuity domain processes the request
    Then the continuity request fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption
