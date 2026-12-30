@PLT-779 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking capability to service catalog traceability: input validation (follow-up 7)
  As the owner operating the BDAT-BA delivery stream
  I want Banking capability to service catalog traceability: input validation (follow-up 7)
  So that Business, Data, Application and Technology architecture alignment across banking capabilities

  @p0 @happy
  Scenario: The service provides validation of malformed input for Banking capability to service catalog traceability
    Given the BDAT-BA service domain follows choreography reference "docs/README.md"
    When a valid domain request for "PLT-779" is processed
    Then the operation completes atomically and records an auditable outcome

  @p0 @negative
  Scenario: A banking capability without a supporting service or owner is reported as a traceability gap
    Given a malformed or out-of-policy request for "PLT-779"
    When the BDAT-BA domain validates the request
    Then it fails closed with an explicit error and zero state corruption

  @p1 @negative
  Scenario: A banking capability missing an accountable owner is rejected as a traceability gap
    Given a capability traceability request for "PLT-779" missing an accountable capability owner
    When the BDAT-BA domain validates the request
    Then it fails closed with gap code "MISSING_CAPABILITY_OWNER" and zero state corruption

  @p1 @negative
  Scenario: A banking capability referencing an unknown supporting service is rejected
    Given a capability traceability request for "PLT-779" referencing an unknown service ID
    When the BDAT-BA domain validates the request
    Then it fails closed with gap code "UNKNOWN_SUPPORTING_SERVICE" and zero state corruption

  @p1 @negative
  Scenario: A request with a path-traversing choreography reference is rejected
    Given a capability traceability request for "PLT-779" with choreography reference "../outside.md"
    When the BDAT-BA domain validates the request
    Then it fails closed with violation code "INVALID_CHOREOGRAPHY_REF" and zero state corruption

  @p1 @negative
  Scenario: A request containing personal identifiers or local paths is rejected by anonymity policy
    Given a capability traceability request for "PLT-779" containing a personal identifier in owner metadata
    When the BDAT-BA domain validates the request
    Then it fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption
