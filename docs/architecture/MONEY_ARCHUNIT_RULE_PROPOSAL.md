# Proposal: an ArchUnit rule for money in the domain

Status: Proposed. For the service owners of the layout-A cores (loan, payment, customer, risk, compliance) and, once they have ArchUnit, the layout-B services.

## Why ArchUnit and not a hook

`AGENTS.md` in `enterprise-loan-management-system` says an amount is a `Money` value object, never a bare `BigDecimal`. A text check at write time cannot apply that rule: `Money` itself holds a `BigDecimal`, and so do value objects for rates and ratios such as `InterestRate`. A hook would flag the legitimate cases and miss the real ones. ArchUnit sees types, so it can say exactly which classes may hold a `BigDecimal`. The framework rules (no Spring or JPA in the domain) are enforced at write time by the domain guard hook in `.claude/hooks/`.

## The rule

Two rules per domain module, next to the existing `*DomainArchitectureTest`:

1. No `double`, `Double`, `float` or `Float` field anywhere in the domain.
2. Only value objects (classes that implement `com.bank.shared.kernel.domain.ValueObject`) may have a `BigDecimal` field. An aggregate, entity, event or domain service holds `Money`, `InterestRate` or another value object instead.

```java
package com.bank.loan.domain;

import com.bank.shared.kernel.domain.ValueObject;
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.core.importer.ImportOption;
import org.junit.jupiter.api.Test;

import java.math.BigDecimal;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.fields;

class LoanMoneyArchitectureTest {

    private static final JavaClasses DOMAIN = new ClassFileImporter()
        .withImportOption(ImportOption.Predefined.DO_NOT_INCLUDE_TESTS)
        .importPackages("com.bank.loan.domain");

    @Test
    void domainHoldsNoFloatingPointFields() {
        fields().that().areDeclaredInClassesThat().resideInAPackage("com.bank.loan.domain..")
            .should().notHaveRawType(double.class)
            .andShould().notHaveRawType(Double.class)
            .andShould().notHaveRawType(float.class)
            .andShould().notHaveRawType(Float.class)
            .because("amounts are Money and rates are InterestRate; binary floating point cannot hold money exactly")
            .check(DOMAIN);
    }

    @Test
    void onlyValueObjectsHoldBigDecimalFields() {
        fields().that().areDeclaredInClassesThat().resideInAPackage("com.bank.loan.domain..")
            .and().areDeclaredInClassesThat().doNotImplement(ValueObject.class)
            .should().notHaveRawType(BigDecimal.class)
            .because("an amount in an aggregate, entity or event is Money (shared kernel), which carries currency and scale")
            .check(DOMAIN);
    }
}
```

For another context, change the package and the class name.

## What it finds today

Run locally on 2026-10-17 against `main` of two repositories (Temurin 23.0.2, Gradle, ArchUnit 1.4.1 from each repo's build):

| Repository | Floating-point rule | BigDecimal rule |
|---|---|---|
| `fintechbankx-lendingpayments-loan-lifecycle-core` | passes | 4 violations, all in `LoanEligibilityService`: `MIN_MONTHLY_INCOME` (an amount, should be `Money`), `DEFAULT_ANNUAL_INTEREST_RATE` (should be `InterestRate`), `MAX_DEBT_TO_INCOME_RATIO` and `INCOME_MULTIPLIER_REQUIREMENT` (ratios) |
| `fintechbankx-lendingpayments-payment-orchestration-initiation-settlement` | passes | 1 violation: `PaymentType.baseFee` (an amount, should be `Money`) |

The customer, risk and compliance repositories have different Gradle module names on `main`, so the rule was not run there.

## Adopting it

1. Fix the violations first, in the owning repository, test first: `MIN_MONTHLY_INCOME` and `baseFee` become `Money`; the interest rate becomes `InterestRate`; the two ratios become a small `Ratio` value object (or stay inside a value object that implements `ValueObject`).
2. Add the test without `allowEmptyShould(true)`, so it cannot pass on an empty import.
3. Don't add a freeze or an exception list. If a class truly needs a raw `BigDecimal`, it is a value object and implements `ValueObject`.

Later, the same rule can cover method parameters and return types of aggregates (`methods().that()...`), once the fields are clean.
