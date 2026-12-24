// Shell commands that are never the way to publish (ADR-045). This guides a lane to the command that checks; it is no
// sandbox, and a program that hides its command is not found here.
import { deny, type Host } from './host';
import { emit } from './records';
import { components } from './vocabulary';

// The simple commands of a shell text, as words with their quotes removed. Quoted text, comments and here-documents never
// start a command, except where the shell runs them: $(...) and backquotes in double quotes or in an unquoted here-document,
// and a here-document or here-string that a shell reads.
export function commands(text: string): string[][] {
  const found: string[][] = [[]];
  const nested: string[] = [];
  const piped = new Set<string[]>();  // The commands that read what the one before them writes.
  const documents: { end: string; tabs: boolean; quoted: boolean; reader: string[] }[] = [];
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
    } else if (text.startsWith('((', i) && text.includes('))', i)) {
      const end = text.indexOf('))', i) + 1;  // Arithmetic, where << shifts. It can still run a command.
      nested.push(...substitutions(text.slice(i + 2, end - 1)));
      i = end;
    } else if (text.startsWith('<<<', i)) {
      endWord();
      found.at(-1)!.push('<<<');
      i += 2;
    } else if (text.startsWith('<<', i)) {
      const mark = /^<<(-?)[ \t]*(?:'([^']*)'|"([^"]*)"|([^\s;&|<>()]+))/.exec(text.slice(i));
      if (!mark) continue;
      endWord();
      documents.push({ end: mark[2] ?? mark[3] ?? mark[4]!.replaceAll('\\', ''), tabs: mark[1] === '-',
        quoted: mark[4] === undefined || mark[4].includes('\\'), reader: found.at(-1)! });
      i += mark[0].length - 1;
    } else if (char === '\n') {
      endCommand();
      for (const document of documents.splice(0)) {
        const lines: string[] = [];
        for (let line: string | undefined; line !== document.end && i < text.length;) {
          const next = text.indexOf('\n', i + 1);
          line = text.slice(i + 1, next < 0 ? undefined : next);
          if (document.tabs) line = line.replace(/^\t+/, '');
          if (line !== document.end) lines.push(line);
          i = next < 0 ? text.length : next;
        }
        if (!document.quoted) nested.push(...substitutions(lines.join('\n')));
        // The command that opens it can also hand it on: cat <<EOF | bash.
        const after = found.slice(found.indexOf(document.reader) + 1);
        const other = after.findIndex(words => !piped.has(words));
        const readers = [document.reader, ...after.slice(0, other < 0 ? undefined : other)];
        if (readers.some(words => SHELLS.includes(name(launched(words)[0])))) nested.push(lines.join('\n'));
      }
    } else if (/[;&|()`]/.test(char)) {
      endCommand();
      if (char === '|' && text[i + 1] !== '|' && text[i - 1] !== '|') piped.add(found.at(-1)!);
    }
    else if (/\s/.test(char)) endWord();
    else word = (word ?? '') + char;
  }
  endWord();
  return [...found.filter(words => words.length).flatMap(unwrapped), ...nested.flatMap(commands)];
}

// What $(...) and backquotes run in a text where the shell expands them.
function substitutions(text: string): string[] {
  const found: string[] = [];
  for (let i = 0; i < text.length; i++) {
    if (text[i] === '\\') i++;
    else if (text[i] === '`' || text.startsWith('$(', i)) {
      const inner = substitution(text, i);
      found.push(inner.text);
      i = inner.end;
    }
  }
  return found;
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
const SHELLS = ['sh', 'bash', 'zsh', 'dash'];
const KEYWORDS = ['if', 'then', 'elif', 'else', 'while', 'until', 'do', '!', '{', '$', 'time'];
const LAUNCHERS: Record<string, string[]> = {
  env: ['-u', '-C', '-S', '--unset', '--chdir'], command: [], exec: ['-a'], nohup: [], nice: ['-n'],
  sudo: ['-u', '-g', '-C', '-h', '-p', '-D'], timeout: ['-k', '-s', '--kill-after', '--signal'],
};

// The words of the command itself, after what only starts it.
function launched(words: string[]): string[] {
  let rest = words;
  for (;;) {
    const program = name(rest[0]);
    if (/^\w+=/.test(rest[0] ?? '') || KEYWORDS.includes(program)) rest = rest.slice(1);
    else if (Object.hasOwn(LAUNCHERS, program)) {
      rest = past(rest, LAUNCHERS[program]!);
      if (program === 'timeout') rest = rest.slice(1);
    } else return rest;
  }
}

function unwrapped(words: string[]): string[][] {
  // A here-string may stand before its command.
  const rest = launched(words[0] === '<<<' ? [...words.slice(2), ...words.slice(0, 2)] : words);
  const script = SHELLS.includes(name(rest[0])) ? rest.findIndex(word => /^-\w*c$|^<<<$/.test(word)) : -1;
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
    // Its --dry-run may still push the branch.
    return action === 'merge' ? 'merge' : action === 'create' ? 'pull_request' : undefined;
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
