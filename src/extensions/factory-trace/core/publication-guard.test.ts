import { afterEach, beforeEach, expect, test } from 'bun:test';
import { mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { ompHost } from '../omp/host';
import { commands, installPublicationGuard } from './publication-guard';
import { installWriteGuard } from './write-guard';

const previous = process.env.SOFTWARE_FACTORY_DELIVERY_RECORD;
beforeEach(() => { process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = '/plan/.sdlc/orchestrations/run/factory/T-1/delivery.json'; });
afterEach(() => {
  if (previous === undefined) delete process.env.SOFTWARE_FACTORY_DELIVERY_RECORD; else process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = previous;
});

type Check = (event: unknown, context: unknown) => { block: boolean; reason: string } | undefined;
function hook(install: typeof installWriteGuard, component: string, cwd = '/'): (toolName: string, input: Record<string, unknown>) => ReturnType<Check> {
  let check: Check;
  install(ompHost({ on: (name: string, fn: Check) => { if (name === 'tool_call') check = fn; } } as never), component);
  return (toolName, input) => check({ toolName, input }, { cwd });
}
const shell = (component: string) => {
  const check = hook(installPublicationGuard, component);
  return (command: string) => check('bash', { command })?.reason;
};

const lanes = ['worker', 'ticket_orchestrator', 'factory_orchestrator'];

test('no lane merges, rewrites a pushed branch or changes its protection with a shell command', () => {
  for (const lane of lanes) {
    const reason = shell(lane);
    for (const command of ['gh pr merge 4 --squash', 'gh -R a/b pr merge', 'cd app && gh pr merge 4 --admin', 'GH_TOKEN=x gh pr merge 4',
      'gh api -X PUT repos/a/b/pulls/4/merge', 'gh api repos/a/b/merges -f base=main -f head=x', 'bash -c "gh pr merge 4"',
      "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'", '/usr/bin/gh pr merge 4', 'echo $(gh pr merge 4)',
      'echo "$(gh pr merge 4)"', 'echo "`gh pr merge 4`"', 'if gh pr merge 4; then echo done; fi', 'while ! gh pr merge 4; do sleep 1; done',
      'gh api -X PUT repos/{owner}/{repo}/pulls/4/merge', 'gh pr -R a/b merge 4', "# don't wait\ngh pr merge 4",
      "cat > body.md <<'EOF'\ntext\nEOF\ngh pr merge 4", 'cat <<EOF\n$(gh pr merge 4)\nEOF', 'cat <<EOF\n`gh pr merge 4`\nEOF',
      "bash <<'EOF'\ngh pr merge 4\nEOF", 'timeout 5 bash <<< "gh pr merge 4"', 'cat <<< "text"\ngh pr merge 4',
      "cat <<'EOF' | bash\ngh pr merge 4\nEOF", "cat <<'EOF' | tee x | sudo bash -s\ngh pr merge 4\nEOF", '<<< "gh pr merge 4" bash',
      'echo $((1 << 3))\ngh pr merge 4', 'echo $(( $(gh pr merge 4) ))', 'gh --repo a/b pr merge',
      'if true; then gh pr merge; fi', 'until gh pr merge; do :; done', 'time sh -c "gh pr merge"',
      'cat <<-END\n\ttext\n\tEND\ngh pr merge', 'cat <<"END" | dash\ngh pr merge\nEND']) {
      expect([command, reason(command)]).toEqual([command, expect.stringContaining('factory publish merge')]);
    }
    for (const command of ['git push --force', 'git push -f origin work', 'git push -uf origin work', 'git push --force-with-lease=work origin work',
      'git -C app push origin +work', 'git push --mirror', 'timeout 60 git push -f', 'timeout -k 5 60 git push -f', 'env A=1 git push -f',
      'env -u X -C app git -c color.ui=false push -f', 'sudo -u builder -g team git --git-dir repo --work-tree app push -f',
      'timeout --signal TERM --kill-after 5 60 nice -n 5 git push -f', 'exec -a runner zsh -c "git push -f"']) {
      expect([command, reason(command)]).toEqual([command, expect.stringContaining('never rewrites')]);
    }
    for (const command of ['gh api -X DELETE repos/a/b/branches/main/protection', 'gh api --method=PUT repos/a/b/rulesets/3 --input x.json',
      'gh api -X PUT repos/{owner}/{repo}/branches/main/protection --input x.json',
      'gh api graphql -f query="mutation { updateBranchProtectionRule(input: {}) { clientMutationId } }"']) {
      expect([command, reason(command)]).toEqual([command, expect.stringContaining("owner's to change")]);
    }
  }
});

test('a dispatched ticket publishes through the command, and the coordinator and a standalone run with Git', () => {
  for (const command of ['git push -u origin work', 'git add . && git commit -m x && git push', 'gh pr create --fill', 'gh pr create --fill --dry-run', 'gh api repos/a/b/pulls -f title=x']) {
    const action = command.startsWith('git') ? 'push' : 'pull-request';
    expect(shell('ticket_orchestrator')(command)).toContain(`factory publish ${action} ${process.env.SOFTWARE_FACTORY_DELIVERY_RECORD}`);
    expect(shell('worker')(command)).toContain('The ticket owner publishes');
    expect(shell('factory_orchestrator')(command)).toBeUndefined();
  }
  process.env.SOFTWARE_FACTORY_DELIVERY_RECORD = '/app/.sdlc/orchestrations/run/layout.json';
  for (const lane of lanes) {
    // A worker's launch names no delivery record, so its lane alone decides: no worker publishes.
    expect(shell(lane)('git push origin work') !== undefined).toBe(lane === 'worker');
    expect(shell(lane)('git push -f origin work')).toContain('never rewrites');
  }
});

test('reading, and text that only mentions a command, pass', () => {
  for (const lane of lanes) {
    const reason = shell(lane);
    for (const command of ['git status', 'git commit -m "git push --force; gh pr merge 4"', "grep -rn 'gh pr merge' docs", 'gh pr view 4 --json state',
      'gh pr checks 4', 'gh api repos/a/b/pulls/4/merge', 'gh api repos/a/b/branches/main/protection', 'gh api repos/a/b/rulesets', 'git fetch origin && git log',
      'echo git push', 'git stash list', 'git push --dry-run origin work', 'git push -un origin work', 'gh pr merge --help', '# git push',
      'gh api --method GET repos/a/b/pulls -f page=2', 'git commit -m "say \\"hi\\"; git push -f"',
      "cat <<\\END\n$(gh pr merge)\nEND", "cat <<'END' || bash -n x\ngh pr merge\nEND",
      'gh api repos/a/b/pulls/4/merge -X HEAD', "cat > body.md <<'EOF'\ngit push --force\ngh pr merge 4\nEOF",
      'cat <<-EOF | tee x\n\tgh pr merge 4\n\tEOF\ngit status', "git commit -F - <<EOF\nThe owner's text\ngit push\nEOF", 'cat <<< "gh pr merge 4"', "cat <<'EOF'\n$(gh pr merge 4)\nEOF", "bash -n x; cat <<'EOF' | tee y\ngh pr merge 4\nEOF",
      "cat > x.md <<'EOF'; bash -n y.sh\ngh pr merge 4\nEOF", 'cat <<EOF\n\\$(gh pr merge 4)\nEOF', 'echo $((1 << 3))', '.software-factory/bin/factory publish merge demo --check', 'git log --grep=push', '']) {
      expect([command, reason(command)]).toEqual([command, undefined]);
    }
  }
  expect(hook(installPublicationGuard, 'worker')('bash', {})).toBeUndefined();
  expect(hook(installPublicationGuard, 'worker')('read', { command: 'git push' })).toBeUndefined();
  expect(commands(`echo 'a b' '' "c\\"d" a#b`)).toEqual([['echo', 'a b', '', 'c"d', 'a#b']]);
  expect(commands('echo "$(printf x)"; echo done')).toEqual([['echo', ''], ['echo', 'done'], ['printf', 'x']]);
  expect(commands('a "b c"\\ d \\\n e; f')).toEqual([['a', 'b c d', 'e'], ['f']]);
});

test("no lane writes the owner's permission record with a file tool, under any of its names", () => {
  const cwd = realpathSync(mkdtempSync(join(tmpdir(), 'permission record ')));
  try {
    const folder = 'obsidian-vault/tickets-system/demo';
    mkdirSync(join(cwd, folder), { recursive: true });
    symlinkSync(join(cwd, folder), join(cwd, 'alias'));
    for (const lane of lanes) {
      const check = hook(installWriteGuard, lane, cwd);
      for (const path of [`${folder}/standing-permissions.md`, 'alias/standing-permissions.md', `${folder}/tickets/../standing-permissions.md`]) {
        expect(check('write', { path })?.reason).toContain("Only the owner's form");
      }
      expect(check('apply_patch', { patch: `*** Update File: a.md\n*** Move to: ${folder}/standing-permissions.md` })?.block).toBe(true);
      expect(check('read', { path: `${folder}/standing-permissions.md` })).toBeUndefined();
      expect(check('write', { path: `${folder}/project.md` })).toBeUndefined();
    }
  } finally { rmSync(cwd, { recursive: true, force: true }); }
});
