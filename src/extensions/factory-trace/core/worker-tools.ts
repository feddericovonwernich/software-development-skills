import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative } from 'node:path';
import { runProgram } from './cli';
import type { Host } from './host';
import { dispositions, findingMarks, isChecker, roles, rulingStates, verdicts, writerLanes } from './vocabulary';

export function installWorkerTools(host: Host, factory: string, role: unknown, activeDispatch: () => string | undefined,
  submitted?: (path: string, digest: string) => void, readSource?: (path: string) => string) {
  type Source = { path: string; evidence?: string; purpose?: string };
  let packet: { dispatch: string; sources: Map<string, Source> } | undefined;

  function packetSource(id: string) {
    const dispatch = activeDispatch();
    if (!packet || packet.dispatch !== dispatch || dispatch !== process.env.SOFTWARE_FACTORY_DISPATCH) {
      throw new Error('Call factory_assignment_context for this review first');
    }
    const source = packet.sources.get(id);
    if (!source) throw new Error('Unknown source ID for this review');
    return source;
  }
  const reviewer = role === roles.reviewer;
  const fresh = reviewer && process.env.SOFTWARE_FACTORY_REVIEW_MODE === 'fresh';
  const checker = reviewer && isChecker(process.env.SOFTWARE_FACTORY_REVIEW_MODE);
  if (!reviewer && ![...writerLanes, roles.planner].includes(String(role))) throw new Error('Invalid worker role');
  const z = host.zod;
  const file = z.string().min(1).regex(/^[^-]/);
  const refs = z.array(file.refine(path => !path.startsWith('/') && !path.split('/').includes('..'),
    'Expected a relative evidence reference'));
  const submission = {
    body: z.string().min(1).describe('Markdown text, not a file path'),
    evidence_files: z.array(file).min(1).optional(),
    evidence_content: z.string().regex(/\S/).optional().describe('Authored Markdown or text, e.g. the staged plan. Not execution proof.'),
    evidence_refs: refs.min(1).optional(),
  };

  // What a checked round reads apart from the prose (ADR-051); the CLI checks it and says which entry is wrong.
  const text = z.string().regex(/\S/);
  const findings = z.array(z.object({ id: text, mark: z.enum(findingMarks), title: text, why: text, places: z.string(),
    data_risk: z.boolean() }).strict()).optional()
    .describe('Every problem you found, once, with your own ids (F1, F2). Only in a round whose dispatch asks for findings.');
  const items = z.array(z.object({ id: text, state: z.enum(rulingStates), title: text, why: text, places: z.string(), fix: z.string(),
    from: z.array(text), data_risk: z.boolean(),
    untestable: z.boolean().optional().describe('Only for a gap that no test can show'), rule: z.string().optional(), steps: z.string().optional(),
    expected: z.string().optional(), actual: z.string().optional(), impact: z.string().optional(),
    serious: z.boolean().optional().describe('Only when your assignment asks for issues') }).strict());
  const issues = z.array(z.object({ title: text, items: z.array(text).min(1), what: text, steps: z.string().optional(),
    expected: z.string().optional(), actual: z.string().optional(), impact: text, done_when: text }).strict()).optional()
    .describe('Only when your assignment asks for issues: one entry for each issue to write.');

  async function run(cwd: string, signal: AbortSignal | undefined, action: string, args: string[], body?: string, content?: string,
    listed: Record<string, unknown[] | undefined> = {}) {
    const dispatch = activeDispatch();
    if (!dispatch || dispatch !== process.env.SOFTWARE_FACTORY_DISPATCH) throw new Error('No active pinned worker dispatch');
    const dir = body === undefined && content === undefined ? undefined : mkdtempSync(join(tmpdir(), 'factory-body-'));
    try {
      for (const [flag, entries] of Object.entries(listed)) {
        if (!dir || !entries) continue;
        const path = join(dir, `${flag.slice(2)}.json`);
        writeFileSync(path, JSON.stringify(entries), { mode: 0o600 });
        args.push(flag, path);
      }
      if (dir && content !== undefined) {
        const path = join(dir, 'evidence.md');
        writeFileSync(path, content, { mode: 0o600 });
        args.push('--authored-evidence', path);
      }
      if (dir && body !== undefined) {
        const path = join(dir, 'body.md');
        writeFileSync(path, body, { mode: 0o600 });
        args.push('--body', path);
      }
      const published = action === 'verdict' || action === 'ruling';
      const group = published ? 'artifact' : 'assignment';
      // Bun otherwise inherits the host's startup dispatch even on a resumed review.
      const { stdout, stderr, code } = await runProgram(factory, ['--root', cwd, group, action, dispatch, ...args],
        { cwd, signal, env: { ...process.env } });
      const response = code === 0 && JSON.parse(stdout);
      if (response.ok !== true) throw new Error(stderr.trim() || stdout.trim() || `Factory ${action} failed`);
      if (action === 'context' && typeof response.data?.sheet === 'string') {
        // A producer reads its task sheet; the record it was rendered from stays in the dispatch file (ADR-050).
        return { content: [{ type: 'text' as const, text: response.data.sheet }] };
      }
      if (action === 'context' && response.data && typeof response.data === 'object' && !Array.isArray(response.data)) {
        // OMP clips wide lines, so one compact line hides everything after its first 768 bytes. Print one field
        // per line, led by what the worker acts on: its review source handles, or the paths it may write and retain.
        const { scratch_dir, evidence_dir, outcome } = response.data;
        response.data = { scratch_dir, evidence_dir, outcome, ...response.data };
        if (readSource && Array.isArray(response.data.review_sources)) {
          const sources = new Map<string, Source>();
          const review_sources = response.data.review_sources;
          for (const [index, item] of review_sources.entries()) {
            item.id = `S${index + 1}`;
            const evidence = item.kind === 'current_evidence' ? relative(response.data.delivery_root, item.path) : undefined;
            sources.set(item.id, { path: item.path, evidence, purpose: item.purpose });
            review_sources[index] = { id: item.id, kind: item.kind, purpose: item.purpose, ...item };
          }
          packet = { dispatch, sources };
          response.data = { review_sources, ...response.data };
        }
        return { content: [{ type: 'text' as const, text: JSON.stringify(response, null, 2) }] };
      }
      if (action === 'complete' || action === 'block' || published) {
        submitted?.(response.data.outcome, response.data.sha256);
      }
      return { content: [{ type: 'text' as const, text: stdout.trim() }] };
    } finally {
      if (dir) rmSync(dir, { recursive: true, force: true });
    }
  }

  host.registerTool({
    name: 'factory_assignment_context', label: 'Read assignment context',
    description: 'Read the current assignment, constraints and publication context.', parameters: z.object({}).strict(),
    execute: (_params, ctx) => run(ctx.cwd, ctx.signal, 'context', []),
  });
  if (reviewer && readSource) host.registerTool({
    name: 'factory_review_source', label: 'Read verified review source',
    description: 'Pass {"source":"S1"} using an ID from factory_assignment_context review_sources. Returns UTF-8 text, not a .data object.',
    parameters: z.object({ source: z.string().regex(/^S[1-9]\d*$/) }).strict(),
    async execute({ source }) {
      const item = packetSource(source);
      const original = readSource(item.path);
      const text = item.purpose ? `[${source} | ${item.purpose}]\n${original}` : original;
      return { content: [{ type: 'text' as const, text }] };
    },
  });
  if (!fresh && !checker) host.registerTool({
    name: 'factory_capture_evidence', label: 'Capture assignment evidence',
    description: 'Retain an existing file (evidence), such as a check\'s output file, or authored text (content, never execution proof) for this assignment and return its reference.',
    parameters: z.object({ evidence: file.optional(), content: z.string().regex(/\S/).optional() }).strict()
      .refine(p => Boolean(p.evidence) !== Boolean(p.content), 'Supply exactly one file path or text content'),
    execute: (params, ctx) =>
      run(ctx.cwd, ctx.signal, 'capture', params.evidence ? ['--evidence', params.evidence] : [], undefined, params.content),
  });

  function evidence(params: { evidence_files?: string[]; evidence_refs?: string[]; evidence_content?: string; evidence_not_applicable?: string }) {
    const { evidence_files: files, evidence_refs: refs, evidence_not_applicable: reason } = params;
    if ((files && refs) || (reason && (files || refs || params.evidence_content))) throw new Error('Choose only one evidence source');
    if (reason) return ['--evidence-not-applicable', reason];
    const flag = refs ? '--evidence-ref' : reviewer ? '--evidence-file' : '--evidence';
    return (refs ?? files ?? []).flatMap(path => {
      if (!reviewer || !refs || !/^S[1-9]\d*$/.test(path)) return [flag, path];
      const evidence = packetSource(path).evidence;
      if (!evidence) throw new Error('Cite only current_evidence IDs');
      return [flag, evidence];
    });
  }
  const verdict = z.enum(verdicts);
  if (checker) {
    host.registerTool({
      name: 'factory_submit_ruling', label: 'Submit ruling',
      description: 'Give every claim your assignment lists one state, in items. from names the findings an item decides, as your assignment writes them. Restate an open item under its own id. body is a short summary.',
      parameters: z.object({ body: submission.body, items, issues }).strict(),
      execute: (params, ctx) => run(ctx.cwd, ctx.signal, 'ruling', [], params.body, undefined,
        { '--items': params.items, '--issues': params.issues }),
    });
  } else if (fresh) {
    host.registerTool({
      name: 'factory_submit_verdict', label: 'Submit review verdict',
      description: 'Cite current_evidence IDs in evidence_refs. Use [] for a blocker without evidence, or for an architecture or test plan exception explained in evidence_not_applicable. Otherwise set that field to an empty string.',
      parameters: z.object({ body: submission.body, verdict, evidence_refs: refs, evidence_not_applicable: z.string(), findings }).strict(),
      execute: (params, ctx) => {
        const args = evidence({ evidence_refs: params.evidence_refs.length ? params.evidence_refs : undefined,
          evidence_not_applicable: params.evidence_not_applicable });
        return run(ctx.cwd, ctx.signal, 'verdict', ['--verdict', params.verdict, ...args], params.body, undefined,
          { '--findings': params.findings });
      },
    });
  } else if (reviewer) {
    host.registerTool({
      name: 'factory_submit_verdict', label: 'Submit review verdict',
      description: 'Cite current_evidence IDs in evidence_refs. Omit unused fields. For architecture or a test plan without applicable evidence, give evidence_not_applicable instead. Put new findings in body, unless your assignment asks for findings: then put every problem there, and only the coverage list and what you checked in body.',
      parameters: z.object({ ...submission, verdict,
        evidence_not_applicable: z.string().min(1).optional(), findings }).strict(),
      execute: (params, ctx) => run(ctx.cwd, ctx.signal, 'verdict', ['--verdict', params.verdict, ...evidence(params)], params.body, params.evidence_content,
        { '--findings': params.findings }),
    });
  } else {
    host.registerTool({
      name: 'factory_submit_outcome', label: 'Submit assignment outcome',
      description: 'For checkpoints retain fresh execution output from scratch_dir, separate from supporting source. When the assignment binds a check, only a run through factory_run_check proves it; the factory attaches that run. Keep working on continuation_required. PARTIAL needs verified changes and a specific handoff; NO_PROGRESS needs diagnostic evidence. Use factory_report_blocker for safety stops.',
      parameters: z.object({ ...submission, disposition: z.enum(dispositions.outcome).optional(),
        handoff: z.object({ category: z.enum(['dependency_repair', 'resource_limit', 'authorized_pause']),
          reason: text }).strict().optional(),
        gap_reasons: z.record(z.string(), text).optional()
          .describe('Only when your assignment names gaps: the reason of each gap you left as it is, by its id.'),
      }).strict().refine(p => !p.handoff || p.disposition === dispositions.handoff, `Handoff requires ${dispositions.handoff}`),
      execute(params, ctx) {
        const args = evidence(params);
        if (params.handoff) args.unshift('--handoff', JSON.stringify(params.handoff));
        if (!params.disposition || params.disposition === dispositions.complete) {
          if (!args.length && !params.evidence_content) throw new Error('Completion requires evidence');
          if (params.gap_reasons) args.unshift('--gap-reasons', JSON.stringify(params.gap_reasons));
          return run(ctx.cwd, ctx.signal, 'complete', args, params.body, params.evidence_content);
        }
        return run(ctx.cwd, ctx.signal, 'block', ['--disposition', params.disposition, ...args], params.body, params.evidence_content);
      },
    });
    host.registerTool({
      name: 'factory_run_check', label: 'Run the bound check',
      description: 'Run the check this assignment binds, as the factory observes it, and get its result and retained output. Takes no input. It may run as long as the check allows.',
      parameters: z.object({}).strict(),
      // The check's own timeout bounds the run, so no default call timeout applies.
      execute: (_params, ctx) => run(ctx.cwd, ctx.signal ?? new AbortController().signal, 'run-check', []),
    });
    host.registerTool({
      name: 'factory_report_blocker', label: 'Report assignment impediment',
      description: 'Stop safely. Describe the blocked operation, observation, impact and resolution; cite retained evidence where possible. Absence of the assigned deliverable is not a prerequisite failure.',
      parameters: z.object({ ...submission, impediment: z.object({
        category: z.enum(['missing_input', 'invalid_input', 'environment', 'dependency', 'access', 'authorization',
          'uncertain_effects', 'conflicting_requirements', 'capability', 'unknown', 'missing_deliverable']),
        operation: text, observation: text, impact: text, resolution: text,
      }).strict().optional() }).strict(),
      execute(params, ctx) {
        const args = evidence(params);
        if (params.impediment) args.unshift('--impediment', JSON.stringify(params.impediment));
        return run(ctx.cwd, ctx.signal, 'block', args, params.body, params.evidence_content);
      },
    });
  }
}
