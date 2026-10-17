#!/usr/bin/env python3
"""PreToolUse hook: keep framework and persistence code out of the domain layer.

Claude Code runs this before every Write, Edit and MultiEdit. When the target is a
Java source file in a domain package and the change adds a Spring, JPA, Hibernate,
Jackson, Kafka, Mongo or Lombok-logging import or annotation, the hook denies the
tool call and tells the model why and where the code belongs instead.

Domain packages (the two layouts in fbx-hexagonal-service):
  com/bank/<context>/domain/...                  layout A, multi-module cores
  com/bank/shared/kernel/...                     shared kernel (code only)
  com/enterprise/openfinance[/<capability>]/domain/...   layout B

Only what the change adds is checked. A file that already carries a violation
(known drift, for example DistributedConsentService) can still be edited, and an
edit that removes a violation is always allowed. Comments and string literals are
ignored, so Javadoc that mentions @Service does not trigger the hook.

The hook reads the hook JSON on stdin and writes a deny decision on stdout. It
never blocks on its own failure: unreadable input is reported on stderr and the
call goes ahead, and the ArchUnit rules in CI remain the backstop.
"""
import json
import os
import re
import sys
from collections import Counter

DOMAIN_PATH = re.compile(
    r"/src/main/java/com/(?:bank/(?!shared/)[^/]+/domain|bank/shared/kernel"
    r"|enterprise/openfinance(?:/[^/]+)?/domain)/"
)
DOMAIN_PACKAGE = re.compile(
    r"^\s*package\s+com\.(?:bank\.(?!shared\.)\w+\.domain|bank\.shared\.kernel"
    r"|enterprise\.openfinance(?:\.\w+)?\.domain)\b[\w.]*\s*;",
    re.MULTILINE,
)

FORBIDDEN_PREFIXES = (
    "jakarta.persistence", "javax.persistence", "org.springframework", "org.hibernate",
    "com.fasterxml.jackson", "org.apache.kafka", "com.mongodb", "org.bson", "lombok.extern",
)
IMPORT = re.compile(r"\bimport\s+(static\s+)?([\w.]+?)(\.\*)?\s*;")
ANNOTATION = re.compile(r"@\s*([A-Za-z_][\w.]*)")
# Names that only ever mean Spring, JPA, Kafka or Lombok logging in these repos: flagged
# unless the file imports them from somewhere else.
FRAMEWORK_ONLY = {
    "Autowired", "Transactional", "Column", "Table", "GeneratedValue", "JoinColumn", "OneToOne",
    "OneToMany", "ManyToOne", "ManyToMany", "Embeddable", "EmbeddedId", "MappedSuperclass",
    "Bean", "Configuration", "KafkaListener", "EventListener", "Cacheable", "CacheEvict", "Slf4j",
}
# Names a domain may legitimately define itself (shared-kernel Entity, jMolecules-style
# Service/Repository markers): flagged only when imported from a framework package.
AMBIGUOUS = {"Entity", "Service", "Component", "Repository", "Document", "Embedded", "Id"}

WHERE_INSTEAD = (
    "Keep the domain on the JDK and shared-kernel only. Put JPA entities and Mongo "
    "documents in infrastructure/persistence and map them to the aggregate; put Spring "
    "wiring in infrastructure/config; let the application service own transactions; "
    "declare what the domain needs as a port/out interface and implement it in an adapter. "
    "See the fbx-hexagonal-service skill, section 2."
)


def strip_comments_and_strings(src):
    """Return Java source with comments, string, text-block and char literals blanked."""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
        elif src.startswith('"""', i):
            j = src.find('"""', i + 3)
            i = n if j < 0 else j + 3
            out.append('""')
        elif c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            i = j + 1
            out.append(c + c)
        else:
            out.append(c)
            i += 1
    return "".join(out)


def forbidden(name):
    return name.startswith(FORBIDDEN_PREFIXES)


def violations(src, imports_from=None):
    """Count framework imports and annotations in src.

    Annotation names are resolved against the imports in imports_from (default: src),
    so a fragment can be judged in the context of the whole file.
    """
    code = strip_comments_and_strings(src or "")
    ctx = code if imports_from is None else strip_comments_and_strings(imports_from) + "\n" + code
    named, framework_wildcard = {}, False
    for m in IMPORT.finditer(ctx):
        if m.group(1):
            continue
        fqcn = m.group(2)
        if m.group(3):
            framework_wildcard |= forbidden(fqcn)
        else:
            named[fqcn.rsplit(".", 1)[-1]] = fqcn
    found = Counter()
    for m in IMPORT.finditer(code):
        if forbidden(m.group(2)):
            found["import " + next(p for p in FORBIDDEN_PREFIXES if m.group(2).startswith(p))] += 1
    for m in ANNOTATION.finditer(code):
        ref = m.group(1)
        simple = ref.rsplit(".", 1)[-1]
        if "." in ref:
            bad = forbidden(ref)
        elif simple in named:
            bad = forbidden(named[simple])
        elif simple in FRAMEWORK_ONLY:
            bad = True
        else:
            bad = simple in AMBIGUOUS and framework_wildcard
        if bad:
            found["@" + simple] += 1
    return found


def added(before, after):
    """Violations whose count grows from before to after."""
    return sorted((after - before).keys())


def apply_edits(text, edits):
    """Apply Edit/MultiEdit replacements the way the tool does; None if one does not apply."""
    for e in edits:
        old, new = e.get("old_string") or "", e.get("new_string") or ""
        if not old or old not in text:
            return None
        text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
    return text


def read_file(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def is_domain_file(path, text):
    if not path.endswith(".java"):
        return False
    norm = path.replace("\\", "/")
    if DOMAIN_PATH.search(norm):
        return True
    # Test sources may use Spring and Testcontainers; the package fallback is for main code only.
    in_other_source_set = re.search(r"/src/(?!main/)[^/]+/", norm)
    return not in_other_source_set and bool(DOMAIN_PACKAGE.search(text or ""))


def check(event):
    tool = event.get("tool_name", "")
    tin = event.get("tool_input") or {}
    path = tin.get("file_path") or ""
    if tool == "Write":
        new_text = tin.get("content") or ""
        if not is_domain_file(path, new_text):
            return []
        return added(violations(read_file(path)), violations(new_text))
    if tool == "Edit":
        edits = [tin]
    elif tool == "MultiEdit":
        edits = tin.get("edits") or []
    else:
        return []
    current = read_file(path)
    if not is_domain_file(path, current):
        return []
    result = apply_edits(current, edits)
    if result is not None:
        return added(violations(current), violations(result))
    # The edit will not apply as given; judge the fragments against the file's imports.
    olds = "\n".join(e.get("old_string") or "" for e in edits)
    news = "\n".join(e.get("new_string") or "" for e in edits)
    return added(violations(olds, current), violations(news, current))


def main():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError) as exc:
        print(f"fbx_domain_guard: could not read hook input ({exc}); not checking", file=sys.stderr)
        return 0
    found = check(event)
    if not found:
        return 0
    path = (event.get("tool_input") or {}).get("file_path", "")
    reason = (
        f"Blocked by the FinTechBankX domain guard: {os.path.basename(path)} is in a domain "
        f"package, and this change adds {', '.join(found)}. The domain layer must not depend "
        f"on Spring, JPA/Hibernate, Jackson, Kafka, Mongo or Lombok logging. {WHERE_INSTEAD}"
    )
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        },
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
