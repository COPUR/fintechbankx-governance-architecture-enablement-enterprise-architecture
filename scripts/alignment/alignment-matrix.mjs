#!/usr/bin/env node
// Validates docs/alignment/monolith-to-repo-alignment.csv and renders it into
// docs/alignment/MONOLITH_TO_REPO_ALIGNMENT_MATRIX.md.
//
//   node scripts/alignment/alignment-matrix.mjs            validate and rewrite the Markdown
//   node scripts/alignment/alignment-matrix.mjs --check    validate and fail if the Markdown is stale (CI)
//   node scripts/alignment/alignment-matrix.mjs --coverage <monolith-checkout>
//                                                          also fail when a monolith top-level folder or
//                                                          Gradle module is not named in any row
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const CSV = path.join(ROOT, 'docs/alignment/monolith-to-repo-alignment.csv');
const MD = path.join(ROOT, 'docs/alignment/MONOLITH_TO_REPO_ALIGNMENT_MATRIX.md');
const BEGIN = '<!-- alignment-matrix:begin (generated from monolith-to-repo-alignment.csv, do not edit) -->';
const END = '<!-- alignment-matrix:end -->';

export const REPOS = {
  governance: [
    'fintechbankx-governance-architecture-enablement-enterprise-architecture',
    'fintechbankx-governance-architecture-enablement-adr-runbooks',
    'fintechbankx-governance-api-contracts-openapi-catalog',
    'fintechbankx-governance-api-contracts-asyncapi-catalog',
    'fintechbankx-governance-api-contracts-schema-registry',
  ],
  platform: [
    'fintechbankx-platform-identity-iam-keycloak-ldap',
    'fintechbankx-platform-mesh-security-service-mesh',
    'fintechbankx-platform-event-streaming-kafka',
    'fintechbankx-platform-observability-sre-operations',
    'fintechbankx-platform-delivery-iac-cicd-templates',
    'fintechbankx-platform-delivery-iac-terraform-modules',
  ],
  'lending-payments': [
    'fintechbankx-lendingpayments-loan-lifecycle-core',
    'fintechbankx-lendingpayments-payment-orchestration-initiation-settlement',
    'fintechbankx-lendingpayments-payment-orchestration-recurring-mandates',
    'fintechbankx-lendingpayments-payment-orchestration-bulk-orchestration',
    'fintechbankx-lendingpayments-payment-orchestration-request-to-pay',
  ],
  'customer-risk-compliance': [
    'fintechbankx-customer-profile-kyc-core',
    'fintechbankx-riskcompliance-risk-decisioning-core',
    'fintechbankx-riskcompliance-compliance-evidence-core',
  ],
  'open-finance': [
    'fintechbankx-openfinance-consent-auth-service',
    'fintechbankx-openfinance-retail-data-personal-financial',
    'fintechbankx-openfinance-corporate-data-business-financial',
    'fintechbankx-openfinance-payee-metadata-payee-verification',
    'fintechbankx-openfinance-payee-metadata-banking-metadata',
    'fintechbankx-openfinance-open-data-products-catalog',
    'fintechbankx-openfinance-open-data-atm-directory',
  ],
};
const ALL_REPOS = Object.values(REPOS).flat();
const MONOLITH = 'enterprise-loan-management-system';
const PILLARS = [...Object.keys(REPOS), 'unhomed'];
const KINDS = ['code', 'data', 'api', 'event', 'infra', 'docs'];
const STATUSES = {
  filled: 'On the target repo main branch',
  'in-progress': 'Open pull request in the target repo',
  partial: 'Some of it is on main; named gaps remain',
  'not-started': 'Target agreed, nothing moved yet',
  'needs-decision': 'Owner proposed; the user or Architecture Board decides',
  'no-owner': 'No target repo',
  'proposed-new-repo': 'Needs a repository that does not exist yet',
  retire: 'Not migrated on purpose',
};
const COLUMNS = ['id', 'pillar', 'monolith_source', 'capability', 'target_repo', 'kind', 'status', 'evidence', 'parity', 'notes'];
// Latest regression-parity result for the row (ADR-029): '<date> <run>: <n> match, <n> intentional, <n> regression'.
// '<date> <run>-<sha7>: ...' -- the label ends in the short sha of the service revision that was tested.
// The scope ends the label: 'response-only' while domain events are not compared (ADR-029 2.3), 'full' once they are.
export const PARITY_RE = /^\d{4}-\d{2}-\d{2} [a-z0-9-]+-[0-9a-f]{7,40}: (\d+) match, (\d+) intentional, (\d+) regression; (response-only|full)$/;

