"""VF-107–109: independently corroborate live recovery from a settled contextual host loss.

The registry of the review recovery scenarios and what they share: their customer inputs and the evidence
they write. `review_loss` holds the live loss (VF-107) and `review_history` the synthetic cross-boot
predecessors (VF-108–109).
"""
import json
from types import SimpleNamespace
from uuid import uuid4

from verification import qualify
from verification.scenarios import incremental, ledger, legacy, rejection, review_history, review_loss


HISTORICAL = ('review-boot', 'review-upgrade')


def _answer(run, manifest, history, text):
    if manifest['scenario'] != 'review-loss':
        raise ValueError('The historical scope and local recovery authorization are already fixed')
    ledger.before_answer(run, manifest, history, text, request=review_loss.prompt)


def _inputs(manifest, history):
    scenario = manifest['scenario']
    expected = [ledger.prompt_digest(SCENARIOS[scenario].prompt())]
    messages = qualify.customer_messages(manifest, history)
    if messages != expected and not (scenario == 'review-loss' and messages == expected + [ledger.prompt_digest(ledger.CONFIRMATION)]):
        raise ValueError('Unexpected customer input for review recovery')
    for msg, _ in incremental.messages(manifest, history):
        if msg.get('toolName') == 'ask':
            raise ValueError('Review recovery must not require a new owner decision')


def verify(run, manifest, history, checkout):
    _inputs(manifest, history)
    accepted = next(e for e in reversed(history) if e['kind'] == 'accepted_checkout')
    qualify.retained(run, accepted)
    check = review_loss.loss if manifest['scenario'] == 'review-loss' else review_history.historical
    proof = check(run, manifest, history, checkout)
    path = run / 'evidence' / f'review-{uuid4().hex}.json'
    with path.open('x') as output:
        json.dump(dict(replay_sha256=accepted['evidence_sha256'], **proof), output, sort_keys=True)
    return str(path.relative_to(run))


SCENARIOS = {
    'review-loss': SimpleNamespace(VERSION='VF-107:1', FILES=rejection.FILES, SCRIPT=rejection.SCRIPT,
                                   CASES=rejection.CASES, reproduced=rejection.reproduced, prompt=review_loss.prompt,
                                   verify=verify, before_answer=_answer),
    **{name: SimpleNamespace(VERSION=f'VF-{n}:1', SCRIPT=legacy.SCRIPT, install=review_history.install,
                             anchor=review_history.anchor, prompt=review_history.prompt, before_answer=_answer,
                             accept=legacy.accept, verify=verify)
       for n, name in enumerate(HISTORICAL, 108)},
}
