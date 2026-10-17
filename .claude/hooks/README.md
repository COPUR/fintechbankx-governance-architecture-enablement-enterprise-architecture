# Domain guard hook

`fbx_domain_guard.py` is a Claude Code `PreToolUse` hook. It runs before every `Write`, `Edit` and `MultiEdit`, and denies a change that adds framework or persistence code to a domain package. The model gets the reason and where the code belongs instead, so it corrects itself at write time rather than after CI's ArchUnit rules fail.

This is the "forbidden practices" list of `AGENTS.md` in `enterprise-loan-management-system` turned into a rule the harness enforces, whatever the model or the prompt says.

## What it blocks

The target is a `.java` file under `src/main/java` in a domain package:

- `com/bank/<context>/domain/...` (layout A: loan, payment, customer, risk, compliance)
- `com/bank/shared/kernel/...`
- `com/enterprise/openfinance[/<capability>]/domain/...` (layout B)

A main-source file whose `package` line names one of those packages counts too. Test sources never do.

The change is denied when it adds any of:

- an import from `jakarta.persistence`, `javax.persistence`, `org.springframework`, `org.hibernate`, `com.fasterxml.jackson`, `org.apache.kafka`, `com.mongodb`, `org.bson` or `lombok.extern`;
- a Spring or JPA annotation: `@Autowired`, `@Transactional`, `@Column`, `@Table`, `@GeneratedValue`, `@JoinColumn`, the relationship annotations, `@Embeddable`, `@EmbeddedId`, `@MappedSuperclass`, `@Bean`, `@Configuration`, `@KafkaListener`, `@EventListener`, `@Cacheable`, `@CacheEvict`, `@Slf4j`;
- `@Entity`, `@Service`, `@Component`, `@Repository`, `@Document`, `@Embedded` or `@Id` when the file imports them from one of the packages above. The same names from the shared kernel (`com.bank.shared.kernel.domain.Entity`) or from a DDD marker library are allowed.

## What it lets through

- Anything outside a domain package, and all test code.
- Mentions in comments, Javadoc, strings and text blocks.
- Edits to a file that already has drift (for example `DistributedConsentService` in the payment repos), as long as the edit adds no new framework import or annotation. An edit that removes one is always allowed.
- Unreadable hook input: the hook prints a warning to stderr and allows the call. CI's ArchUnit rules stay the backstop.

The hook judges the whole file after the change: it applies the `Edit` or `MultiEdit` replacements to the current file and compares the framework imports and annotations before and after.

## Turn it on in a service repository

1. Install the files: `scripts/claude/install-claude-assets.sh --project <repo>` copies `fbx_domain_guard.py` and `settings.snippet.json` into `<repo>/.claude/hooks/`, along with the skills and agents.
2. Merge the `hooks` block of `settings.snippet.json` into `<repo>/.claude/settings.json` (create the file if there is none) and commit both.
3. Restart Claude Code, or open `/hooks` to check that the `PreToolUse` entry is listed.

For a user-level install (`--user`), write the command as `python3 "$HOME/.claude/hooks/fbx_domain_guard.py"` in `~/.claude/settings.json` instead.

Python 3.8 or newer is the only requirement.

## Tests

```bash
python3 -m unittest discover -s .claude/hooks -v
```

18 cases: 8 blocked writes and edits (an entity, `@Autowired`, a Spring import split across two `MultiEdit` steps, fully qualified and wildcard-imported annotations, a domain package outside the usual path) and 10 allowed ones (plain domain code, infrastructure, tests, comments and strings, removing a violation, editing a file with drift, non-Java files, shared-kernel `@Entity` and DDD markers, Lombok value objects, bad input).

## Related

- The Money rule is an ArchUnit rule, not a hook: a text check cannot tell an amount from a rate or a ratio. See `docs/architecture/MONEY_ARCHUNIT_RULE_PROPOSAL.md`.
- Per-context modes: the `fbx-context-*` skills in `.claude/skills/`.
