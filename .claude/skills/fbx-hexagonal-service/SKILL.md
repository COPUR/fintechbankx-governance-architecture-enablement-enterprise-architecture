---
name: fbx-hexagonal-service
description: "How to build, change or review a DDD hexagonal (ports and adapters) Java 23 / Spring Boot 3.3 service in the FinTechBankX repos: the two module layouts actually in use (com.bank.<context> multi-module cores and com.enterprise.openfinance.<capability> single-module services), where aggregates, value objects, domain events, in/out ports and adapters go, the forbidden dependencies, ArchUnit rules, test layers and the known drift to fix. Use when adding a use case, aggregate, endpoint, repository or event publisher to a loan, payment, customer, risk, compliance or open-finance service, or when reviewing one."
---

# Hexagonal DDD services in FinTechBankX

The normative standard is `docs/HEXAGONAL_ARCHITECTURE_GUARDRAILS.md` and `AGENTS.md` in `enterprise-loan-management-system`, and ADR-001 (DDD) and ADR-002 (hexagonal) under its `docs/architecture/adr/`. For the split repos, `docs/architecture/guardrails/FINTECHBANKX_SERVICE_GUARDRAILS.md` in the enterprise-architecture repo (ADR-028) says how that standard applies: package root free per repo (new repos `com.fintechbankx.<context>.<capability>`), layer layout and four ArchUnit rules mandatory, and a per-repo conformance table. The split repos follow the standard with two concrete layouts. **Follow the layout the repo already uses**; don't migrate a repo to the other layout as a side effect.

## 1. The two layouts in use

**A. Multi-module cores** (`lendingpayments-loan-lifecycle-core`, `...-initiation-settlement`, `riskcompliance-*`, `customer-profile-kyc-core`; package root `com.bank.<context>`):

```
<context>-domain/          com.bank.<context>.domain        aggregates, value objects, events, domain services, port/in, port/out
<context>-application/     com.bank.<context>.application   use-case services, saga, dto, mappers
<context>-infrastructure/   com.bank.<context>.infrastructure web, persistence|repository, external, config
shared-kernel/             com.bank.shared.kernel           AggregateRoot<ID>, Entity<ID>, ValueObject, DomainEvent, Money, CustomerId
legacy/<x>-service/        code copied from the monolith; read-only reference, do not extend
```

**B. Open-finance and payment-capability services** (`openfinance-*`, and the `...-bulk-orchestration`, `-recurring-mandates`, `-request-to-pay` repos; package root `com.enterprise.openfinance.<capability>`):

```
domain/{model, command, query, exception, port/in (*UseCase), port/out (*Port)}
application/                           use-case implementations of the *UseCase ports
infrastructure/{rest(/dto), persistence(/mongo|/entity,/mapper), cache, event, security, config, observability}
```

Tests mirror main: `domain` unit tests, `infrastructure/{rest, contract, functional, integration, persistence, security}`.

## 2. Dependency rule

```
infrastructure ──▶ application ──▶ domain ◀── (nothing)
```

- The domain depends only on the JDK and `shared-kernel`. **No** `jakarta.persistence`, `org.springframework.*`, Jackson, Kafka, Mongo or Lombok `@Slf4j` logging frameworks in domain classes.
- Application services orchestrate: load aggregate through an out-port, call **one** aggregate method, save, publish the aggregate's events. Business rules live in the aggregate or a domain service, never in the application service or the controller.
- Infrastructure implements out-ports (`*Repository`, `*Port`) and drives in-ports (`*UseCase`). JPA entities and Mongo documents are separate classes mapped to and from the domain (MapStruct 1.6.3 is on the classpath).
- Controllers accept typed request DTOs. `Map<String,Object>` in a `*Controller.java` fails `ci/test`.
- A context never imports another context's packages. It calls that context's published API through an out-port adapter (anti-corruption layer) or reacts to its events.

## 3. Domain modelling rules

