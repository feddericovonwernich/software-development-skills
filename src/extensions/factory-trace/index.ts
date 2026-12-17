// The extension OMP loads: installs the guards, hooks and tools of this session's factory component, in order.
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { FACTORY } from './core/cli';
import { installAccessAudit } from './core/access';
import { installWriteGuard } from './core/write-guard';
import { installUpgrade, installUpgradeHost } from './core/upgrade';
import { installWorkerTools } from './core/worker-tools';
import { installRetirement } from './core/retirement';
import { installContinuity } from './core/continuity';
import { installExecutionGuard } from './core/execution';
import { components } from './core/vocabulary';
import { assignmentFields } from './core/launch';
import { installCustomerChannel, installOwnerBinding, installStartupCheck } from './core/session';
import { installLaunchedTrace, parentTrace } from './core/tracing';
import { installBindDelivery, installTelemetry } from './core/orchestrator-tools';
import { installWorkerSpawn } from './core/worker-spawn';
import { installTicketSpawn } from './core/ticket-spawn';

const factory = FACTORY;

export default function (pi: ExtensionAPI) {
  const startupModel = process.env.SOFTWARE_FACTORY_STARTUP_MODEL;
  const traceparent = process.env.SOFTWARE_FACTORY_TRACEPARENT;
  const component = process.env.SOFTWARE_FACTORY_COMPONENT ?? (traceparent ? components.worker : components.factory_orchestrator);
  const dispatch = process.env.SOFTWARE_FACTORY_DISPATCH;
  const assignment = Object.fromEntries(assignmentFields.flatMap(key => {
    const value = process.env[`SOFTWARE_FACTORY_${key.toUpperCase()}`];
    return value ? [[key, key === 'round' || key === 'attempt' ? Number(value) : value]] : [];
  }));
  if (startupModel) installStartupCheck(pi, startupModel, component, dispatch, assignment);
  if (component === components.factory_orchestrator && startupModel) installOwnerBinding(pi);
  installWriteGuard(pi, component);
  const deferSettlement = installContinuity(pi, factory, component);
  if (component === components.ticket_orchestrator) installUpgradeHost(pi, factory);
  const channel = process.env.SOFTWARE_FACTORY_CUSTOMER_CHANNEL;
  if (component === components.factory_orchestrator && (channel === 'message' || channel === 'message-reset')) {
    installCustomerChannel(pi, channel);
  }
  const audit = traceparent && component === components.worker && typeof assignment.review_mode === 'string'
    ? installAccessAudit(pi) : undefined;
  const activeDispatch = traceparent
    ? installLaunchedTrace(pi, traceparent, component, dispatch, assignment, audit, deferSettlement) : () => dispatch;

  installExecutionGuard(pi, factory, component, activeDispatch);

  if (component === components.factory_orchestrator) {
    installUpgrade(pi, factory, parentTrace);
    installBindDelivery(pi);
  }
  if (component === components.worker) {
    if (dispatch && traceparent) {
      const submitted = assignment.review_mode === 'contextual' ? undefined : installRetirement(pi, dispatch);
      installWorkerTools(pi, factory, assignment.assignment_role, activeDispatch, submitted, audit?.readSource);
    }
    return;
  }
  installTelemetry(pi);
  installWorkerSpawn(pi);
  installTicketSpawn(pi);
}
