# COSMIC / ISO 19761 functional size: 8 CFP (FP1=5 CFP [1E+2R+1W+1X], FP2=3 CFP [1E+1R+0W+1X])
# Separate squad estimate: Story Points (grooming/velocity-only): 3 SP
@PLT-786 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking business entity and data ownership alignment: input validation (follow-up 8)
  As the owner operating the BDAT-BA delivery stream
  I want Banking business entity and data ownership alignment: input validation (follow-up 8)
  So that Business, Data, Application and Technology architecture alignment across banking capabilities

  @p0 @happy
  Scenario: The service provides validation of malformed input for Banking business entity and data ownership alignment
    Given the BDAT-BA service domain follows choreography reference "docs/README.md"
    When a valid domain request for "PLT-786" is processed
    Then the operation completes atomically and records an auditable outcome

  @p0 @negative
  Scenario: Conflicting or missing data ownership is reported with the affected business entity
    Given a malformed or out-of-policy request for "PLT-786"
    When the BDAT-BA domain validates the request
    Then it fails closed with an explicit error and zero state corruption

  @p1 @negative
  Scenario: A banking business entity missing an accountable data owner is rejected with the affected entity
    Given a data ownership request for "PLT-786" where entity "ENT-LOAN-01" is missing a data owner
    When the BDAT-BA domain validates the request
    Then it fails closed with conflict "MISSING_DATA_OWNER" for entity "ENT-LOAN-01" and zero state corruption

  @p1 @negative
  Scenario: Conflicting ownership of the same business entity across two services is rejected
    Given a data ownership request for "PLT-786" where entity "ENT-PAYMENT-01" is claimed by two services
    When the BDAT-BA domain validates the request
    Then it fails closed with conflict "CONFLICTING_ENTITY_OWNERSHIP" for entity "ENT-PAYMENT-01" and zero state corruption

  @p1 @negative
  Scenario: Shared database schema ownership across different services is rejected
    Given a data ownership request for "PLT-786" where entity "ENT-DISPUTE-01" shares data store "payment_transactions" with another service
    When the BDAT-BA domain validates the request
    Then it fails closed with conflict "CONFLICTING_DATA_STORE_OWNERSHIP" for entity "ENT-DISPUTE-01" and zero state corruption

  @p1 @negative
  Scenario: Direct database access policy across services is rejected
    Given a data ownership request for "PLT-786" where entity "ENT-CONSENT-01" declares access policy "direct-db"
    When the BDAT-BA domain validates the request
    Then it fails closed with conflict "FORBIDDEN_ACCESS_POLICY" for entity "ENT-CONSENT-01" and zero state corruption

  @p1 @negative
  Scenario: A business entity referencing an unregistered owning service is rejected
    Given a data ownership request for "PLT-786" where entity "ENT-RISK-01" references an unknown owning service
    When the BDAT-BA domain validates the request
    Then it fails closed with conflict "UNKNOWN_OWNING_SERVICE" for entity "ENT-RISK-01" and zero state corruption

  @p1 @negative
  Scenario: Reassigning a committed business entity to a different service is rejected as a conflict
    Given a data ownership request for "PLT-786" attempting to reassign committed entity "ENT-BASELINE-01" to another service
    When the BDAT-BA domain validates the request
    Then it fails closed with conflict "CONFLICTING_ENTITY_OWNERSHIP" for entity "ENT-BASELINE-01" and zero state corruption

  @p1 @negative
  Scenario: A data ownership request containing personal identifiers is rejected by anonymity policy
    Given a data ownership request for "PLT-786" containing a personal identifier in data owner metadata
    When the BDAT-BA domain validates the request
    Then it fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption
