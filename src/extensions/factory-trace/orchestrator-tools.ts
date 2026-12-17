// Orchestrator tools that launch nothing: binding a standalone delivery, and workflow telemetry.
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { layout, reviewPath, type LayoutNavigation } from './launch';
import { emitWorkflowRecord } from './records';

export function installBindDelivery(pi: ExtensionAPI) {
  pi.registerTool({
    name: 'factory_bind_delivery',
    label: 'Bind standalone delivery run',
    description: 'Activate this standalone orchestrator’s pinned layout.json before worker dispatch or ticket telemetry.',
    parameters: pi.zod.object({ record: pi.zod.string().regex(reviewPath) }),
    async execute(_toolCallId, params, _signal, _update, ctx) {
      const delivery = await layout<LayoutNavigation>('open', params.record, '--worktree', ctx.cwd);
      const record = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
      const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
      if (delivery.factory_run !== null || delivery.run !== process.env.SOFTWARE_FACTORY_RUN_ID ||
          (record && record !== delivery.record) || (ticket && ticket !== delivery.ticket)) {
        throw new Error('Standalone delivery must match this run, worktree and any existing binding');
      }
      process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = delivery.record;
      process.env.SOFTWARE_FACTORY_TICKET_ID = delivery.ticket;
      return { content: [{ type: 'text', text: JSON.stringify(delivery) }] };
    },
  });
}

export function installTelemetry(pi: ExtensionAPI) {
  pi.registerTool({
    name: 'factory_telemetry',
    label: 'Record factory workflow telemetry',
    description: 'Emit a review_pair, handoff, finding or adjudication record from validated workflow evidence. Use only the documented identifiers and enums, not payload text or paths.',
    parameters: pi.zod.object({ kind: pi.zod.string().regex(/^(review_pair|handoff|finding|adjudication)$/), record: pi.zod.string() }),
    async execute(_toolCallId, params) {
      const run = process.env.SOFTWARE_FACTORY_RUN_ID;
      const ticket = process.env.SOFTWARE_FACTORY_TICKET_ID;
      if (!run || !ticket) throw new Error('Factory run and ticket are required');
      return { content: [{ type: 'text', text: emitWorkflowRecord(params.kind, params.record, run, ticket) }] };
    },
  });
}
