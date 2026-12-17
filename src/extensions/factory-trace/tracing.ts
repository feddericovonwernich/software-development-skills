// Trace context across Herdr launches: the coordinator hands its active span to a launch, and a launched
// worker or ticket orchestrator parents its own span on the one it received.
import { context, isSpanContextValid, ROOT_CONTEXT, trace } from '@opentelemetry/api';
import type { Span } from '@opentelemetry/api';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { W3CTraceContextPropagator } from '@opentelemetry/core';
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import type { AccessAudit } from './access';
import { installReviewWorker } from './continuation';
import { components, roles } from './vocabulary';

const propagator = new W3CTraceContextPropagator();
const getter = { keys: (carrier: Record<string, string>) => Object.keys(carrier), get: (carrier: Record<string, string>, key: string) => carrier[key] };

export function parentTrace(): string {
  if (process.env.HERDR_ENV !== '1' || !process.env.SOFTWARE_FACTORY_RUN_ID) throw new Error('Factory Herdr session and run ID are required');
  const span = trace.getSpan(context.active());
  if (!span || !isSpanContextValid(span.spanContext())) throw new Error('No active orchestrator trace span');
  const carrier: Record<string, string> = {};
  propagator.inject(context.active(), carrier, { set: (c: Record<string, string>, k: string, v: string) => { c[k] = v; } });
  if (!carrier.traceparent) throw new Error('Could not propagate orchestrator trace context');
  return carrier.traceparent;
}

// Parent this launched session's span on the trace it was given. Returns the dispatch it currently serves.
export function installLaunchedTrace(pi: ExtensionAPI, traceparent: string, component: string, dispatch: string | undefined,
  assignment: Record<string, string | number>, audit: AccessAudit | undefined,
  deferSettlement: (dispatch: string, settle: () => void) => void): () => string | undefined {
  let activeDispatch: () => string | undefined = () => dispatch;
  let installed = false;
  let workerSpan: Span | undefined;
  const workerName = process.env.SOFTWARE_FACTORY_WORKER_NAME;
  if (!workerName || !/^[a-z][a-z0-9_-]{0,31}$/.test(workerName)) throw new Error('Invalid software factory worker name');
  const parent = propagator.extract(ROOT_CONTEXT, { traceparent }, getter);
  const remote = trace.getSpanContext(parent);
  if (!remote || !isSpanContextValid(remote)) throw new Error('Invalid software factory trace parent');
  let fallback = ROOT_CONTEXT;
  const setParent = (span: Span) => {
    fallback = trace.setSpan(parent, span);
    if (installed) return;
    // ponytail: process-wide fallback until OMP exposes remote root contexts.
    class RemoteParentManager extends AsyncLocalStorageContextManager {
      active() {
        const active = super.active();
        return trace.getSpanContext(active) ? active : fallback;
      }
    }
    context.disable();
    if (!context.setGlobalContextManager(new RemoteParentManager().enable())) throw new Error('Could not install worker trace context');
    installed = true;
  };
  const startSpan = (fields: Record<string, string | number>) =>
    trace.getTracer('@software-factory/worker').startSpan(component === components.worker ? 'factory.assignment' : 'factory.ticket', {
      attributes: { 'gen_ai.agent.name': workerName, 'software_factory.worker.name': workerName, ...(process.env.SOFTWARE_FACTORY_TICKET_ID ? { 'software_factory.ticket.id': process.env.SOFTWARE_FACTORY_TICKET_ID } : {}), ...Object.fromEntries(Object.entries(fields).map(([key, value]) => [`software_factory.${key}`, value])) },
    }, parent);
  const startRecord = process.env.SOFTWARE_FACTORY_REVIEW_START;
  if (startRecord) {
    activeDispatch = installReviewWorker(pi, startRecord, (fields, manifest, manifestDigest) => {
      const span = startSpan(fields);
      setParent(span);
      context.with(fallback, () => audit?.(fields, manifest, manifestDigest));
      return settled => {
        for (const [key, value] of Object.entries(settled ?? {})) span.setAttribute(`software_factory.${key}`, value);
        if (settled?.dispatch_turn_id) span.setAttribute('software_factory.assignment_settled', true);
        audit?.();
        fallback = ROOT_CONTEXT;
        span.end();
      };
    }, deferSettlement);
  } else {
    pi.on('before_agent_start', () => {
      if (installed) return;
      workerSpan = startSpan(assignment);
      setParent(workerSpan);
      context.with(fallback, () => audit?.({ ...assignment, session_start_mode: 'new' },
        process.env.SOFTWARE_FACTORY_AUDIT_MANIFEST, process.env.SOFTWARE_FACTORY_AUDIT_SHA256));
    });
    if (component === components.worker && assignment.assignment_role === roles.reviewer) {
      pi.on('agent_end', event => {
        if (!workerSpan || event.willContinue || event.awaitingAsyncWork) return;
        deferSettlement(dispatch ?? '', () => {
          if (!workerSpan) return;
          workerSpan.setAttribute('software_factory.assignment_settled', true);
          audit?.();
          fallback = parent;
          workerSpan.end();
          workerSpan = undefined;
        });
      });
    }
    pi.on('session_shutdown', () => { workerSpan?.end(); workerSpan = undefined; });
  }
  return activeDispatch;
}
