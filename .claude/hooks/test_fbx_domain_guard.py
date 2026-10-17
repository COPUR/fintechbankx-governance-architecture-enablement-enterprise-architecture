"""Tests for fbx_domain_guard.py. Run: python3 -m unittest discover -s .claude/hooks -v"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fbx_domain_guard.py")

LOAN_DOMAIN = "/repo/loan-domain/src/main/java/com/bank/loan/domain/Loan.java"
OF_DOMAIN = "/repo/src/main/java/com/enterprise/openfinance/bulkpayments/domain/model/BulkFile.java"
KERNEL = "/repo/shared-kernel/src/main/java/com/bank/shared/kernel/domain/Money.java"
INFRA = "/repo/loan-infrastructure/src/main/java/com/bank/loan/infrastructure/persistence/LoanEntity.java"
DOMAIN_TEST = "/repo/loan-domain/src/test/java/com/bank/loan/domain/LoanTest.java"

PLAIN = "package com.bank.loan.domain;\n\npublic final class Loan {\n}\n"
WITH_ENTITY = (
    "package com.bank.loan.domain;\n\nimport jakarta.persistence.Entity;\n\n"
    "@Entity\npublic class Loan {\n}\n"
)


def run(event):
    proc = subprocess.run(
        [sys.executable, HOOK], input=json.dumps(event), capture_output=True, text=True, check=True
    )
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def write(path, content):
    return {"tool_name": "Write", "tool_input": {"file_path": path, "content": content}}


def edit(path, old, new):
    return {"tool_name": "Edit", "tool_input": {"file_path": path, "old_string": old, "new_string": new}}


class Blocked(unittest.TestCase):
    def assertDenied(self, event, *names):
        out = run(event)
        self.assertIsNotNone(out, "expected a deny decision")
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["permissionDecision"], "deny")
        for name in names:
            self.assertIn(name, hso["permissionDecisionReason"])

    def test_write_entity_into_loan_domain(self):
        self.assertDenied(write(LOAN_DOMAIN, WITH_ENTITY), "@Entity", "import jakarta.persistence")

    def test_edit_adds_autowired_in_openfinance_domain(self):
        self.assertDenied(
            edit(OF_DOMAIN, "private final Clock clock;", "@Autowired\n    private Clock clock;"), "@Autowired"
        )

    def test_multiedit_adds_spring_service_in_shared_kernel(self):
        event = {
            "tool_name": "MultiEdit",
            "tool_input": {
                "file_path": KERNEL,
                "edits": [
                    {"old_string": "package com.bank.shared.kernel.domain;",
                     "new_string": "package com.bank.shared.kernel.domain;\nimport org.springframework.stereotype.Service;"},
                    {"old_string": "public final class Money", "new_string": "@Service\npublic final class Money"},
                ],
            },
        }
        self.assertDenied(event, "@Service", "import org.springframework")

    def test_fully_qualified_annotations(self):
        src = PLAIN.replace("public", "@jakarta.persistence.Table(name = \"x\")\n@org.springframework.stereotype.Component\npublic")
        self.assertDenied(write(LOAN_DOMAIN, src), "@Table", "@Component")

    def test_transactional_and_column(self):
        self.assertDenied(
            edit(LOAN_DOMAIN, "}", "    @Column(name = \"amount\") private Money amount;\n    @Transactional void pay() {}\n}"),
            "@Column", "@Transactional",
        )

    def test_bare_framework_only_annotation_without_import(self):
        self.assertDenied(write(LOAN_DOMAIN, PLAIN.replace("public", "@Transactional\npublic")), "@Transactional")

    def test_wildcard_framework_import(self):
        src = PLAIN.replace("public", "import org.springframework.stereotype.*;\n@Component\npublic")
        self.assertDenied(write(LOAN_DOMAIN, src), "@Component", "import org.springframework")

    def test_package_declaration_marks_domain_outside_usual_path(self):
        src = WITH_ENTITY
        self.assertDenied(write("/elsewhere/src/main/java/Odd.java", src), "@Entity")


class Allowed(unittest.TestCase):
    def assertAllowed(self, event):
        self.assertIsNone(run(event))

    def test_plain_domain_class(self):
        self.assertAllowed(write(LOAN_DOMAIN, PLAIN))

    def test_entity_in_infrastructure(self):
        self.assertAllowed(write(INFRA, WITH_ENTITY.replace("loan.domain", "loan.infrastructure.persistence")))

    def test_spring_in_domain_tests(self):
        self.assertAllowed(write(DOMAIN_TEST, WITH_ENTITY))

    def test_mentions_in_comments_and_strings(self):
        src = PLAIN.replace(
            "public final class Loan {\n",
            "/** Not an @Entity; mapping lives in LoanEntity. */\n"
            "public final class Loan {\n"
            "    // never add @Autowired here\n"
            "    static final String NOTE = \"@Service is forbidden\";\n"
            "    static final String BLOCK = \"\"\"\n        @Transactional\n        \"\"\";\n",
        )
        self.assertAllowed(write(LOAN_DOMAIN, src))

    def test_edit_that_removes_a_violation(self):
        self.assertAllowed(edit(LOAN_DOMAIN, "@Entity\npublic class Loan", "public class Loan"))

    def test_edit_elsewhere_in_a_file_with_existing_drift(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "src/main/java/com/enterprise/openfinance/domain/service/Drift.java")
            os.makedirs(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("package com.enterprise.openfinance.domain.service;\n"
                         "import org.springframework.cache.annotation.CacheEvict;\n"
                         "public class Drift {\n    @CacheEvict void a() {}\n    int b() { return 1; }\n}\n")
            self.assertAllowed(edit(path, "return 1;", "return 2;"))
            # rewriting the whole file keeps the existing drift but adds nothing new
            with open(path, encoding="utf-8") as fh:
                self.assertAllowed(write(path, fh.read().replace("return 1;", "return 2;")))
            # adding a second framework annotation to the drifting file is still blocked
            self.assertIsNotNone(run(edit(path, "int b()", "@CacheEvict int b()")))

    def test_non_java_and_other_tools(self):
        self.assertAllowed(write("/repo/loan-domain/src/main/java/com/bank/loan/domain/README.md", "@Entity"))
        self.assertAllowed({"tool_name": "Bash", "tool_input": {"command": "echo @Entity"}})

    def test_lombok_value_objects_and_java_imports(self):
        src = ("package com.bank.loan.domain;\nimport java.math.BigDecimal;\nimport lombok.Builder;\n"
               "@Builder\npublic final class PaymentResult {}\n")
        self.assertAllowed(write(LOAN_DOMAIN, src))

    def test_domain_owned_annotations_with_the_same_names(self):
        # shared-kernel Entity (Participant in the payment repos) and jMolecules-style markers
        src = ("package com.enterprise.openfinance.domain.model.participant;\n"
               "import com.bank.shared.kernel.domain.Entity;\n"
               "import org.jmolecules.ddd.annotation.Service;\n"
               "@Entity\n@Service\npublic class Participant {}\n")
        self.assertAllowed(write(OF_DOMAIN, src))

    def test_bad_input_fails_open(self):
        proc = subprocess.run([sys.executable, HOOK], input="not json", capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")
        self.assertIn("not checking", proc.stderr)


if __name__ == "__main__":
    unittest.main()
