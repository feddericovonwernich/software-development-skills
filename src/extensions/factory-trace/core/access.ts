import { lstatSync, readFileSync, realpathSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { isAbsolute } from 'node:path';
import { deny, type Host } from './host';
import { digest, emit, fingerprint, id } from './records';

const freshKinds = ['dispatch', 'requirements', 'current_artifact', 'current_evidence', 'lifecycle_policy'];
// What only the contextual reviewer and the checker of a checked round are given (ADR-051): a fresh packet never grants it.
const laneKind = 'lane_input';
const sourceKinds = [...freshKinds, laneKind, 'prior_verdict', 'review_ledger', 'fix_narrative', 'feedback', 'other'];
type Source = { source_kind: string; source_ref: string; allowed: boolean };
type AuditManifest = { version: string; ref: string; sources: Map<string, Source> };

function canonical(path: string): string | undefined {
  try { return realpathSync(path); } catch { return undefined; }
}

function parseAuditManifest(text: string, restricted: boolean): AuditManifest {
  const data = JSON.parse(text) as { version?: unknown; sources?: unknown } | null;
  if (typeof data?.version !== 'string' || !id.test(data.version) || !Array.isArray(data.sources)) throw new Error('Invalid audit manifest');
  const sources = new Map<string, Source>();
  for (const raw of data.sources) {
    if (!raw || typeof raw.path_ref !== 'string' || !digest.test(raw.path_ref) || typeof raw.allowed !== 'boolean' ||
        !sourceKinds.includes(raw.source_kind) || typeof raw.source_ref !== 'string' || !digest.test(raw.source_ref) || sources.has(raw.path_ref)) throw new Error('Invalid or duplicate audit source');
    const allowed = raw.allowed && (!restricted || freshKinds.includes(raw.source_kind));
    sources.set(raw.path_ref, { source_kind: raw.source_kind, source_ref: raw.source_ref, allowed });
  }
  return { version: data.version, ref: fingerprint(text), sources };
}

function exactFile(path: string): boolean {
  if (!isAbsolute(path) || canonical(path) !== path) return false;
  const stat = lstatSync(path);
  return stat.isFile() && stat.nlink === 1;
}

export type AccessAudit = {
  (scope?: Record<string, string | number>, path?: string, expectedDigest?: string): void;
  readSource(path: string): string;
};

export function installAccessAudit(host: Host): AccessAudit {
  let audit: { scope: Record<string, string | number>; manifest?: AuditManifest } | undefined;
  let restricted = !!process.env.SOFTWARE_FACTORY_DISPATCH && process.env.SOFTWARE_FACTORY_REVIEW_MODE === 'fresh';
  // The harness reopens the path after this check. This hook cannot isolate inherited context or concurrent filesystem changes.
  host.on('beforeToolCall', event => {
    if (!restricted) return;
    if (!audit) return deny('No active fresh review. Request a new dispatch.');
    const { scope, manifest } = audit;
    const { toolName, input } = event;
    if (toolName === 'factory_assignment_context' || toolName === 'factory_review_source' || toolName === 'todo' ||
        (toolName === 'factory_submit_verdict' && input?.evidence_files === undefined)) return;

    let source: Source | undefined;
    let reason = 'Call factory_assignment_context and factory_submit_verdict directly. Put findings in body; cite bound evidence_refs only.';
    if (toolName === 'read') {
      const requested = input?.path;
      const path = typeof requested === 'string' ? requested.replace(/:(?:raw|[1-9]\d*(?:-[1-9]\d*)?(?::raw)?)$/, '') : undefined;
      reason = 'Read an exact absolute packet path, optionally with :raw or :N-M:raw.';
      if (!manifest) reason = 'Missing or invalid fresh review manifest. Request a corrected dispatch.';
      else if (typeof path === 'string' && isAbsolute(path) && path === path.trim() && !/[:\r\n]/.test(path)) {
        source = manifest.sources.get(createHash('sha256').update(path).digest('hex'));
        if (source?.allowed) {
          reason = 'The granted file is unavailable, aliased or changed. Request a refreshed packet.';
          try {
            // The read tool may prefer a literal file whose name includes the selector.
            const range = requested.replace(/:raw$/, '');
            if (requested !== path && (lstatSync(requested, { throwIfNoEntry: false }) ||
                (range !== path && range !== requested && lstatSync(range, { throwIfNoEntry: false })))) {
              reason = 'Ambiguous packet selector';
            } else if (exactFile(path) && createHash('sha256').update(readFileSync(path)).digest('hex') === source.source_ref) return;
          } catch { /* Missing or unreadable inputs are not grants. */ }
        }
      }
    }
    emit('context_access', {
      ...scope, channel: toolName === 'read' ? 'file_tool' : 'other_tool',
      source_kind: source?.source_kind ?? 'unknown', ...(source ? { source_ref: source.source_ref } : {}),
      policy_decision: 'deny', result: 'denied',
    });
    return deny(`Fresh review: ${reason} If required inputs are missing, submit BLOCKED via factory_submit_verdict.`);
  });
  host.on('afterToolResult', event => {
    if (!audit) return;
    const { scope, manifest } = audit;
    if (event.toolName !== 'read') return;
    const details = event.details as { resolvedPath?: string; isDirectory?: boolean; meta?: { source?: { type?: string; value?: string } }; displayContent?: { text?: string }; raw?: boolean } | undefined;
    const fileSource = details?.meta?.source;
    const resolved = details?.resolvedPath ?? (fileSource?.type === 'path' ? fileSource.value : undefined);
    // Never reattribute an absolute symlink name to the target seen after a read.
    const source = resolved && !details?.isDirectory && isAbsolute(resolved) && canonical(resolved) === resolved
      ? manifest?.sources.get(createHash('sha256').update(resolved).digest('hex')) : undefined;
    // The read tool's raw range reader can return bytes without displayContent. Bounds notices
    // can also arrive as the body; don't count those as disclosed file text.
    const rawText = details?.raw && event.content?.some(part => part.type === 'text' && part.text.length > 0 &&
      !/^(?:(?:\[Range [\d-]+ is beyond end of file \(\d+ lines total\); skipped\]\n?)+|Line \d+ is beyond end of file \(\d+ lines total\)\. (?:The file is empty\.|Use .+ to read from the start, or .+ to read the last line\.))$/.test(part.text));
    emit('context_access', {
      ...scope, channel: 'file_tool', source_kind: source ? source.source_kind : 'unknown',
      ...(source ? { source_ref: source.source_ref } : {}),
      policy_decision: source ? source.allowed ? 'allow' : 'deny' : 'unknown',
      result: event.isError ? 'failed' : details?.displayContent?.text || rawText ? 'delivered' : 'unknown',
    });
  });
  function activate(scope?: Record<string, string | number>, path?: string, expectedDigest?: string) {
    if (!scope) { audit = undefined; return; }
    restricted = !!process.env.SOFTWARE_FACTORY_DISPATCH && scope.review_mode === 'fresh';
    let manifest: AuditManifest | undefined;
    if (path) {
      try {
        if (restricted && !exactFile(path)) throw new Error('Invalid manifest path');
        const text = readFileSync(path, 'utf8');
        if (expectedDigest === undefined || createHash('sha256').update(text).digest('hex') === expectedDigest) {
          const parsed = parseAuditManifest(text, restricted);
          if (!restricted || parsed.version === 'sdlc-v1') manifest = parsed;
        }
      } catch { /* Invalid evidence cannot establish coverage. */ }
    }
    audit = { scope, manifest };
    emit('context_policy', {
      ...scope, context_policy_mode: restricted ? 'tool_allowlist' : 'instructions_only', audit_coverage: manifest ? 'partial' : 'unknown',
      ...(manifest ? { context_policy_version: manifest.version, allowed_manifest_ref: manifest.ref } : {}),
    });
  }

  function readSource(path: string) {
    if (!audit) throw new Error('No active review');
    const source = audit.manifest?.sources.get(createHash('sha256').update(path).digest('hex'));
    let delivered = false;
    try {
      if (!source?.allowed || ![...freshKinds, ...(restricted ? [] : [laneKind])].includes(source.source_kind) || !exactFile(path)) {
        throw new Error('Not a current packet source');
      }
      const bytes = readFileSync(path);
      if (createHash('sha256').update(bytes).digest('hex') !== source.source_ref) throw new Error('Packet source changed');
      const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
      delivered = true;
      return text;
    } finally {
      emit('context_access', { ...audit.scope, channel: 'file_tool', source_kind: source?.source_kind ?? 'unknown',
        ...(source ? { source_ref: source.source_ref } : {}), policy_decision: delivered ? 'allow' : 'deny',
        result: delivered ? 'delivered' : 'denied' });
    }
  }
  return Object.assign(activate, { readSource });
}
