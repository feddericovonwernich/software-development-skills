// Shell commands that are never the way to publish (ADR-045). This guides a lane to the command that checks; it is no
// sandbox, and a program that hides its command is not found here.
import { deny, type Host } from './host';
import { emit } from './records';
import { components } from './vocabulary';

// The simple commands of a shell line, as words with their quotes removed. Text inside quotes never splits.
export function commands(line: string): string[][] {
  const found: string[][] = [[]];
  let word: string | undefined;
  const end = () => { if (word !== undefined) found.at(-1)!.push(word); word = undefined; };
  for (let i = 0; i < line.length; i++) {
    const char = line[i]!;
    if (char === "'" || char === '"') {
      const quote = char;
      word ??= '';
      for (i++; i < line.length && line[i] !== quote; i++) {
        if (quote === '"' && line[i] === '\\' && i + 1 < line.length) i++;
        word += line[i];
      }
    } else if (char === '\\') {
      if (line[++i] !== '\n') word = (word ?? '') + (line[i] ?? '');
    } else if (/[\n;&|(){}`]/.test(char)) {
      end();
      if (found.at(-1)!.length) found.push([]);
    } else if (/\s/.test(char)) end();
    else word = (word ?? '') + char;
  }
  end();
  return found.filter(words => words.length).flatMap(unwrapped);
}

const name = (word: string | undefined) => word?.split('/').at(-1) ?? '';

// Without what only starts another command: assignments, `env`, `command`, `timeout 5`, and a shell's -c text.
function unwrapped(words: string[]): string[][] {
  let rest = words;
  for (;;) {
    if (/^\w+=/.test(rest[0] ?? '') || rest[0] === '$') rest = rest.slice(1);
    else if (['env', 'command', 'exec', 'nohup', 'time', 'sudo', 'then', 'do', 'else', '!'].includes(name(rest[0]))) {
      rest = rest.slice(1);
      while (rest[0]?.startsWith('-')) rest = rest.slice(1);
    } else if (name(rest[0]) === 'timeout') {
      rest = rest.slice(1);
      while (rest[0]?.startsWith('-')) rest = rest.slice(1);
      rest = rest.slice(1);
    } else break;
  }
  const script = ['sh', 'bash', 'zsh', 'dash'].includes(name(rest[0])) ? rest.findIndex(word => /^-\w*c$/.test(word)) : -1;
  return script > 0 && rest[script + 1] ? commands(rest[script + 1]!) : [rest];
}

// The arguments of a program from its subcommand on, past the options that come before it.
function subcommand(words: string[], valued: string[]): string[] {
  let i = 1;
  while (words[i]?.startsWith('-')) i += valued.includes(words[i]!) ? 2 : 1;
  return words.slice(i);
}

export type Finding = 'merge' | 'force_push' | 'protection' | 'push' | 'pull_request';

export function publication(words: string[]): Finding | undefined {
  if (name(words[0]) === 'git') {
    const [action, ...args] = subcommand(words, ['-C', '-c', '--git-dir', '--work-tree', '--namespace']);
    if (action !== 'push') return;
    const forced = args.some(arg => /^--(?:force|mirror)/.test(arg) || /^-[a-zA-Z]*f/.test(arg) || /^\+./.test(arg));
    return forced ? 'force_push' : 'push';
  }
  if (name(words[0]) !== 'gh') return;
  const [area, action, ...args] = subcommand(words, ['-R', '--repo']);
  if (area === 'pr') return action === 'merge' ? 'merge' : action === 'create' ? 'pull_request' : undefined;
  if (area !== 'api') return;
  const all = [action ?? '', ...args];
  const text = all.join(' ');
  if (/\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch)\b/.test(text)) return 'merge';
  if (/\b(?:create|update|delete)(?:BranchProtectionRule|RepositoryRuleset)\b/.test(text)) return 'protection';
  const method = all.map((arg, i) => /^(?:-X|--method)$/.test(arg) ? all[i + 1] : /^(?:-X|--method=)(\w+)$/.exec(arg)?.[1]).find(Boolean);
  const writes = method ? method.toUpperCase() !== 'GET' : all.some(arg => /^(?:-[fF]|--field|--raw-field|--input)/.test(arg));
  if (!writes) return;
  const path = all.find(arg => /(?:^|\/)repos\//.test(arg)) ?? '';
  if (/\/pulls\/[^/]+\/merge\b|\/merges\b/.test(path)) return 'merge';
  if (/\/branches\/.+\/protection\b|\/rulesets\b/.test(path)) return 'protection';
  if (/\/pulls\/?$/.test(path)) return 'pull_request';
}

const remedies: Record<Finding, string> = {
  merge: 'Only `factory publish merge` merges, from the coordinator, once it has checked the owner\'s permission, the reviewed content and the checks. Otherwise the owner merges on GitHub.',
  force_push: 'The factory never rewrites a pushed branch. Add a commit, or ask the owner.',
  protection: 'Branch protection and rulesets are the owner\'s to change.',
  push: '',
  pull_request: '',
};

export function installPublicationGuard(host: Host, component: string) {
  host.on('beforeToolCall', event => {
    if (event.toolName !== 'bash' || typeof event.input.command !== 'string') return;
    // A ticket that a factory run dispatched has a pinned record; a standalone run answers to its own user.
    const dispatched = /(?:^|\/)delivery\.json$/.test(process.env.SOFTWARE_FACTORY_DELIVERY_RECORD ?? '');
    for (const words of commands(event.input.command)) {
      const found = publication(words);
      if (!found) continue;
      let remedy = remedies[found];
      if (!remedy) {
        if (!dispatched || component === components.factory_orchestrator) continue;
        const command = found === 'push' ? 'push' : 'pull-request';
        remedy = component === components.ticket_orchestrator
          ? `Use \`factory publish ${command} ${process.env.SOFTWARE_FACTORY_DELIVERY_RECORD}\`, which asks the owner's permission and checks what leaves.`
          : 'The ticket owner publishes this branch. Leave your work in the checkout and submit your outcome.';
      }
      emit('write_denied', { component, tool: event.toolName, reason_code: `publication_${found}` });
      return deny(remedy);
    }
  });
}
