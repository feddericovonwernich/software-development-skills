// Launching a traced ticket orchestrator: herdr_ticket_spawn pins a round-first delivery worktree, or prepares a
// replacement in the original worktree, workspace and pane, then starts and prompts the orchestrator.
import { FACTORY } from './cli';
import { id, ordinal } from './records';
import { randomUUID } from 'node:crypto';
import { lstatSync } from 'node:fs';
import { recordLaunchHost } from './continuity';
import { executionCommand, reservedExecution } from './execution';
import type { Host } from './host';
import { createDelivery, nonDefault, promptAgent, requireUnusedName, splitDelivery, startAgent } from './runtime';
import { components, launchClaim } from './vocabulary';
import { assignmentEnv, checkTicketModel, detail, harnessEnv, layout, modelArg, modelId, observeLaunch, prompt, quote, reviewPath, skill,
  ticketCommand, wrapper, type LayoutNavigation } from './launch';
import { parentTrace } from './tracing';

const factory = FACTORY;
const preparingReplacement = new Set<string>();

export function installTicketSpawn(host: Host) {
  const z = host.zod;
  host.registerTool({
    name: 'herdr_ticket_spawn',
    label: 'Start traced ticket orchestrator',
    description: 'Pin a round-first delivery worktree before launching. A replacement requires the original worktree, its workspace and pane, and a new attempt.',
    parameters: z.object({
      name: z.string().regex(/^[a-z][a-z0-9_-]{0,31}$/).optional(),
      ticket: z.string().min(1),
      repository: z.string().min(1).optional(),
      branch: z.string().min(1).optional(),
      base: z.string().min(1).optional(),
      dispatch: z.string().regex(reviewPath).optional(),
      factory_run: z.string().regex(reviewPath),
      model: z.string().regex(modelId).optional(),
      workspace: z.string().min(1).optional(),
      pane: z.string().min(1).optional(),
      worktree: z.string().min(1).optional(),
      attempt: z.string().regex(ordinal).optional(),
      workflow_mode: z.string().regex(/^(light|full)$/).optional(),
      workflow_version: z.string().regex(id).optional(),
    }),
    async execute(request, ctx) {
      const identifiers = [request.workspace, request.pane, request.worktree];
      if (identifiers.some(value => value !== undefined) && identifiers.some(value => !value)) throw new Error('Retry requires workspace, pane and worktree together');
      const attempt = request.attempt ?? '1';
      // A replacement the factory upgrades may run the upgrade target of the seat's harness; anything else is refused
      // before any claim, split or handover (ADR-034).
      await checkTicketModel(request.model, attempt);
      return observeLaunch({ 'ticket.id': request.ticket, attempt: Number(attempt) }, async prompting => {
        const traceparent = parentTrace();
        const run = process.env.SOFTWARE_FACTORY_RUN_ID!;
        const inspection = ['assignment', 'inspect-ticket', request.factory_run, run, request.ticket, '--attempt', attempt, '--launch'];
        const original = await ticketCommand(ctx.cwd, ...inspection);
        const required = (key: string) => {
          const value = original[key];
          if (typeof value !== 'string' || !value) throw new Error(`Missing ticket ${key}`);
          return value;
        };
        const pinned = { name: required('orchestrator'), repository: required('repository'), branch: required('branch'),
          base: required('base'), dispatch: required('dispatch') };
        for (const field of Object.keys(pinned) as (keyof typeof pinned)[]) {
          if (request[field] !== undefined && request[field] !== pinned[field]) throw new Error(`Conflicting ticket ${field}`);
        }
        const base_revision = original.base_revision as string | undefined;
        const params = { ...request, ...pinned, base_revision, attempt };
        const dispatchDigest = required('sha256');
        const reservation = ['assignment', 'reserve-ticket', request.factory_run, run, request.ticket,
          '--attempt', attempt, '--digest', dispatchDigest];
        const ticketAssignment = required('assignment');
        if (!id.test(ticketAssignment) || !/^[a-z][a-z0-9_-]{0,31}$/.test(params.name)) throw new Error('Invalid ticket assignment');
        const planned = { dispatch: params.dispatch, record: required('record'), outcome: required('outcome'), feedback: required('feedback') };
        if (lstatSync(planned.outcome, { throwIfNoEntry: false })) throw new Error('Ticket already has an outcome');
        if (params.worktree ? attempt === '1' : attempt !== '1' || lstatSync(planned.record, { throwIfNoEntry: false })) {
          throw new Error('Ticket delivery is already assigned or is a retry; inspect the recorded attempt and worktree before launching');
        }
        let navigation: LayoutNavigation | undefined;
        const model = modelArg(params.model);
        const state = process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`;
        const env = [
          `XDG_STATE_HOME=${state}`,
          `SOFTWARE_FACTORY_RUN_ID=${process.env.SOFTWARE_FACTORY_RUN_ID}`,
          `SOFTWARE_FACTORY_TRACEPARENT=${traceparent}`,
          `SOFTWARE_FACTORY_WORKER_NAME=${params.name}`,
          `SOFTWARE_FACTORY_TICKET_ID=${params.ticket}`,
          ...assignmentEnv(params, components.ticket_orchestrator),
        ];
        await requireUnusedName(params.name);
        let workspace: string;
        let pane: string;
        let worktree: string;
        if (params.workspace && params.pane && params.worktree) {
          workspace = params.workspace;
          worktree = params.worktree;
          navigation = await layout<LayoutNavigation>('open', planned.record, '--worktree', worktree);
          if (navigation.run !== run || navigation.ticket !== params.ticket) throw new Error('Pinned delivery identity does not match the ticket');
          // A shell is not a launch. Serialize preparation without claiming or transferring the ticket.
          if (preparingReplacement.has(planned.dispatch)) throw new Error('Ticket split already reserved; inspect before retrying');
          preparingReplacement.add(planned.dispatch);
          try {
            if (lstatSync(launchClaim(planned.dispatch), { throwIfNoEntry: false })) throw new Error('Ticket already reserved');
            pane = await splitDelivery(workspace, params.pane, worktree, env);
            const checked = await ticketCommand(ctx.cwd, ...inspection, '--worktree', worktree);
            if (checked.sha256 !== dispatchDigest) throw new Error('Ticket dispatch changed during split');
            if (lstatSync(navigation.ticket_run, { throwIfNoEntry: false })) {
              await ticketCommand(worktree, 'run', 'handover', planned.record, '--attempt', attempt,
                '--owner', params.name, '--dispatch-sha256', dispatchDigest, '--reserve');
            } else {
              await ticketCommand(ctx.cwd, ...reservation, '--worktree', worktree);
            }
          } catch (error) {
            throw new Error(`Could not prepare replacement in workspace ${workspace}: ${detail(error)}; inspect before retrying`);
          } finally {
            preparingReplacement.delete(planned.dispatch);
          }
        } else {
          await ticketCommand(ctx.cwd, ...reservation);
          ({ workspace, pane, worktree } = await createDelivery(params));
        }
        let promptAttempted = false;
        try {
          if (!navigation) {
            const checked = await ticketCommand(ctx.cwd, ...inspection, '--worktree', worktree);
            if (checked.sha256 !== dispatchDigest) throw new Error('Ticket dispatch changed during launch');
            navigation = await layout<LayoutNavigation>('pin', run, params.ticket, worktree, '--factory-run', params.factory_run);
          }
          const delivery = await ticketCommand(worktree, 'run', 'inspect', navigation.record, '--attempt', attempt);
          if (delivery.planning_root !== original.planning_root || delivery.factory_run !== params.factory_run ||
              delivery.record !== planned.record || delivery.worktree !== worktree) {
            throw new Error('Delivery checkout or planning association differs from the dispatch');
          }
          env.push(`SOFTWARE_FACTORY_DELIVERY_RECORD=${navigation.record}`, `SOFTWARE_FACTORY_FEEDBACK_ROOT=${planned.feedback}`);
          env.push(`SOFTWARE_FACTORY_ASSIGNMENT_ID=${ticketAssignment}`);
          const execution = reservedExecution(planned.dispatch);
          for (const [key, value] of Object.entries(execution.env)) env.push(`${key}=${value}`);
          const instructions = `Use the sdlc-herdr-orchestrator skill. Read its instructions at ${skill} and follow them for this session. ` +
            `Factory dispatch: use ${factory} with --root for the operation below. Open the existing pin with run inspect; ` +
            `if the brief is absent use run init RUN TICKET --record RECORD --owner ${params.name}. Never initialize or bind standalone. ` +
            `Startup checks this seat's active OMP tools. Worker context and publication tools are checked in each assigned worker at startup, not in your shell or tool list. ` +
            `Record preflight and proof judgments with run brief RECORD --body FILE, not direct edits. ` +
            `After Done use assignment submit-ticket RECORD --body FILE; for blockers use assignment block-ticket. Never write the outcome directly. ` +
            `Other planning writes only: authorized assigned ticket updates, question create and own assignment feedback file. ` +
            `Do not edit factory records or other tickets. Checkout access: ${JSON.stringify(delivery.access)}`;
          // The ticket orchestrator's harness, as the CLI resolves it for its seat, pinned for its launcher (ADR-030).
          const { harness } = await ticketCommand(worktree, 'runtime', 'lane', components.ticket_orchestrator,
            ...(params.model ? ['--model', params.model] : []));
          env.push(harnessEnv(harness));
          const lane = nonDefault(harness as string | undefined);
          const session = randomUUID();
          const agent = await startAgent(worktree, pane, params.name, `exec env ${env.map(quote).join(' ')} ${quote(wrapper)}${model} ${quote(`--session-id=${session}`)} --append-system-prompt ${quote(instructions)}`, session, lane);
          recordLaunchHost(planned.dispatch, agent.pane_id, agent.workspace_id, agent, session, lane);
          await executionCommand(factory, worktree, 'activate', execution);
          promptAttempted = true;
          prompting();
          const routed = await promptAgent(worktree, pane, session, prompt(params.dispatch), undefined, lane);
          return { content: [{ type: 'text', text: JSON.stringify({ name: params.name, ticket: params.ticket,
            workspace: routed.workspace_id, pane: routed.pane_id, worktree, delivery }) }] };
        } catch (error) {
          throw new Error(`Ticket ${params.ticket} in workspace ${workspace}, pane ${pane}, worktree ${worktree}: ${detail(error)}${promptAttempted ? '; inspect before retrying' : '; workspace and worktree preserved'}`);
        }
      });
    },
  });
}