export function parseCsv(text) {
  const rows = [];
  let row = [], field = '', quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ',') { row.push(field); field = ''; }
    else if (c === '\n') { row.push(field); rows.push(row); row = []; field = ''; }
    else if (c !== '\r') field += c;
  }
  if (field !== '' || row.length) { row.push(field); rows.push(row); }
  return rows.filter((r) => r.some((f) => f.trim() !== ''));
}

export function validate(rows) {
  const errors = [];
  const [header, ...body] = rows;
  if (header.join(',') !== COLUMNS.join(',')) errors.push(`header must be: ${COLUMNS.join(',')}`);
  const seen = new Set();
  const records = body.map((r, i) => {
    const line = i + 2;
    if (r.length !== COLUMNS.length) errors.push(`line ${line}: expected ${COLUMNS.length} fields, got ${r.length}`);
    const rec = Object.fromEntries(COLUMNS.map((c, j) => [c, (r[j] ?? '').trim()]));
    const at = `line ${line} (${rec.id})`;
    if (!/^[A-Z]{2}-\d{2}$/.test(rec.id)) errors.push(`${at}: id must look like LP-01`);
    if (seen.has(rec.id)) errors.push(`${at}: duplicate id`);
    seen.add(rec.id);
    if (!PILLARS.includes(rec.pillar)) errors.push(`${at}: pillar must be one of ${PILLARS.join(', ')}`);
    if (!KINDS.includes(rec.kind)) errors.push(`${at}: kind must be one of ${KINDS.join(', ')}`);
    if (!(rec.status in STATUSES)) errors.push(`${at}: status must be one of ${Object.keys(STATUSES).join(', ')}`);
    if (!rec.monolith_source || !rec.capability) errors.push(`${at}: monolith_source and capability are required`);
    const t = rec.target_repo;
    if (t.startsWith('proposed:')) {
      if (!/^proposed:fintechbankx-[a-z0-9]+(-[a-z0-9]+)+$/.test(t)) errors.push(`${at}: proposed repo must follow fintechbankx-<domain>-<capability>`);
      if (ALL_REPOS.includes(t.slice(9))) errors.push(`${at}: ${t.slice(9)} already exists; drop the proposed: prefix`);
      if (rec.status !== 'proposed-new-repo') errors.push(`${at}: a proposed: target needs status proposed-new-repo`);
    } else if (t === '-') {
      if (!['no-owner', 'retire', 'needs-decision', 'partial'].includes(rec.status)) errors.push(`${at}: target '-' only fits no-owner, retire, needs-decision or partial`);
    } else if (!ALL_REPOS.includes(t) && t !== MONOLITH) {
      errors.push(`${at}: unknown target repo ${t}`);
    } else if (rec.status === 'proposed-new-repo') {
      errors.push(`${at}: status proposed-new-repo needs a proposed: target`);
    }
    if (rec.evidence && !/^https:\/\/github\.com\/COPUR\/[A-Za-z0-9._-]+\/pull\/\d+$/.test(rec.evidence)) {
      errors.push(`${at}: evidence must be a COPUR pull request URL`);
    }
    if (rec.parity && !PARITY_RE.test(rec.parity)) errors.push(`${at}: parity must look like '2026-10-08 loan-c9de96c: 5 match, 8 intentional, 0 regression; response-only' (run label ending in the tested short sha; scope response-only or full)`);
    if (rec.status === 'in-progress' && !rec.evidence) errors.push(`${at}: in-progress needs a pull request in evidence`);
    if (rec.evidence && t !== '-' && !t.startsWith('proposed:') && !rec.evidence.includes(`/COPUR/${t}/pull/`)) {
      errors.push(`${at}: evidence PR is not in the target repo ${t}`);
    }
    return rec;
  });
  // The 26 domains of the architecture guardrails (docs/architecture/guardrails/FINTECHBANKX_SERVICE_GUARDRAILS.md):
  // every one of them must receive at least one row, so a domain cannot silently drop out of the mapping.
  if (ALL_REPOS.length !== 26) errors.push(`REPOS lists ${ALL_REPOS.length} repositories; the guardrails define 26`);
  for (const repo of ALL_REPOS) {
    if (!records.some((r) => r.target_repo === repo)) errors.push(`${repo}: no row maps a monolith source onto this domain`);
  }
  return { records, errors };
}

