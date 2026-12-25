import { expect, test } from 'bun:test';
import { checkModel, checkTicketModel, harnessEnv, modelId } from './launch';
import { reviewerA, reviewerB, retryUpgradeModel, ticketOrchestrator } from '../../../../resources/factory-models.json';

// ADR-034: a reserved upgrade may be a Claude Code id; the launch accepts it and refuses only a conflicting request.
test('a reserved model on either harness launches, and a conflicting request is refused', async () => {
  for (const id of [retryUpgradeModel.omp, retryUpgradeModel.claude, 'local/small']) expect(modelId.test(id)).toBe(true);
  for (const id of ['opus', 'claude opus', 'Claude-opus-5-5', 'gpt-6.2-sol', 'local/\ufeffsmall']) expect(modelId.test(id)).toBe(false);
  await checkModel(undefined, 'reviewerA', retryUpgradeModel.claude);
  await checkModel(retryUpgradeModel.claude, 'reviewerA', retryUpgradeModel.claude);
  await checkModel(reviewerA.model, 'reviewerA');
  await checkModel(reviewerB, 'reviewerB');
  await expect(checkModel(reviewerA.model, 'reviewerB')).rejects.toThrow('factory routing');
  await expect(checkModel(reviewerA.model, 'reviewerA', retryUpgradeModel.claude)).rejects.toThrow('factory routing');
  await expect(checkModel(undefined, 'reviewerA', 'opus')).rejects.toThrow('Invalid reserved model id');
});

// ADR-034: only a replacement the factory upgrades may run the upgrade target of the ticket seat's harness.
test('a ticket orchestrator runs its seat model, or its harness upgrade target on a replacement', async () => {
  const below = { ticketOrchestrator: 'openai-codex/gpt-6-luna',
    retryUpgradeModel: { omp: 'openai-codex/gpt-6.2-sol', claude: 'claude-opus-5-5' } };
  await checkTicketModel(undefined, '1', below);
  await checkTicketModel(ticketOrchestrator, '1');
  await checkTicketModel('openai-codex/gpt-6-luna', '1', below);
  await expect(checkTicketModel('openai-codex/gpt-6.2-sol', '1', below)).rejects.toThrow('factory routing');
  await checkTicketModel('openai-codex/gpt-6.2-sol', '2', below);
  for (const model of ['claude-opus-5-5', 'openai-codex/gpt-6.3-astra']) {
    await expect(checkTicketModel(model, '2', below)).rejects.toThrow('factory routing');
  }
  // One upgrade id is the target only of the harness that runs it.
  const claude = { ticketOrchestrator: { harness: 'claude', model: 'claude-sonnet-5-5' }, retryUpgradeModel: 'openai-codex/gpt-6.2-sol' };
  await expect(checkTicketModel('openai-codex/gpt-6.2-sol', '2', claude)).rejects.toThrow('factory routing');
  await checkTicketModel('claude-opus-5-5', '2', { ...claude, retryUpgradeModel: { claude: 'claude-opus-5-5' } });
  // An OMP provider may start with `claude-`: its provider/model id is still OMP's target.
  const proxy = { ticketOrchestrator: 'openai-codex/gpt-6-luna', retryUpgradeModel: 'claude-proxy/sol' };
  await checkTicketModel('claude-proxy/sol', '2', proxy);
  await expect(checkTicketModel('claude-proxy/sol', '1', proxy)).rejects.toThrow('factory routing');
  // An object entry under the wrong harness's key is no target, before any claim or handover.
  const misplaced = { ticketOrchestrator: 'openai-codex/gpt-6-luna', retryUpgradeModel: { omp: 'claude-opus-5-5' } };
  await expect(checkTicketModel('claude-opus-5-5', '2', misplaced)).rejects.toThrow('factory routing');
});

test('lane environment defaults only an absent harness and refuses malformed launch values', () => {
  expect(harnessEnv(undefined)).toBe('SOFTWARE_FACTORY_HARNESS=omp');
  expect(harnessEnv('claude')).toBe('SOFTWARE_FACTORY_HARNESS=claude');
  for (const invalid of [null, '', 'two words', ['omp']]) expect(() => harnessEnv(invalid)).toThrow('Invalid lane harness');
});
