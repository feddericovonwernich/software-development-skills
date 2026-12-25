import { afterEach, beforeEach, expect, test } from 'bun:test';
import { createHash } from 'node:crypto';
import { linkSync, mkdtempSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { trace } from '@opentelemetry/api';
import { InMemorySpanExporter, SimpleSpanProcessor, TracerProvider } from '@opentelemetry/sdk-trace';
import { installAccessAudit, type AccessAudit } from './access';
import { ompHost } from '../omp/host';

const sha = (text: string) => createHash('sha256').update(text).digest('hex');
const fresh = { review_mode: 'fresh', assignment_id: 'review-b' };
const grant = (path: string, source_kind = 'current_artifact', allowed = true) =>
  ({ path_ref: sha(path), source_ref: sha('current'), source_kind, allowed });
let root: string, file: string, policy: string;
let audit: AccessAudit;
let guard: (event: { toolName: string; input: object }) => { block: boolean; reason: string } | undefined;
const call = (toolName: string, input = {}) => guard({ toolName, input });
const read = (path: unknown) => call('read', { path });
const priorDispatch = process.env.SOFTWARE_FACTORY_DISPATCH;
const priorMode = process.env.SOFTWARE_FACTORY_REVIEW_MODE;

beforeEach(() => {
  root = realpathSync(mkdtempSync(join(tmpdir(), 'factory-access-')));
  file = join(root, 'artifact');
  policy = join(root, 'policy.json');
  writeFileSync(file, 'current');
  process.env.SOFTWARE_FACTORY_DISPATCH = join(root, 'dispatch');
  process.env.SOFTWARE_FACTORY_REVIEW_MODE = 'fresh';
  audit = installAccessAudit(ompHost({ on(name: string, handler: typeof guard) {
    if (name === 'tool_call') guard = handler;
  } } as never));
});

afterEach(() => {
  if (priorDispatch === undefined) delete process.env.SOFTWARE_FACTORY_DISPATCH;
  else process.env.SOFTWARE_FACTORY_DISPATCH = priorDispatch;
  if (priorMode === undefined) delete process.env.SOFTWARE_FACTORY_REVIEW_MODE;
  else process.env.SOFTWARE_FACTORY_REVIEW_MODE = priorMode;
  rmSync(root, { recursive: true, force: true });
});

function start(sources: object[], version = 'sdlc-v1') {
  writeFileSync(policy, JSON.stringify({ version, sources }));
  audit(fresh, policy);
}

test('native packet reads check current grants, bytes and settlement', () => {
  start([grant(file, 'current_artifact')]);
  expect(call('factory_review_source', { source: 'S1' })).toBeUndefined();
  expect(audit.readSource(file)).toBe('current');
  const linked = join(root, 'link');
  linkSync(file, linked);
  expect(() => audit.readSource(file)).toThrow('Not a current');
  rmSync(linked);
  writeFileSync(file, 'different');
  expect(() => audit.readSource(file)).toThrow('changed');
  writeFileSync(file, 'current');
  start([grant(file, 'current_artifact', false)]);
  expect(() => audit.readSource(file)).toThrow('Not a current');
  start([grant(file, 'prior_verdict')]);
  expect(() => audit.readSource(file)).toThrow('Not a current');
  audit({ review_mode: 'contextual' }, policy);
  expect(() => audit.readSource(file)).toThrow('Not a current');
  audit();
  expect(() => audit.readSource(file)).toThrow('No active');
});

test('the inputs of one lane reach the checker and the continuing reviewer, never a fresh one', () => {
  start([grant(file, 'lane_input')]);
  expect(() => audit.readSource(file)).toThrow('Not a current');
  expect(read(file)?.block).toBe(true);
  for (const review_mode of ['checker', 'contextual']) {
    audit({ ...fresh, review_mode }, policy);
    expect(audit.readSource(file)).toBe('current');
  }
});

test('fresh reads require a positive current grant and matching bytes on every call', () => {
  for (const kind of ['dispatch', 'requirements', 'current_artifact', 'current_evidence', 'lifecycle_policy']) {
    start([grant(file, kind)]);
    expect(read(file)).toBeUndefined();
  }
  writeFileSync(file, 'changed');
  expect(read(file)?.reason).toContain('changed');
  writeFileSync(file, 'current');
  for (const kind of ['prior_verdict', 'review_ledger', 'fix_narrative', 'feedback', 'other', 'unknown']) {
    start([grant(file, kind)]);
    expect(read(file)?.block).toBe(true);
  }
  start([grant(file, 'requirements', false)]);
  expect(read(file)?.block).toBe(true);
});

test('packet reads allow line ranges and raw content but not aliases or shadow files', () => {
  const alias = join(root, 'alias');
  symlinkSync(file, alias);
  const selector = `${file}:raw`;
  start([grant(file)]);
  for (const suffix of [':raw', ':1-2', ':15', ':2-9:raw']) expect(read(file + suffix)).toBeUndefined();
  expect(read(`${root}/outside:1-2:raw`)?.block).toBe(true);
  writeFileSync(selector, 'current');
  writeFileSync(`${file}:1-2`, 'shadow');
  expect(read(`${file}:1-2:raw`)?.block).toBe(true);
  for (const suffix of [':literal', ' ']) {
    writeFileSync(file + suffix, 'current');
    start([grant(file + suffix)]);
    expect(read(file + suffix)?.block).toBe(true);
  }
  const paths = [root, alias, selector, `${root}/./artifact`, `${root}/sub/../artifact`, 'artifact', `file://${file}`];
  start([grant(file), ...paths.map(path => grant(path))]);
  expect(read(file)).toBeUndefined();
  for (const path of [...paths, policy, undefined, [file], 'history://1', `${file}:other`]) expect(read(path)?.block).toBe(true);
  linkSync(file, join(root, 'second-name'));
  expect(read(file)?.block).toBe(true);
});

test('missing, invalid, duplicate, unpinned-version and digest-mismatched policies fail closed', () => {
  expect(call('bash')?.block).toBe(true);
  audit(fresh);
  expect(read(file)?.block).toBe(true);
  writeFileSync(policy, '{');
  audit(fresh, policy);
  expect(read(file)?.block).toBe(true);
  // A bad entry invalidates the whole packet, not just that entry.
  const other = grant(join(root, 'other'));
  for (const invalid of [{ path_ref: 'short' }, { allowed: 'yes' }, { source_kind: 'invented' }, { source_ref: 'short' }]) {
    start([grant(file), { ...other, ...invalid }]);
    expect(read(file)?.block).toBe(true);
  }
  start([grant(file)]);
  const alias = join(root, 'policy-link');
  symlinkSync(policy, alias);
  audit(fresh, alias);
  expect(read(file)?.block).toBe(true);
  start([grant(file), grant(file)]);
  expect(read(file)?.block).toBe(true);
  start([grant(file)], 'sdlc-v2');
  expect(read(file)?.block).toBe(true);
  start([grant(file)]);
  audit(fresh, policy, sha('different'));
  expect(read(file)?.block).toBe(true);
  audit();
  expect(read(file)?.block).toBe(true);
});

test('only scoped native operations survive the tool allowlist, including when a packet is missing', () => {
  audit(fresh);
  expect(call('factory_assignment_context')).toBeUndefined();
  expect(call('factory_submit_verdict', { verdict: 'BLOCKED', body: 'Missing packet' })).toBeUndefined();
  start([grant(file)]);
  expect(call('factory_submit_verdict', { evidence_refs: ['bound.md'] })).toBeUndefined();
  expect(call('factory_submit_verdict', { evidence_files: [file] })?.block).toBe(true);
  expect(call('todo')).toBeUndefined();
  for (const tool of ['bash', 'shell', 'grep', 'glob', 'find', 'write', 'edit', 'eval', 'task', 'agent', 'web_search',
    'factory_capture_evidence', 'factory_submit_outcome', 'unknown_tool']) expect(call(tool)?.block).toBe(true);
});

test('contextual, independent and unstructured fresh reviews remain audit-only', () => {
  for (const review_mode of ['contextual', 'independent', 'fresh']) {
    if (review_mode === 'fresh') delete process.env.SOFTWARE_FACTORY_DISPATCH;
    audit({ review_mode });
    expect(read(file)).toBeUndefined();
    expect(call('bash')).toBeUndefined();
  }
});

test('denials are counted without emitting file names or contents', async () => {
  const exporter = new InMemorySpanExporter();
  const provider = new TracerProvider({ spanProcessors: [new SimpleSpanProcessor({ exporter })] });
  expect(trace.setGlobalTracerProvider(provider)).toBe(true);
  try {
    start([grant(file)]);
    read(file);
    read(policy);
    call('bash', { command: 'private command' });
    audit.readSource(file);
    const invalidBytes = new Uint8Array([0xff]);
    writeFileSync(file, invalidBytes);
    const invalidDigest = createHash('sha256').update(invalidBytes).digest('hex');
    start([{ ...grant(file), source_ref: invalidDigest }]);
    expect(() => audit.readSource(file)).toThrow();
    start([grant(file)]);
    expect(() => audit.readSource(policy)).toThrow();
    writeFileSync(file, 'changed');
    read(file);
    await provider.forceFlush();
    const spans = exporter.getFinishedSpans();
    expect(spans[0]!.attributes['software_factory.context_policy_mode']).toBe('tool_allowlist');
    expect(spans.filter(span => span.name === 'factory.context_access').map(({ attributes: a }) => [
      a['software_factory.channel'], a['software_factory.policy_decision'], a['software_factory.result'],
      a['software_factory.source_kind'], a['software_factory.source_ref'],
    ])).toEqual([
      ['file_tool', 'deny', 'denied', 'unknown', undefined],
      ['other_tool', 'deny', 'denied', 'unknown', undefined],
      ['file_tool', 'allow', 'delivered', 'current_artifact', sha('current')],
      ['file_tool', 'deny', 'denied', 'current_artifact', invalidDigest],
      ['file_tool', 'deny', 'denied', 'unknown', undefined],
      ['file_tool', 'deny', 'denied', 'current_artifact', sha('current')],
    ]);
    const attributes = JSON.stringify(spans.map(span => span.attributes));
    expect(attributes).not.toContain(root);
    expect(attributes).not.toContain('private command');
  } finally {
    trace.disable();
    await provider.shutdown();
  }
});
