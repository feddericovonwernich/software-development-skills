import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { readFileSync, realpathSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { isAbsolute } from 'node:path';
import { digest, emit, fingerprint, id } from './records';

const sourceKinds = /^(dispatch|requirements|current_artifact|current_evidence|lifecycle_policy|prior_verdict|review_ledger|fix_narrative|feedback|other)$/;
type Source = { source_kind: string; source_ref: string; allowed: boolean };
type AuditManifest = { version: string; ref: string; sources: Map<string, Source> };

function canonical(path: string): string | undefined {
  try { return realpathSync(path); } catch { return undefined; }
}

function parseAuditManifest(text: string): AuditManifest {
  const data = JSON.parse(text) as { version?: unknown; sources?: unknown } | null;
  if (typeof data?.version !== 'string' || !id.test(data.version) || !Array.isArray(data.sources)) throw new Error('Invalid audit manifest');
  const sources = new Map<string, Source>();
  for (const raw of data.sources) {
    if (!raw || typeof raw.path_ref !== 'string' || !digest.test(raw.path_ref) || typeof raw.allowed !== 'boolean' ||
        typeof raw.source_kind !== 'string' || !sourceKinds.test(raw.source_kind) || typeof raw.source_ref !== 'string' || !digest.test(raw.source_ref) || sources.has(raw.path_ref)) throw new Error('Invalid or duplicate audit source');
    sources.set(raw.path_ref, { source_kind: raw.source_kind, source_ref: raw.source_ref, allowed: raw.allowed });
  }
  return { version: data.version, ref: fingerprint(text), sources };
}

export function installAccessAudit(pi: ExtensionAPI, assignmentId: string, mode: string, attempt?: number): void {
  let manifest: AuditManifest | undefined;
  const path = process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST;
  if (path) {
    try { manifest = parseAuditManifest(readFileSync(path, 'utf8')); } catch { /* Unreadable or invalid evidence cannot establish coverage. */ }
  }
  const scope = { assignment_id: assignmentId, review_mode: mode, ...(attempt ? { attempt } : {}) };
  let started = false;
  pi.on('before_agent_start', () => {
    if (started) return;
    started = true;
    emit('context_policy', {
      ...scope, context_policy_mode: 'instructions_only', session_start_mode: 'new',
      audit_coverage: manifest ? 'partial' : 'unknown',
      ...(manifest ? { context_policy_version: manifest.version, allowed_manifest_ref: manifest.ref } : {}),
    });
  });
  // ponytail: exact local read results only; shell, search, inherited context and other hooks are not covered.
  pi.on('tool_result', event => {
    if (event.toolName !== 'read') return;
    const details = event.details as { resolvedPath?: string; isDirectory?: boolean; meta?: { source?: { type?: string; value?: string } }; displayContent?: { text?: string }; raw?: boolean } | undefined;
    const fileSource = details?.meta?.source;
    const resolved = details?.resolvedPath ?? (fileSource?.type === 'path' ? fileSource.value : undefined);
    // Never reattribute an absolute symlink name to the target seen after a read.
    const source = resolved && !details?.isDirectory && isAbsolute(resolved) && canonical(resolved) === resolved
      ? manifest?.sources.get(createHash('sha256').update(resolved).digest('hex')) : undefined;
    // OMP's raw range reader can return bytes without displayContent. Bounds notices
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
}
