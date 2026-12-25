// Session event handlers: the startup check of model and native tools, the factory owner's transcript
// binding, and the message-only customer channel.
import { deny, type Host, type HookContext } from './host';
import { ticketCommand } from './launch';
import { harnessLabel, ownHarness } from './runtime';
import { components, roles, submissionTool } from './vocabulary';

// Exit when the harness started this seat on another model or without the native tools it needs. Messages
// name the lane's harness and its launcher; OMP's are unchanged.
export function installStartupCheck(host: Host, startupModel: string, component: string, dispatch: string | undefined,
  assignment: Record<string, string | number>) {
  const harness = ownHarness();
  const launcher = `software-factory-${harness ?? 'omp'}`;
  host.on('sessionStart', (_event, ctx) => {
    const actual = ctx.model && `${ctx.model.provider}/${ctx.model.id}`;
    if (actual !== startupModel) {
      process.stderr.write(`${launcher}: required model ${startupModel}, ${harnessLabel(harness)} selected ${actual ?? 'none'}\n`);
      process.exit(1);
    }
    if (ctx.agentKind !== 'main') return;
    const required = component === components.ticket_orchestrator ? ['herdr_spawn', 'herdr_review_continue', 'factory_telemetry']
      : component === components.factory_orchestrator ? ['herdr_ticket_spawn', 'factory_telemetry']
      : !dispatch ? []
      : assignment.assignment_role === roles.reviewer
        ? ['factory_assignment_context', 'factory_review_source', submissionTool(assignment.review_mode)]
        : ['factory_assignment_context', 'factory_capture_evidence', 'factory_submit_outcome', 'factory_report_blocker'];
    const active = host.activeTools();
    const missing = required.filter(name => !active.includes(name));
    if (missing.length) {
      process.stderr.write(`${launcher}: missing native tools for ${component}: ${missing.join(', ')}\n`);
      process.exit(1);
    }
  });
}

export function installOwnerBinding(host: Host) {
  // The transcript can first appear after the empty startup session was announced.
  const bindOwner = (_event: unknown, ctx: HookContext) => {
    if (ctx.agentKind !== 'main') return;
    process.env.SOFTWARE_FACTORY_OWNER_SESSION_ID = ctx.session.id();
    const file = ctx.session.file();
    if (file) process.env.SOFTWARE_FACTORY_OWNER_SESSION = file;
    else delete process.env.SOFTWARE_FACTORY_OWNER_SESSION;
  };
  host.on('sessionStart', bindOwner);
  host.on('beforeAgentStart', bindOwner);
  host.on('beforeToolCall', bindOwner);
}

// The forms the CLI itself makes: how each begins, and the command that returns the same form again.
const ownForms = {
  Permission: ['permission', 'form'],
  Retry: ['retry', 'reset-form'],
  Legacy: ['execution', 'legacy-form'],
  Intake: ['intake', 'confirm-form'],
  Review: ['review', 'answer-form'],
  Delegate: ['delegate', 'form'],
};

// A message-only customer is asked in the final reply; only the CLI's own forms may ask. The owner's permissions
// (ADR-045), confirmed intakes (ADR-046), answers to a checked review (ADR-051) and delegate (ADR-053) can be asked for in any run,
// resets and legacy decisions only where the run exercises them.
export function installCustomerChannel(host: Host, channel: string) {
  host.on('beforeToolCall', async (event, ctx) => {
    if (event.toolName !== 'ask') return;
    const html = event.input.html;
    const request = typeof html === 'string' && /^(?:<form><p>)?(Permission|Retry|Legacy|Intake|Review|Delegate) request ([a-f0-9]{64})(?:<\/p><p>|\n)([\w-]+) \//.exec(html);
    if (request && (channel === 'message-reset' || ['Permission', 'Intake', 'Review', 'Delegate'].includes(request[1]))) {
      const data = await ticketCommand(ctx.cwd, ...ownForms[request[1] as keyof typeof ownForms], request[3], '--request', request[2])
        .catch(() => undefined);
      // An intake is asked in one or more native asks: a form on OMP, one plain question on Claude Code (ADR-046).
      if (data?.form === html || data?.asks?.some((ask: any) => (ask.html ?? ask.questions[0].question) === html)) return;
    }
    return deny('Message-only customer. Ask in your final reply and wait for their response.');
  });
}
