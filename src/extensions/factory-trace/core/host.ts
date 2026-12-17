// The harness-neutral surface of the native tools and hooks (ADR-028). The core installs its tools and
// session hooks on a Host; each registration (omp/ today) maps one agent harness onto it. Nothing here
// names a harness API: these are the shapes the core reads and returns.
import type { z } from 'zod';

// One entry of the session transcript, as the core reads it: messages on the active branch, and the
// factory's own custom entries.
export type Entry = {
  type: string;
  id?: string;
  customType?: string;
  data?: unknown;
  message?: { role: string; content: string | { type: string; text?: string }[] };
};

// One message of a finished agent turn.
export type TurnMessage = { role: string; stopReason?: string; content: { type: string }[] };

// The native session hosting this agent.
export interface Session {
  id(): string;
  // The transcript file, when the harness keeps one.
  file(): string | undefined;
  // The active branch of the transcript, oldest first.
  branch(): Entry[];
  // Every transcript entry, when the harness exposes it.
  entries?: () => Entry[];
}

export type Level = 'info' | 'warning' | 'error';

// The terminal the human uses, when there is one.
export interface Ui {
  notify(message: string, level: Level): void;
  // Observe (never consume) terminal input; returns the unsubscribe function.
  onTerminalInput?: (listener: () => undefined) => () => void;
  // Text the human has typed but not sent.
  editorText(): string;
}

// What a hook may observe of the agent it runs in. Members are read when used, never earlier.
export interface HookContext {
  readonly cwd: string;
  readonly model?: { provider: string; id: string };
  // 'main' for the lane's own agent; anything else is a subagent.
  readonly agentKind: string;
  // A human-facing UI is attached.
  readonly interactive: boolean;
  // The harness's run mode ('tui' when interactive in a terminal).
  readonly mode?: string;
  readonly session: Session;
  readonly ui: Ui;
  idle(): boolean;
  pendingMessages(): boolean;
  // End this agent process.
  shutdown(): void;
}

// What a native tool may observe of the agent that calls it.
export interface ToolContext {
  readonly cwd: string;
  readonly signal?: AbortSignal;
  // Absent when the harness gives the tool no session.
  readonly session?: Session;
}

export type ToolResult = { content: { type: 'text'; text: string }[] };

// A native tool: a schema and a CLI client. The schema is built from the host's zod.
export interface ToolDefinition<Params = any> {
  name: string;
  label: string;
  description: string;
  parameters: z.ZodType<Params>;
  execute(params: Params, ctx: ToolContext): Promise<ToolResult> | ToolResult;
}

// The neutral events. Built-in tool names and inputs use the core's vocabulary: read, write, edit,
// apply_patch, ast_edit, ask, todo, with a `path` or `files` input (ADR-028 maps each harness onto it).
// `unmapped` marks a harness tool the registration has no core name for: the core cannot tell what it changes.
export type ToolCallEvent = { toolName: string; input: Record<string, any>; unmapped?: boolean };
export type ToolResultEvent = { toolName: string; content?: { type: string; text: string }[]; details?: unknown; isError?: boolean };
export type InputEvent = { text: string; source?: string; images?: unknown[] };
export type BeforeAgentStartEvent = { reason?: string; prompt?: string; images?: unknown[] };
export type AgentEndEvent = { messages: TurnMessage[]; willContinue?: boolean; awaitingAsyncWork?: boolean };

// A tool call is allowed unless a hook denies it.
export type ToolCallDecision = { action: 'deny'; reason: string };
// A user input is passed to the agent unless a hook handles it.
export type InputDecision = { action: 'handled' };

type Result<T> = T | void | Promise<T | void>;
type Hook<Event, Out = void> = (event: Event, ctx: HookContext) => Result<Out>;

export interface HookEvents {
  beforeToolCall: Hook<ToolCallEvent, ToolCallDecision>;
  afterToolResult: Hook<ToolResultEvent>;
  sessionStart: Hook<unknown>;
  userInput: Hook<InputEvent, InputDecision>;
  beforeAgentStart: Hook<BeforeAgentStartEvent>;
  agentStart: Hook<unknown>;
  agentEnd: Hook<AgentEndEvent>;
  // The session the agent is bound to stops being the one it started with, or ends.
  sessionSwitch: Hook<unknown>;
  sessionBranch: Hook<unknown>;
  sessionTree: Hook<unknown>;
  sessionClear: Hook<unknown>;
  sessionShutdown: Hook<unknown>;
}
export type HookEvent = keyof HookEvents;

export type Command = { description: string; handler(args: string, ctx: HookContext): Promise<void> | void };

// Where the core installs itself. Hooks of one event run in the order they were installed.
export interface Host {
  readonly zod: typeof z;
  registerTool<Params>(tool: ToolDefinition<Params>): void;
  on<E extends HookEvent>(event: E, handler: HookEvents[E]): void;
  // Names of the native tools this agent may call.
  activeTools(): string[];
  // Add a custom entry to the transcript.
  appendEntry(type: string, data: unknown): void;
  // Show a message of the given type and start a turn on it; absent when the harness cannot.
  readonly wake?: (type: string, content: string) => void;
  // The harness cannot start a turn once its agent stopped, so the factory wakes the lane by prompting its idle
  // Herdr pane instead (ADR-030). The decision to wake stays the core's; only the delivery differs.
  readonly paneWake?: boolean;
  // A slash command for the human; absent when the harness has none.
  readonly registerCommand?: (name: string, command: Command) => void;
}

export const deny = (reason: string): ToolCallDecision => ({ action: 'deny', reason });
export const handled: InputDecision = { action: 'handled' };
