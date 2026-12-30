@PLT-787 @UC-BDAT-01 @BDAT-FS-01 @BDAT-F01 @ba-mvp
Feature: Banking service continuity requirements catalog: input validation (follow-up 9)
  As the owner operating the BDAT-BA delivery stream
  I want Banking service continuity requirements catalog: input validation (follow-up 9)
  So that every banking service has validated RTO, RPO, MTPD, failover, backup region, and runbook continuity requirements before publication

  @p0 @happy
  Scenario: The service validates and atomically records a compliant banking service continuity requirements catalog
    Given the BDAT-BA continuity catalog domain follows choreography reference "docs/README.md"
    When a valid service continuity catalog request for "PLT-787" is processed
    Then the continuity operation completes atomically and records an auditable outcome

  @p0 @negative
  Scenario: A malformed continuity catalog request missing owner and runbook is rejected as continuity gaps
    Given a malformed or out-of-policy continuity catalog request for "PLT-787"
    When the BDAT-BA continuity catalog domain validates the request
    Then continuity validation fails closed with explicit gaps and zero state corruption

  @p1 @negative
  Scenario: A service continuity requirement whose RTO exceeds MTPD is rejected
    Given a continuity catalog request for "PLT-787" where RTO exceeds MTPD
    When the BDAT-BA continuity catalog domain validates the request
    Then continuity validation fails closed with violation code "RTO_EXCEEDS_MTPD" and zero state corruption

  @p1 @negative
  Scenario: A tier-0 banking service violating failover policy is rejected
    Given a continuity catalog request for "PLT-787" with an unsupported tier-0 failover mode
    When the BDAT-BA continuity catalog domain validates the request
    Then continuity validation fails closed with violation code "TIER_FAILOVER_POLICY_VIOLATION" and zero state corruption

  @p1 @negative
  Scenario: A tier-0 banking service lacking multi-region backup coverage is rejected as a continuity gap
    Given a continuity catalog request for "PLT-787" with insufficient backup regions for tier-0
    When the BDAT-BA continuity catalog domain validates the request
    Then continuity validation fails closed with gap code "INSUFFICIENT_BACKUP_REGIONS" and zero state corruption

  @p1 @negative
  Scenario: A continuity catalog request with a path-traversing choreography reference is rejected
    Given a continuity catalog request for "PLT-787" with choreography reference "../outside.md"
    When the BDAT-BA continuity catalog domain validates the request
    Then continuity validation fails closed with violation code "INVALID_CHOREOGRAPHY_REF" and zero state corruption

  @p1 @negative
  Scenario: A continuity catalog request containing a personal identifier is rejected by anonymity policy
    Given a continuity catalog request for "PLT-787" containing a personal identifier in owner metadata
    When the BDAT-BA continuity catalog domain validates the request
    Then continuity validation fails closed with violation code "POLICY_ANONYMITY_VIOLATION" and zero state corruption
