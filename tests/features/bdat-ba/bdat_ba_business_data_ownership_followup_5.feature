@PLT-773 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking business entity and data ownership alignment: audit trail (follow-up 5)
  As the owner operating the BDAT-BA delivery stream
  I want Banking business entity and data ownership alignment: audit trail (follow-up 5)
  So that every banking business entity has a single accountable data owner and a tamper-evident audit trail

  @p0 @happy
  Scenario: Valid business entity and data ownership alignment records an atomic hash-chained audit trail entry
    Given the BDAT-BA data ownership domain follows choreography reference "docs/README.md"
    When a valid business data ownership alignment request for "PLT-773" is processed
    Then the alignment commits atomically and records a verifiable hash-chained audit trail entry

  @p0 @happy
  Scenario: Transferring business entity data ownership appends a linked audit entry capturing the ownership transition
    Given the BDAT-BA data ownership domain has an aligned business entity "ENT-PAYMENT-01" owned by "svc-payment-initiation"
    When an ownership transfer request for "PLT-773" moves "ENT-PAYMENT-01" to "svc-payment-settlement"
    Then the audit trail records the ownership transition and passes cryptographic chain verification

  @p0 @negative
  Scenario: A business entity alignment with missing owner or direct DB access fails closed without state corruption
    Given a malformed or out-of-policy data ownership request for "PLT-773"
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with an explicit ownership error and zero state corruption

  @p1 @negative
  Scenario: Conflicting bounded contexts claiming the same data store schema are rejected
    Given a data ownership request for "PLT-773" where two services share the same data store schema
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "SHARED_SCHEMA_VIOLATION" and zero state corruption

  @p1 @negative
  Scenario: Tampering with a committed audit trail entry is detected during chain verification
    Given a committed data ownership audit trail for "PLT-773" with a tampered entry hash
    When the BDAT-BA data ownership domain verifies the audit trail integrity
    Then audit trail verification fails closed with violation code "TAMPERED_AUDIT_ENTRY"

  @p1 @negative
  Scenario: A data ownership request containing personal identifiers is rejected by anonymity policy
    Given a data ownership request for "PLT-773" containing a personal identifier in owner metadata
    When the BDAT-BA data ownership domain validates the request
    Then it fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption
