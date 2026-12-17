// Session event handlers: the startup check of model and native tools, the factory owner's transcript
// binding, and the message-only customer channel.
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { ticketCommand } from './launch';
import { components, roles } from './vocabulary';

// Exit when OMP started this seat on another model or without the native tools it needs.
export function installStartupCheck(pi: ExtensionAPI, startupModel: string, component: string, dispatch: string | undefined,
  assignment: Record<string, string | number>) {
  pi.on('session_start', (_event, ctx) => {
    const actual = ctx.model && `${ctx.model.provider}/${ctx.model.id}`;
    if (actual !== startupModel) {
      process.stderr.write(`software-factory-omp: required model ${startupModel}, OMP selected ${actual ?? 'none'}\n`);
      process.exit(1);
    }
    if (ctx.agent.kind !== 'main') return;
    const required = component === components.ticket_orchestrator ? ['herdr_spawn', 'herdr_review_continue', 'factory_telemetry']
      : component === components.factory_orchestrator ? ['herdr_ticket_spawn', 'factory_telemetry']
      : !dispatch ? []
      : assignment.assignment_role === roles.reviewer
        ? ['factory_assignment_context', 'factory_review_source', 'factory_submit_verdict']
        : ['factory_assignment_context', 'factory_capture_evidence', 'factory_submit_outcome', 'factory_report_blocker'];
    const active = pi.getActiveTools();
    const missing = required.filter(name => !active.includes(name));
    if (missing.length) {
      process.stderr.write(`software-factory-omp: missing native tools for ${component}: ${missing.join(', ')}\n`);
      process.exit(1);
    }
  });
}

export function installOwnerBinding(pi: ExtensionAPI) {
  // The transcript can first appear after the empty startup session was announced.
  const bindOwner = (_event: unknown, ctx: { agent: { kind: string }; sessionManager: {
    getSessionId(): string; getSessionFile(): string | undefined } }) => {
    if (ctx.agent.kind !== 'main') return;
    process.env.SOFTWARE_FACTORY_OWNER_SESSION_ID = ctx.sessionManager.getSessionId();
    const file = ctx.sessionManager.getSessionFile();
    if (file) process.env.SOFTWARE_FACTORY_OWNER_SESSION = file;
    else delete process.env.SOFTWARE_FACTORY_OWNER_SESSION;
  };
  pi.on('session_start', bindOwner);
  pi.on('before_agent_start', bindOwner);
  pi.on('tool_call', bindOwner);
}

// A message-only customer is asked in the final reply; only the CLI's own reset and legacy forms may ask.
export function installCustomerChannel(pi: ExtensionAPI, channel: string) {
  pi.on('tool_call', async (event, ctx) => {
    if (event.toolName !== 'ask') return;
    if (channel === 'message-reset') {
      const html = event.input.html;
      const request = typeof html === 'string' && /^<form><p>(Retry|Legacy) request ([a-f0-9]{64})<\/p><p>([\w-]+) \//.exec(html);
      if (request) {
        const command = request[1] === 'Legacy' ? ['execution', 'legacy-form'] : ['retry', 'reset-form'];
        const data = await ticketCommand(ctx.cwd, ...command, request[3], '--request', request[2])
          .catch(() => undefined);
        if (data?.form === html) return;
      }
    }
    return { block: true, reason: 'Message-only customer. Ask in your final reply and wait for their response.' };
  });
}
