"""Producer dispatches for matrix tests and code, and staged slice rounds."""
from support.closure_reviews import ClosureReviews


class ClosureDispatch(ClosureReviews):
    def matrix_dispatch(self, number, *, scope='ticket', status=0, role='author'):
        path = self.factory('round', 'create', self.record, 'tests', str(number), '--scope', scope,
                            '--decision', 'Produce tests', '--binding', 'a' * 64)['round']
        body = self.root / 'test-task.md'
        body.write_text('Check empty counts against approved design.')
        return self.factory('dispatch', 'prepare', path, role, '--assignment', f'matrix-{number}',
                            '--attempt', '1', '--writer', 'test-worker', '--body', body, status=status)

    def code_dispatch(self, number, writer='worker', status=0, prerequisite='compile', role='author', violation=None):
        path = self.factory('round', 'create', self.record, 'code', str(number),
                            '--decision', 'Implement', '--binding', 'a' * 64)['round']
        return self.factory('dispatch', 'prepare', path, role, '--assignment', f'writer-{number}',
                            '--attempt', str(number), '--writer', writer, '--body', self.root / 'body.md',
                            '--prerequisite', prerequisite, status=int(bool(status or violation)),
                            violation=violation)

    def staged_rounds(self, architecture):
        rounds = [architecture, self.review('tests', 'plan')]
        proofs = {}
        for scope, base, head in (('slice-01', self.base, self.first), ('slice-02', self.first, self.head)):
            before = self.bind(scope + '-baseline', base, f'{base} setup passed; expected count missing\n')
            after = self.bind(scope + '-candidate', head, f'{head} setup and behavior passed\n')
            assertion = self.retain(scope + '-test.py', 'assert count([]) == 0\n' if scope == 'slice-02'
                                    else 'assert count([1]) == 1\n')
            before[0].update(artifact=[assertion], technical_artifact=assertion['path'])
            rounds.append(self.review('tests', scope, inputs=before))
            if scope == 'slice-01':
                producer = self.factory('round', 'create', self.record, 'code', '1', '--scope', scope,
                                        '--decision', 'Implement slice', '--binding', 'a' * 64)['round']
                self.factory('dispatch', 'prepare', producer, 'fixer', '--assignment', 'bad-owner',
                             '--writer', 'orchestrator', '--attempt', '1', '--body', self.root / 'body.md', status=1)
            after[0]['baseline_revision'] = base
            rounds.append(self.review('code', scope, inputs=after, revision=head, prerequisite='implement-' + scope))
            proofs[scope] = {
                'baseline': 'red', 'baseline_revision': base, 'revision': head,
                'baseline_status': 'passed', 'baseline_setup_status': 'passed',
                'setup_status': 'passed', 'behavior_status': 'passed',
                'baseline_evidence': before[1]['path'], 'baseline_setup_evidence': before[1]['path'],
                'setup_evidence': after[1]['path'], 'behavior_evidence': after[1]['path'],
            }
        staged = {'staged': True, 'slices': list(proofs), 'slice_proofs': proofs,
                  'baseline': 'not_applicable', 'baseline_revision': self.base}
        self.rerun('cumulative')
        return rounds, staged