- Aggregates extend `AggregateRoot<ID>`, guard their invariants in methods (`loan.disburse(...)`, `customer.reserveCredit(Money)`), and register events with `addDomainEvent(...)`. The application layer publishes `getDomainEvents()` after save, then `clearDomainEvents()`.
- Use value objects instead of primitives: `Money` (never a bare `BigDecimal` amount), `CustomerId`, `LoanId`, `InterestRate`. Value objects are immutable and validate in the constructor.
- Money arithmetic states currency, scale and `RoundingMode` explicitly. Installment schedules must sum exactly to principal plus interest; test the last-installment adjustment.
- Domain events are past-tense facts (`LoanDisbursedEvent`, `PaymentCompleted`). Their public form follows `fbx-contracts-and-events`.
- Throw domain exceptions for rule violations (`InsufficientCreditException`); adapters translate infrastructure exceptions into domain or application exceptions.
- Keep aggregates small. Reference other aggregates by id, never by object, especially across contexts.

## 4. Enforcement

ArchUnit (`com.tngtech.archunit:archunit-junit5:1.4.1`) exists in the layout-A repos as `<context>-{domain,application}/src/test/java/com/bank/<context>/{domain,application}/*ArchitectureTest.java`. Each test holds one rule: the domain does not depend on application or infrastructure. When you touch a service, strengthen rather than weaken these tests:

```java
noClasses().that().resideInAPackage("com.bank.loan.domain..")
    .should().dependOnClassesThat().resideInAnyPackage(
        "com.bank.loan.application..", "com.bank.loan.infrastructure..",
        "org.springframework..", "jakarta.persistence..")
    .check(classes);
```

- Don't add `allowEmptyShould(true)` to a new rule unless the package is genuinely empty.
- Layout-B repos have no ArchUnit tests yet. Adding one (domain free of Spring and infrastructure) is a good first story for those repos.
- Coverage: the open-finance repos enforce `jacocoTestCoverageVerification` LINE ≥ 0.85 on `check`.

## 5. Test layers for a change

1. **Domain unit test first** (red, then green): concrete figures, every invariant and every rejected transition.
2. **Application test** with in-memory or mocked out-ports: orchestration and the events emitted.
3. **Adapter tests:** web slice (`@WebMvcTest`) for request validation and error mapping; persistence with Testcontainers (PostgreSQL or Mongo) for mapping and queries.
4. **Contract test** when the change touches an OpenAPI path or an event payload.
5. **ArchUnit** stays green.

Run `./gradlew test` where a wrapper exists, otherwise `gradle test` (Gradle 9.x, Java 23).

## 6. Known drift (fix it when you touch it, never copy it)

- `open-finance-domain/.../domain/service/DistributedConsentService.java` in the bulk, recurring-mandates and request-to-pay repos imports Spring (`@CacheEvict`) and Lombok into the domain, and duplicates consent logic that belongs to `openfinance-consent-auth-service`.
- `loan-lifecycle-core` keeps a `Customer` class in `com.bank.loan.domain`. Customer is owned by the customer context; inside lending it should be a local read model or a `CustomerId` reference.
- Layout-A loan and customer repos have no `port/in` / `port/out` packages yet; their repositories sit in `infrastructure/repository`. New use cases should introduce ports instead of extending the pattern.
- The guardrail doc's `com.bank.loanmanagement.<ctx>` root and `adapter/in|out` naming are not used in the split repos, and are not required (ADR-028): keep the repo's root, keep technology-named adapter packages.

## Review checklist

- [ ] change lives in the context that owns the aggregate (`fbx-domain-map`)
- [ ] no framework or persistence imports in the domain
- [ ] business rule in the aggregate, not the service or controller
- [ ] value objects, not primitives, for money and identifiers
- [ ] events registered by the aggregate and published after save
- [ ] domain test red then green; ArchUnit green
- [ ] contract updated first if an API or event changed

Related: `fbx-domain-map`, `fbx-contracts-and-events`, `fbx-evidence-and-recovery`.