const repoLink = (r) => (r === '-' ? '-' : r.startsWith('proposed:') ? `*${r.slice(9)}* (proposed)` : `[${r.replace(/^fintechbankx-/, '')}](https://github.com/COPUR/${r})`);
const prLink = (e) => (e ? `[#${e.split('/').pop()}](${e})` : '');
const esc = (s) => s.replace(/\|/g, '\\|').replace(/; /g, ', ');

export function render(records) {
  const out = [];
  const count = (f) => records.filter(f).length;
  out.push('### Status summary', '', '| Status | Meaning | Rows |', '|---|---|---:|');
  for (const [s, meaning] of Object.entries(STATUSES)) out.push(`| \`${s}\` | ${meaning} | ${count((r) => r.status === s)} |`);
  out.push(`| **total** | | **${records.length}** |`, '');

  out.push('### Coverage per repository', '', 'Every one of the 26 fintechbankx repositories and the rows it receives from the monolith.', '');
  out.push('| Pillar | Repository | Rows | Status of its rows |', '|---|---|---:|---|');
  for (const [pillar, repos] of Object.entries(REPOS)) {
    for (const repo of repos) {
      const mine = records.filter((r) => r.target_repo === repo);
      const by = Object.keys(STATUSES).map((s) => [s, mine.filter((r) => r.status === s).length]).filter(([, n]) => n).map(([s, n]) => `${s} ${n}`).join(', ');
      out.push(`| ${pillar} | ${repoLink(repo)} | ${mine.length} | ${by || 'nothing sourced from the monolith yet'} |`);
    }
  }
  out.push('');

  const proposed = records.filter((r) => r.status === 'proposed-new-repo');
  out.push('### Proposed new repositories', '', 'Agent sessions cannot create repositories. Each row needs the user (Architecture Board) to approve the name and create the repo.', '');
  out.push('| Row | Proposed repository | Capability | Monolith source |', '|---|---|---|---|');
  for (const r of proposed) out.push(`| ${r.id} | \`${r.target_repo.slice(9)}\` | ${esc(r.capability)} | ${esc(r.monolith_source)} |`);
  out.push('');

  const decisions = records.filter((r) => ['needs-decision', 'no-owner'].includes(r.status));
  out.push('### Waiting on a decision', '', '| Row | Capability | Proposed owner | Notes |', '|---|---|---|---|');
  for (const r of decisions) out.push(`| ${r.id} | ${esc(r.capability)} | ${repoLink(r.target_repo)} | ${esc(r.notes)} |`);
  out.push('');

  const tested = records.filter((r) => r.parity);
  out.push('### Regression parity with the monolith', '', 'Latest parity run per row (ADR-029). A row with regressions cannot be cut over. A row without regressions is not yet cut-over evidence: every run so far is response-only (domain events are not compared, ADR-029 decision 2.3), and only a run with `PARITY_CUTOVER=true` rejects accepted differences whose rule is not approved. Precondition 9 of the cut-over runbook holds only for a `full` run made with `PARITY_CUTOVER=true`. Scenarios are keyed by row id in the regression suite (enterprise-loan-management-system `regression-parity/`).', '');
  out.push('| Row | Capability | Target repo | Match | Intentional | Regression | Scope | Run |', '|---|---|---|---:|---:|---:|---|---|');
  for (const r of tested) {
    const [, m, i, g, scope] = r.parity.match(PARITY_RE);
    out.push(`| ${r.id} | ${esc(r.capability)} | ${repoLink(r.target_repo)} | ${m} | ${i} | ${g === '0' ? '0' : `**${g}**`} | ${scope} | ${r.parity.split(':')[0]} |`);
  }
  if (!tested.length) out.push('| - | no parity run recorded yet | | | | | | |');
  out.push('');

  out.push('### Full matrix', '');
  for (const pillar of PILLARS) {
    const rows = records.filter((r) => r.pillar === pillar);
    if (!rows.length) continue;
    out.push(`#### ${pillar}`, '', '| Row | Monolith source | Capability | Target repo | Kind | Status | PR | Notes |', '|---|---|---|---|---|---|---|---|');
    for (const r of rows) {
      out.push(`| ${r.id} | ${esc(r.monolith_source)} | ${esc(r.capability)} | ${repoLink(r.target_repo)} | ${r.kind} | \`${r.status}\` | ${prLink(r.evidence)} | ${esc(r.notes)} |`);
    }
    out.push('');
  }
  return out.join('\n');
}

