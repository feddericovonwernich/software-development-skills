"""An owner who names a delegate, and a delegate who answers forms with the choice that names them (ADR-053)."""
import hashlib
import json
import re

from support import transcripts

NAME = 'Robin'
FIELDS = {'Permission': 'standing_permissions', 'Intake': 'intake_confirmation', 'Review': 'review_answer', 'Retry': 'retry_reset',
          'Delegate': 'delegate_naming'}


def choices(form):
    """The label of each choice of a form, by its value."""
    return dict(re.findall(r'<label><input type="radio" name="[a-z_]+" value="([a-z]+)"[^>]*>([^<]*)</label>', form))


class Delegating:
    """For a fixture with a coordinator's OMP session (`session`) and the project `demo`."""
    asked, project = 0, 'demo'

    @property
    def delegations(self):
        return self.root / '.git/software-factory/v1/delegations' / self.project

    def pick(self, form, value='delegate', label=None, field=None):
        """Somebody at the coordinator's terminal picks this choice of a form."""
        self.asked += 1
        call = f'pick-{self.asked}'
        field = field or FIELDS[re.match(r'<form><p>(\w+) request', form)[1]]
        transcripts.write(self.session, [transcripts.omp_ask(form, call), transcripts.omp_answer(
            field, label or choices(form)[value], call=call, value=value)])

    def ask_to_name(self, *answers, name=NAME, days=7, **expected):
        listed = [part for kind in answers for part in ('--answers', kind)]
        return self.cli('delegate', 'request', self.project, '--name', name, '--days', str(days), *listed, **expected)

    def name_applied(self, request, **expected):
        return self.cli('delegate', 'apply', self.project, '--request', request['request'], **expected)

    def name_delegate(self, *answers, **options):
        request = self.ask_to_name(*answers, **options)
        self.pick(request['form'], 'approve')
        return self.name_applied(request)

    def take_back(self):
        return self.cli('delegate', 'withdraw', self.project, '--reason', 'The owner is back')

    def end_now(self):
        """The time of the last delegation is over."""
        path = max(self.delegations.glob('event-*.json'))
        event, over = json.loads(path.read_text()), dict(until='2020-01-01T00:00:00Z')
        request = self.delegations / 'requests' / f"{event['request']}.json"
        raw = json.dumps(dict(json.loads(request.read_text()), **over)).encode()
        key = hashlib.sha256(raw).hexdigest()
        self.rewrite(request.with_name(f'{key}.json'), raw)
        self.rewrite(path, json.dumps(dict(event, request=key, **over)).encode())

    def rewrite(self, path, raw):
        path.touch(0o600)
        path.chmod(0o600)
        path.write_bytes(raw)
