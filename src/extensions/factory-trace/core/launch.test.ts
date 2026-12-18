import { expect, test } from 'bun:test';
import { checkModel, modelId } from './launch';
import { reviewerA, retryUpgradeModel } from '../../../../resources/factory-models.json';

// ADR-034: a reserved upgrade may be a Claude Code id; the launch accepts it and refuses only a conflicting request.
test('a reserved model on either harness launches, and a conflicting request is refused', async () => {
  for (const id of [retryUpgradeModel.omp, retryUpgradeModel.claude, 'local/small']) expect(modelId.test(id)).toBe(true);
  for (const id of ['opus', 'claude opus', 'Claude-opus-5-5', 'gpt-6.2-sol', 'local/\ufeffsmall']) expect(modelId.test(id)).toBe(false);
  await checkModel(undefined, 'reviewerA', retryUpgradeModel.claude);
  await checkModel(retryUpgradeModel.claude, 'reviewerA', retryUpgradeModel.claude);
  await checkModel(reviewerA.model, 'reviewerA');
  await expect(checkModel(reviewerA.model, 'reviewerA', retryUpgradeModel.claude)).rejects.toThrow('factory routing');
  await expect(checkModel(undefined, 'reviewerA', 'opus')).rejects.toThrow('Invalid reserved model id');
});
