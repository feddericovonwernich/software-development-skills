// Shell commands that are never the way to publish (ADR-045). This guides a lane to the command that checks; it is no
// sandbox, and a program that hides its command is not found here.
import { deny, type Host } from './host';
import { emit } from './records';
import { components } from './vocabulary';

// The simple commands of a shell text, as words with their quotes removed. Quoted text, comments and here-documents never
// start a command; what $(...) or backquotes run inside double quotes does.
export function commands(text: string): string[][] {
  const found: string[][] = [[]];
  const nested: string[] = [];
  const documents: { end: string; tabs: boolean }[] = [];
  let word: string | undefined;
  const endWord = () => { if (word !== undefined) found.at(-1)!.push(word); word = undefined; };
  const endCommand = () => { endWord(); if (found.at(-1)!.length) found.push([]); };
  for (let i = 0; i < text.length; i++) {
    const char = text[i]!;
    if (char === "'") {
      const end = text.indexOf("'", i + 1);
      word = (word ?? '') + text.slice(i + 1, end < 0 ? undefined : end);
      i = end < 0 ? text.length : end;
    } else if (char === '"') {
      word ??= '';
      for (i++; i < text.length && text[i] !== '"'; i++) {
        const inner = text[i] === '`' || (text[i] === '$' && text[i + 1] === '(') ? substitution(text, i) : undefined;
        if (inner) { nested.push(inner.text); i = inner.end; continue; }
        if (text[i] === '\\' && i + 1 < text.length) i++;
        word += text[i];
      }
    } else if (char === '\\') {
      if (text[++i] !== '\n') word = (word ?? '') + (text[i] ?? '');
    } else if (char === '#' && word === undefined) {
      while (i + 1 < text.length && text[i + 1] !== '\n') i++;
    } else if (char === '<' && text[i + 1] === '<' && text[i + 2] !== '<') {
      const mark = /^<<(-?)[ \t]*(?:'([^']*)'|"([^"]*)"|([^\s;&|<>()]+))/.exec(text.slice(i));
      if (!mark) continue;
      endWord();
      documents.push({ end: mark[2] ?? mark[3] ?? mark[4]!.replaceAll('\\', ''), tabs: mark[1] === '-' });
      i += mark[0].length - 1;
    } else if (char === '\n') {
      endCommand();
      for (const document of documents.splice(0)) {
        for (let line: string | undefined; line !== document.end && i < text.length;) {
          const next = text.indexOf('\n', i + 1);
          line = text.slice(i + 1, next < 0 ? undefined : next);
          if (document.tabs) line = line.replace(/^\t+/, '');
          i = next < 0 ? text.length : next;
        }
      }
    } else if (/[;&|()`]/.test(char)) endCommand();
    else if (/\s/.test(char)) endWord();
    else word = (word ?? '') + char;
  }
  endWord();
  return [...found.filter(words => words.length).flatMap(unwrapped), ...nested.flatMap(commands)];
}

// The command that $(...) or backquotes run from here, and where it ends.
function substitution(text: string, start: number): { text: string; end: number } {
  if (text[start] === '`') {
    const end = text.indexOf('`', start + 1);
    return { text: text.slice(start + 1, end < 0 ? undefined : end), end: end < 0 ? text.length : end };
  }
  let depth = 0;
  for (let i = start + 1; i < text.length; i++) {
    if (text[i] === '(') depth++;
    else if (text[i] === ')' && !--depth) return { text: text.slice(start + 2, i), end: i };
  }
  return { text: text.slice(start + 2), end: text.length };
}

const name = (word: string | undefined) => word?.split('/').at(-1) ?? '';

// What only starts another command: the shell's own words, and programs with the options of theirs that take a value.
const KEYWORDS = ['if', 'then', 'elif', 'else', 'while', 'until', 'do', '!', '{', '$', 'time'];
const LAUNCHERS: Record<string, string[]> = {
  env: ['-u', '-C', '-S', '--unset', '--chdir'], command: [], exec: ['-a'], nohup: [], nice: ['-n'],
  sudo: ['-u', '-g', '-C', '-h', '-p', '-D'], timeout: ['-k', '-s', '--kill-after', '--signal'],
};

function unwrapped(words: string[]): string[][] {
  let rest = words;
  for (;;) {
    const program = name(rest[0]);
    if (/^\w+=/.test(rest[0] ?? '') || KEYWORDS.includes(program)) rest = rest.slice(1);
    else if (Object.hasOwn(LAUNCHERS, program)) {
      rest = past(rest, LAUNCHERS[program]!);
      if (program === 'timeout') rest = rest.slice(1);
    } else break;
  }
  const script = ['sh', 'bash', 'zsh', 'dash'].includes(name(rest[0])) ? rest.findIndex(word => /^-\w*c$/.test(word)) : -1;
  return script > 0 && rest[script + 1] ? commands(rest[script + 1]!) : [rest];
}

// The words after a program and the options that come before its next argument.
function past(words: string[], valued: string[]): string[] {
  let i = 1;
  while (words[i]?.startsWith('-')) i += valued.includes(words[i]!) ? 2 : 1;
  return words.slice(i);
}

export type Finding = 'merge' | 'force_push' | 'protection' | 'push' | 'pull_request';

export function publication(words: string[]): Finding | undefined {
  if (words.includes('--help')) return;
  if (name(words[0]) === 'git') {
    const [action, ...args] = past(words, ['-C', '-c', '--git-dir', '--work-tree', '--namespace']);
    if (action !== 'push' || args.some(arg => arg === '--dry-run' || /^-[a-zA-Z]*n/.test(arg))) return;
    const forced = args.some(arg => /^--(?:force|mirror)/.test(arg) || /^-[a-zA-Z]*f/.test(arg) || /^\+./.test(arg));
    return forced ? 'force_push' : 'push';
  }
  if (name(words[0]) !== 'gh') return;
  const repository = ['-R', '--repo'];
  const [area, ...after] = past(words, repository);
  if (area === 'pr') {
    const [action] = past([area, ...after], repository);
    return action === 'merge' ? 'merge' : action === 'create' && !after.includes('--dry-run') ? 'pull_request' : undefined;
  }
  return area === 'api' ? request(after) : undefined;
}

// What a request to GitHub's API would do.
function request(args: string[]): Finding | undefined {
  const text = args.join(' ');
  if (/\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch)\b/.test(text)) return 'merge';
  if (/\b(?:create|update|delete)(?:BranchProtectionRule|RepositoryRuleset)\b/.test(text)) return 'protection';
  const method = args.map((arg, i) => /^(?:-X|--method)$/.test(arg) ? args[i + 1] : /^(?:-X|--method=)(\w+)$/.exec(arg)?.[1]).find(Boolean);
  const writes = method ? !['GET', 'HEAD'].includes(method.toUpperCase()) : args.some(arg => /^(?:-[fF]|--field|--raw-field|--input)/.test(arg));
  if (!writes) return;
  const path = args.find(arg => /(?:^|\/)repos\//.test(arg)) ?? '';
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

// Who publishes instead, for a lane that does not publish with Git: a worker never does, and the owner of a ticket that a
// factory run dispatched, which has a pinned record, uses the command. A standalone run answers to its own user.
function publisher(found: Finding, component: string): string | undefined {
  if (component === components.worker) return 'The ticket owner publishes this branch. Leave your work in the checkout and submit your outcome.';
  const record = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD ?? '';
  if (component !== components.ticket_orchestrator || !/(?:^|\/)delivery\.json$/.test(record)) return;
  return `Use \`factory publish ${found === 'push' ? 'push' : 'pull-request'} ${record}\`, which asks the owner's permission and checks what leaves.`;
}

export function installPublicationGuard(host: Host, component: string) {
  host.on('beforeToolCall', event => {
    if (event.toolName !== 'bash' || typeof event.input.command !== 'string') return;
    for (const words of commands(event.input.command)) {
      const found = publication(words);
      const remedy = found && (remedies[found] || publisher(found, component));
      if (!remedy) continue;
      emit('write_denied', { component, tool: event.toolName, reason_code: `publication_${found}` });
      return deny(remedy);
    }
  });
}