function coverage(records, monolith) {
  const sources = records.map((r) => r.monolith_source).join(' ');
  const missing = [];
  const skip = new Set(['.git', '.github', '.gradle', 'build', 'node_modules', 'gradle', 'docs', 'src', 'config', '.idea', 'scripts']);
  for (const e of fs.readdirSync(monolith, { withFileTypes: true })) {
    if (!e.isDirectory() || e.name.startsWith('.') || skip.has(e.name)) continue;
    if (!sources.includes(e.name)) missing.push(`folder ${e.name}/`);
  }
  const settings = fs.readFileSync(path.join(monolith, 'settings.gradle'), 'utf8');
  for (const m of settings.matchAll(/^\s*include\s+'([^']+)'/gm)) {
    const top = m[1].split(':')[0];
    if (!sources.includes(top)) missing.push(`gradle module ${m[1]}`);
  }
  // Contract files: each file under api/ and contracts/ is named in a row, or matched by a glob in one (GV-03).
  const globs = [...sources.matchAll(/[\w./-]*\*[\w./*-]*/g)].map((m) => new RegExp(`^${m[0].replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '[^/]*')}$`));
  const walk = (d) => (fs.existsSync(path.join(monolith, d))
    ? fs.readdirSync(path.join(monolith, d), { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(`${d}/${e.name}`) : [`${d}/${e.name}`]))
    : []);
  for (const f of [...walk('api'), ...walk('contracts')]) {
    if (!sources.includes(f) && !globs.some((g) => g.test(f))) missing.push(`contract file ${f}`);
  }
  const mig = path.join(monolith, 'src/main/resources/db/migration');
  for (const f of fs.readdirSync(mig).filter((f) => /^V\d+__/.test(f))) {
    const v = f.split('__')[0];
    if (!new RegExp(`\\b${v}\\b`).test(sources)) missing.push(`migration ${f}`);
  }
  return missing;
}

const args = process.argv.slice(2);
if (import.meta.url === `file://${process.argv[1]}` || process.argv[1]?.endsWith('alignment-matrix.mjs')) {
  const { records, errors } = validate(parseCsv(fs.readFileSync(CSV, 'utf8')));
  if (errors.length) {
    console.error(`alignment matrix: ${errors.length} problem(s)\n- ${errors.join('\n- ')}`);
    process.exit(1);
  }
  const ci = args.indexOf('--coverage');
  if (ci >= 0) {
    const missing = coverage(records, args[ci + 1]);
    if (missing.length) {
      console.error(`monolith items with no matrix row:\n- ${missing.join('\n- ')}`);
      process.exit(1);
    }
    console.log('coverage: every monolith top-level folder, Gradle module, root migration and contract file has a row');
  }
  const md = fs.readFileSync(MD, 'utf8');
  const start = md.indexOf(BEGIN), end = md.indexOf(END);
  if (start < 0 || end < 0) { console.error(`${MD} is missing the generated-section markers`); process.exit(1); }
  const next = `${md.slice(0, start + BEGIN.length)}\n\n${render(records)}\n${md.slice(end)}`;
  if (args.includes('--check')) {
    if (next !== md) { console.error('MONOLITH_TO_REPO_ALIGNMENT_MATRIX.md is stale: run node scripts/alignment/alignment-matrix.mjs'); process.exit(1); }
    console.log(`alignment matrix OK: ${records.length} rows, Markdown up to date`);
  } else {
    fs.writeFileSync(MD, next);
    console.log(`alignment matrix OK: ${records.length} rows, Markdown regenerated`);
  }
}
