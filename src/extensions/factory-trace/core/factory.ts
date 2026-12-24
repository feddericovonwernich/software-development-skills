// The factory's native side, harness-neutral: installs the guards, hooks and tools of this session's factory
// component on a host, in order. Each registration (omp/) supplies the host for its harness (ADR-028).
import type { Host } from './host';
import { FACTORY } from './cli';
import { installAccessAudit } from './access';
import { installPublicationGuard } from './publication-guard';
import { installWriteGuard } from './write-guard';
import { installUpgrade, installUpgradeHost } from './upgrade';
import { installWorkerTools } from './worker-tools';
import { installRetirement } from './retirement';
import { installContinuity } from './continuity';
import { installExecutionGuard } from './execution';
import { components } from './vocabulary';
import { assignmentFields } from './launch';
import { installCustomerChannel, installOwnerBinding, installStartupCheck } from './session';
import { installLaunchedTrace, parentTrace } from './tracing';
import { installBindDelivery, installTelemetry } from './orchestrator-tools';
import { installWorkerSpawn } from './worker-spawn';
import { installTicketSpawn } from './ticket-spawn';

const factory = FACTORY;

export function installFactory(host: Host) {
  const startupModel = process.env.SOFTWARE_FACTORY_STARTUP_MODEL;
  const traceparent = process.env.SOFTWARE_FACTORY_TRACEPARENT;
  const component = process.env.SOFTWARE_FACTORY_COMPONENT ?? (traceparent ? components.worker : components.factory_orchestrator);
  const dispatch = process.env.SOFTWARE_FACTORY_DISPATCH;
  const assignment = Object.fromEntries(assignmentFields.flatMap(key => {
    const value = process.env[`SOFTWARE_FACTORY_${key.toUpperCase()}`];
    return value ? [[key, key === 'round' || key === 'attempt' ? Number(value) : value]] : [];
  }));
  if (startupModel) installStartupCheck(host, startupModel, component, dispatch, assignment);
  if (component === components.factory_orchestrator && startupModel) installOwnerBinding(host);
  installWriteGuard(host, component);
  installPublicationGuard(host, component);
  const deferSettlement = installContinuity(host, factory, component);
  if (component === components.ticket_orchestrator) installUpgradeHost(host, factory);
  const channel = process.env.SOFTWARE_FACTORY_CUSTOMER_CHANNEL;
  if (component === components.factory_orchestrator && (channel === 'message' || channel === 'message-reset')) {
    installCustomerChannel(host, channel);
  }
  const audit = traceparent && component === components.worker && typeof assignment.review_mode === 'string'
    ? installAccessAudit(host) : undefined;
  const activeDispatch = traceparent
    ? installLaunchedTrace(host, traceparent, component, dispatch, assignment, audit, deferSettlement) : () => dispatch;

  installExecutionGuard(host, factory, component, activeDispatch);

  if (component === components.factory_orchestrator) {
    installUpgrade(host, factory, parentTrace);
    installBindDelivery(host);
  }
  if (component === components.worker) {
    if (dispatch && traceparent) {
      const submitted = assignment.review_mode === 'contextual' ? undefined : installRetirement(host, dispatch);
      installWorkerTools(host, factory, assignment.assignment_role, activeDispatch, submitted, audit?.readSource);
    }
    return;
  }
  installTelemetry(host);
  installWorkerSpawn(host);
  installTicketSpawn(host);
}
