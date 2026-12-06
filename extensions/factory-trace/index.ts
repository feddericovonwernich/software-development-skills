import { context, isSpanContextValid, ROOT_CONTEXT, trace } from '@opentelemetry/api';
import type { Span } from '@opentelemetry/api';
import { AsyncLocalStorageContextManager } from '@opentelemetry/context-async-hooks';
import { W3CTraceContextPropagator } from '@opentelemetry/core';
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';

const propagator = new W3CTraceContextPropagator();
const getter = { keys: (carrier: Record<string, string>) => Object.keys(carrier), get: (carrier: Record<string, string>, key: string) => carrier[key] };

async function herdr(args: string[]): Promise<string> {
  const process = Bun.spawn(['herdr', ...args], { stdout: 'pipe', stderr: 'pipe', signal: AbortSignal.timeout(30_000) });
  const [stdout, stderr, code] = await Promise.all([new Response(process.stdout).text(), new Response(process.stderr).text(), process.exited]);
  if (code !== 0) throw new Error(`herdr ${args[0]} failed: ${stderr.trim()}`);
  return stdout;
}

export default function (pi: ExtensionAPI) {
  const traceparent = process.env.SOFTWARE_FACTORY_TRACEPARENT;
  let installed = false;
  let workerSpan: Span | undefined;
  if (traceparent) {
    const workerName = process.env.SOFTWARE_FACTORY_WORKER_NAME;
    if (!workerName || !/^[a-z][a-z0-9_-]{0,31}$/.test(workerName)) throw new Error('Invalid software factory worker name');
    const parent = propagator.extract(ROOT_CONTEXT, { traceparent }, getter);
    const remote = trace.getSpanContext(parent);
    if (!remote || !isSpanContextValid(remote)) throw new Error('Invalid software factory trace parent');
    pi.on('before_agent_start', () => {
      if (installed) return;
      workerSpan = trace.getTracer('@software-factory/worker').startSpan(`worker ${workerName}`, {
        attributes: { 'gen_ai.agent.name': workerName, 'software_factory.worker.name': workerName },
      }, parent);
      const workerContext = trace.setSpan(parent, workerSpan);
      // ponytail: process-wide fallback parents every worker turn; replace when OMP supports remote root contexts.
      class RemoteParentManager extends AsyncLocalStorageContextManager {
        active() {
          const active = super.active();
          return trace.getSpanContext(active) ? active : workerContext;
        }
      }
      context.disable();
      if (!context.setGlobalContextManager(new RemoteParentManager().enable())) throw new Error('Could not install worker trace context');
      installed = true;
    });
    pi.on('session_shutdown', () => { workerSpan?.end(); });
  }

  pi.registerTool({
    name: 'herdr_spawn',
    label: 'Start traced Herdr worker',
    description: 'Start a fresh traced OMP worker in a sibling Herdr pane and prompt it to follow an existing dispatch file. Returns the worker name and pane ID.',
    parameters: pi.zod.object({ name: pi.zod.string().regex(/^[a-z][a-z0-9_-]{0,31}$/), dispatch: pi.zod.string().min(1) }),
    async execute(_toolCallId, params, _signal, _update, ctx) {
      if (process.env.HERDR_ENV !== '1' || !process.env.SOFTWARE_FACTORY_RUN_ID) throw new Error('Factory Herdr session and run ID are required');
      const span = trace.getSpan(context.active());
      if (!span || !isSpanContextValid(span.spanContext())) throw new Error('No active orchestrator trace span');
      const carrier: Record<string, string> = {};
      propagator.inject(context.active(), carrier, { set: (c: Record<string, string>, k: string, v: string) => { c[k] = v; } });
      if (!carrier.traceparent) throw new Error('Could not propagate orchestrator trace context');
      const state = process.env.XDG_STATE_HOME || `${process.env.HOME}/.local/state`;
      const split: { result: { pane: { pane_id: string } } } = JSON.parse(await herdr(['pane', 'split', '--current', '--direction', 'right', '--cwd', ctx.cwd, '--env', `XDG_STATE_HOME=${state}`, '--env', `SOFTWARE_FACTORY_RUN_ID=${process.env.SOFTWARE_FACTORY_RUN_ID}`, '--env', `SOFTWARE_FACTORY_TRACEPARENT=${carrier.traceparent}`, '--env', `SOFTWARE_FACTORY_WORKER_NAME=${params.name}`, '--no-focus']));
      const pane = split.result.pane.pane_id;
      let promptAttempted = false;
      try {
        const wrapper = new URL('../../bin/software-factory-omp', import.meta.url).pathname;
        const quoted = `'${wrapper.replaceAll("'", "'\\''")}'`;
        await herdr(['pane', 'run', pane, `exec ${quoted}`]);
        const deadline = Date.now() + 30_000;
        let ready = false;
        while (Date.now() < deadline) {
          try {
            const info: { result: { agent: { agent_status: string } } } = JSON.parse(await herdr(['agent', 'get', pane]));
            if (info.result.agent.agent_status === 'blocked') throw new Error('Worker is blocked during startup');
            if (info.result.agent.agent_status === 'idle' || info.result.agent.agent_status === 'done') { ready = true; break; }
          } catch (error) {
            if (!(error instanceof Error) || !error.message.includes('agent_not_found')) throw error;
          }
          await Bun.sleep(250);
        }
        if (!ready) throw new Error('Worker did not become ready');
        await herdr(['agent', 'rename', pane, params.name]);
        promptAttempted = true;
        await herdr(['agent', 'prompt', params.name, `Read and follow the dispatch file ${params.dispatch}. Reply only with its assigned outcome path and status.`]);
        return { content: [{ type: 'text', text: JSON.stringify({ name: params.name, pane }) }] };
      } catch (error) {
        if (!promptAttempted) await herdr(['pane', 'close', pane]);
        throw new Error(`Worker ${params.name} in pane ${pane}: ${error instanceof Error ? error.message : String(error)}${promptAttempted ? '; inspect before retrying' : ''}`);
      }
    },
  });
}
