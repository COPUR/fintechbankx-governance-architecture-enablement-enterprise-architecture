# Repository Bootstrap Manifest (DDD + EDA)

## Purpose

This manifest starts transformation by defining target repositories with aligned:

1. Business context
2. Runtime service ID
3. Application ID
4. Data ownership target
5. Event namespace
6. Squad ownership

## Runtime and Platform Repositories

| Repo | Context | Owning Tribe | Service ID | App ID | DB (Prod Pattern) | Primary Event Namespace | Owning Squad | Wave |
| --- | --- | --- | --- | --- | --- | --- | --- |
| fintechbankx-openfinance-consent-authorization-service | Open Finance | Open Finance Tribe | svc-of-consent-authorization | app.of.consent-authorization | db_of_consent_authorization_prod | evt.of.consent | Consent and Authorization Squad | 2 |
| fintechbankx-openfinance-personal-financial-data-service | Open Finance | Open Finance Tribe | svc-of-personal-financial-data | app.of.personal-financial-data | db_of_personal_financial_data_prod | evt.of.account | Retail Financial Data Squad | 2 |
| fintechbankx-openfinance-business-financial-data-service | Open Finance | Open Finance Tribe | svc-of-business-financial-data | app.of.business-financial-data | db_of_business_financial_data_prod | evt.of.corporate | Corporate Financial Data Squad | 2 |
| fintechbankx-openfinance-payee-verification-service | Open Finance | Open Finance Tribe | svc-of-payee-verification | app.of.payee-verification | db_of_payee_verification_prod | evt.of.payee | Payee and Metadata Squad | 1 |
| fintechbankx-openfinance-banking-metadata-service | Open Finance | Open Finance Tribe | svc-of-banking-metadata | app.of.banking-metadata | db_of_banking_metadata_prod | evt.of.metadata | Payee and Metadata Squad | 2 |
| fintechbankx-openfinance-open-products-catalog-service | Open Finance | Open Finance Tribe | svc-of-open-products-catalog | app.of.open-products-catalog | db_of_open_products_catalog_prod | evt.of.products | Open Data Squad | 1 |
| fintechbankx-openfinance-atm-directory-service | Open Finance | Open Finance Tribe | svc-of-atm-directory | app.of.atm-directory | db_of_atm_directory_prod | evt.of.atm | Open Data Squad | 1 |
| fintechbankx-lending-loan-lifecycle-service | Lending | Lending and Money Movement Tribe | svc-ln-loan-lifecycle | app.ln.loan-lifecycle | db_ln_loan_lifecycle_prod | evt.ln.loan | Loan Lifecycle Squad | 3 |
| fintechbankx-payments-initiation-settlement-service | Payments | Lending and Money Movement Tribe | svc-pay-initiation-settlement | app.pay.initiation-settlement | db_pay_initiation_settlement_prod | evt.pay.payment | Payment Orchestration Squad | 3 |
| fintechbankx-payments-recurring-mandates-service | Payments | Lending and Money Movement Tribe | svc-pay-recurring-mandates | app.pay.recurring-mandates | db_pay_recurring_mandates_prod | evt.pay.mandate | Recurring and Bulk Payments Squad | 3 |
| fintechbankx-payments-bulk-orchestration-service | Payments | Lending and Money Movement Tribe | svc-pay-bulk-orchestration | app.pay.bulk-orchestration | db_pay_bulk_orchestration_prod | evt.pay.bulk | Recurring and Bulk Payments Squad | 3 |
| fintechbankx-payments-request-to-pay-service | Payments | Lending and Money Movement Tribe | svc-pay-request-to-pay | app.pay.request-to-pay | db_pay_request_to_pay_prod | evt.pay.rtp | Recurring and Bulk Payments Squad | 3 |
| fintechbankx-customer-profile-kyc-service | Customer | Lending and Money Movement Tribe | svc-cus-profile-kyc | app.cus.profile-kyc | db_cus_profile_kyc_prod | evt.cus.customer | Customer and KYC Squad | 4 |
| fintechbankx-risk-decisioning-service | Risk | Lending and Money Movement Tribe | svc-rsk-decisioning | app.rsk.decisioning | db_rsk_decisioning_prod | evt.rsk.risk | Risk and Compliance Decisioning Squad | 4 |
| fintechbankx-compliance-evidence-service | Compliance | Lending and Money Movement Tribe | svc-cmp-evidence | app.cmp.evidence | db_cmp_evidence_prod | evt.cmp.compliance | Risk and Compliance Decisioning Squad | 4 |
| fintechbankx-platform-identity-keycloak-ldap | Platform | Platform and Reliability Tribe | svc-idn-keycloak-ldap | app.idn.keycloak-ldap | db_idn_keycloak_ldap_prod | evt.idn.identity | Identity Platform Squad | 0 |
| fintechbankx-platform-service-mesh-security | Platform | Platform and Reliability Tribe | svc-msh-security | app.msh.security | N/A | evt.msh.policy | Mesh Security Squad | 0 |
| fintechbankx-platform-event-streaming | Platform | Platform and Reliability Tribe | svc-evt-streaming | app.evt.streaming | db_evt_streaming_prod | evt.evt.platform | Event Platform Squad | 0 |
| fintechbankx-platform-observability-sre | Platform | Platform and Reliability Tribe | svc-obs-sre | app.obs.sre | db_obs_sre_prod | evt.obs.telemetry | Observability and SRE Squad | 0 |
| fintechbankx-platform-delivery-templates | Platform | Platform and Reliability Tribe | svc-dly-templates | app.dly.templates | N/A | evt.dly.pipeline | DevSecOps Enablement Squad | 0 |
| fintechbankx-platform-terraform-modules | Platform | Platform and Reliability Tribe | svc-iac-modules | app.iac.modules | N/A | evt.iac.module | Infrastructure and Data Platform Squad | 0 |
| fintechbankx-contracts-openapi-catalog | Contracts | Governance and Contract Control | svc-ctr-openapi-catalog | app.ctr.openapi-catalog | db_ctr_openapi_catalog_prod | evt.ctr.openapi | API Governance Guild | 4 |
| fintechbankx-contracts-asyncapi-catalog | Contracts | Governance and Contract Control | svc-ctr-asyncapi-catalog | app.ctr.asyncapi-catalog | db_ctr_asyncapi_catalog_prod | evt.ctr.asyncapi | API Governance Guild | 4 |
| fintechbankx-contracts-schema-registry | Contracts | Governance and Contract Control | svc-ctr-schema-registry | app.ctr.schema-registry | db_ctr_schema_registry_prod | evt.ctr.schema | API Governance Guild | 4 |
| fintechbankx-governance-architecture-adr-runbooks | Governance | Governance and Contract Control | svc-gov-architecture-runbooks | app.gov.architecture-runbooks | N/A | evt.gov.architecture | Architecture Board | 4 |
| neo-fintechbankx-corebanking-accounts-ledger-service | Core Banking | Lending and Money Movement Tribe | svc-acc-accounts-ledger | app.acc.accounts-ledger | db_acc_accounts_ledger_prod | evt.acc.account | Payment Orchestration Squad | 3 |
| neo-fintechbankx-islamicfinance-financing-service | Islamic Finance | Lending and Money Movement Tribe | svc-isf-financing | app.isf.financing | db_isf_financing_prod | evt.isf.financing | Loan Lifecycle Squad | 5 |
| neo-fintechbankx-openfinance-insurance-data-quotes | Open Finance | Open Finance Tribe | svc-of-insurance-data-quotes | app.of.insurance-data-quotes | db_of_insurance_data_quotes_prod | evt.of.insurance | Retail Financial Data Squad | 2 |
| neo-fintechbankx-openfinance-fx-quotes-service | Open Finance | Open Finance Tribe | svc-of-fx-quotes | app.of.fx-quotes | db_of_fx_quotes_prod | evt.of.fx | Corporate Financial Data Squad | 5 |
| neo-fintechbankx-paymentschemes-ae-domestic-gateway-service | Payment Schemes | Lending and Money Movement Tribe | svc-psg-ae | app.psg.ae | db_psg_ae_prod | evt.psg.ae-instruction | Payment Schemes Squad | 6 |
| neo-fintechbankx-paymentschemes-swift-crossborder-gateway-service | Payment Schemes | Lending and Money Movement Tribe | svc-psg-swift | app.psg.swift | db_psg_swift_prod | evt.psg.swift-instruction | Payment Schemes Squad | 6 |
| neo-fintechbankx-paymentschemes-tr-fast-bkm-gateway-service | Payment Schemes | Lending and Money Movement Tribe | svc-psg-tr | app.psg.tr | db_psg_tr_prod | evt.psg.tr-instruction | Payment Schemes Squad | 6 |
| neo-fintechbankx-paymentschemes-cbdc-gateway-service | Payment Schemes | Lending and Money Movement Tribe | svc-psg-cbdc | app.psg.cbdc | db_psg_cbdc_prod | evt.psg.cbdc-instruction | Payment Schemes Squad | 6 |
| neo-fintechbankx-treasury-liquidity-position-service | Liquidity | Lending and Money Movement Tribe | svc-liq-liquidity-position | app.liq.liquidity-position | db_liq_liquidity_position_prod | evt.liq.position | Payment Orchestration Squad | 5 |
| neo-fintechbankx-digitalcurrency-wallet-service | Digital Currency | Lending and Money Movement Tribe | svc-dcw-wallet | app.dcw.wallet | db_dcw_wallet_prod | evt.dcw.wallet | Payment Schemes Squad | 6 |
| neo-fintechbankx-bpo-process-orchestration | Process Orchestration | Platform and Reliability Tribe | svc-bpo-process | app.bpo.process-orchestration | db_bpo_event_bridge_prod | evt.bpo.process | Process Platform Squad | 5 |
| neo-fintechbankx-engagement-notifications-service | Notifications | Platform and Reliability Tribe | svc-ntf-notifications | app.ntf.notifications | db_ntf_notifications_prod | evt.ntf.notification | Engagement Squad | 6 |
| neo-fintechbankx-regulatory-reporting-service | Regulatory Reporting | Lending and Money Movement Tribe | svc-reg-reporting | app.reg.reporting | db_reg_reporting_prod | evt.reg.report | Risk and Compliance Decisioning Squad | 6 |
| neo-fintechbankx-engagement-rewards-service | Engagement Rewards | Platform and Reliability Tribe | svc-rwd-engagement-rewards | app.rwd.engagement-rewards | db_rwd_engagement_rewards_prod | evt.rwd.campaign | Engagement Squad | 6 |

## Notes

1. `N/A` DB entries indicate stateless or file/config-driven repositories.
2. `_prod` suffix is environment-specific and must be replaced per environment.
3. Each repo must include a `README` ownership block and `CODEOWNERS` with squad and tribe mapping.
4. Rows for the phase-next contexts (`psg`, `liq`, `dcw`, `bpo`, `ntf`, `reg`, `rwd`) are planned. Their ADRs are Proposed (ADR-043 to ADR-051) or not yet written (`liq`, `ntf`, `reg`). Do not create their repositories before the owner approves the ADR.
5. `liq` uses the Payment Orchestration Squad, as the ledger row does, until F5-K2 (owner of the ledger and liquidity) is decided.
6. The gateway service ids are family-level (`svc-psg-<family>`), one per rail family (ADR-043). The cbdc repository name does not name a rail design.
