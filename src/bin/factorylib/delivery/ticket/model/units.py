"""Assigned units: what one implementation dispatch asks of its writer, ahead of any parent context (ADR-020).

The selected checkpoint (or milestone) is the assignment. The gate decision, a parent checkpoint and the
integrated behavior are context: they explain why the unit exists and never widen its scope or credit.
"""
from ...assignment import completion_requirement, implementation

IMPLEMENTATION_DUTY = ('Implement the assigned behavior. Its absence is not a missing prerequisite. '
                       "Retain actual check results by capturing the run's output file, never by typing them. "
                       'Report partial work or a specific impediment if unsafe '
                       'to continue; never claim completion for inspection alone.')
COMPLETION = ('Submit COMPLETE with fresh execution evidence when this unit passes, even if later '
              'checkpoints remain. Continue while actionable. PARTIAL requires a verified intermediate '
              'result and a specific reason this unit cannot finish. NO_PROGRESS requires diagnostic evidence.')
RECHECK = 'Reverify this unit with fresh evidence; unchanged working code need not be edited.'
MILESTONE = 'Complete only this milestone. The parent checkpoint requires separate verification.'
# A verification of a retained candidate (ADR-022) never carries the implementation duty.
VERIFY_DUTY = ('Verify the retained candidate without changing it. Do not edit product or the approved tests: any '
               'change, cosmetic or reverted, refuses completion. Run the bound check with factory_run_check; only '
               'a run the factory observed proves it.')
VERIFY_COMPLETION = ('Submit COMPLETE once the observed check passes on the unchanged candidate. If it fails, '
                     'report NO_PROGRESS: the failed run is attached, and the objective returns to implementation. '
                     'PARTIAL does not apply.')


def _kind(metadata, step):
    if metadata.get('milestone'):
        return 'milestone'
    if step['id'] == 'integrate':
        return 'integrate'
    return 'recheck' if completion_requirement(metadata)['kind'] == 'recheck' else 'implement'


def assignment_brief(metadata):
    """The unit a checkpoint dispatch or a retained verification assigns, or None for any other dispatch.

    Only an `integrate` checkpoint itself carries integration. A milestone, a storage or other component
    checkpoint and a recheck do not, and the later units it lists still have to pass, in order, each in
    its own assignment.
    """
    if completion_requirement(metadata)['kind'] == 'verify':
        return _verification(metadata)
    if 'step' not in metadata:
        return None
    steps = metadata['steps']
    index = next(i for i, s in enumerate(steps) if s['id'] == metadata['step'])
    step = steps[index]
    milestone = metadata.get('milestone')
    unit = milestone or step
    kind = _kind(metadata, step)
    recheck = completion_requirement(metadata)['kind'] == 'recheck'
    downstream = []
    if milestone:
        children = [m['id'] for m in metadata['milestones']]
        downstream = [*children[children.index(milestone['id']) + 1:], step['id']]
    downstream += [s['id'] for s in steps[index + 1:]]
    context = {}
    if metadata.get('decision'):
        context['decision'] = metadata['decision']
    if milestone:
        context['parent'] = {'id': step['id'], 'check': step['check']}
    if step['id'] != 'integrate' and steps[-1]['id'] == 'integrate':
        context['integrate'] = {'id': 'integrate', 'check': steps[-1]['check']}
    return dict(unit=unit['id'], kind=kind, checkpoint=step['id'], writes=list(unit['writes']),
                verify=unit['check'], recheck=recheck, integration=kind == 'integrate',
                downstream=downstream, context=context)


def _verification(metadata):
    """The unit of a retained verification: the bound check on the unchanged candidate, writing nothing."""
    retained = metadata['verify_retained']
    source = retained.get('source') or {}
    context = {'retained': {'revision': retained.get('revision'), 'source': source.get('scope')}}
    if metadata.get('decision'):
        context['decision'] = metadata['decision']
    return dict(unit='verify-retained', kind='verify', checkpoint=None, writes=[],
                verify=f"The bound check passes on the retained candidate {retained.get('revision')}, unchanged",
                recheck=False, integration=False, downstream=[], context=context)


def _code(values):
    return ', '.join(f'`{value}`' for value in values)


def _header(assignment):
    if assignment['kind'] == 'verify':
        retained = assignment['context']['retained']
        lines = ['## Assigned unit', '', f"- Unit: `{assignment['unit']}` (verify)",
                 f"- Retained candidate: `{retained['revision']}` (approved code/{retained['source']})",
                 '- Write only: nothing', f"- Verify: {assignment['verify']}", '- Integration: false']
        return '\n'.join(lines) + '\n\n' + '\n\n'.join([VERIFY_DUTY, VERIFY_COMPLETION]) + '\n'
    lines = ['## Assigned unit', '',
             f"- Unit: `{assignment['unit']}` ({assignment['kind']})",
             f"- Checkpoint: `{assignment['checkpoint']}`",
             f"- Write only: {_code(assignment['writes'])}",
             f"- Verify: {assignment['verify']}",
             f"- Integration: {'true' if assignment['integration'] else 'false'}"]
    if assignment['downstream']:
        lines.append(f"- Then, in order, each in its own assignment: {_code(assignment['downstream'])}")
    duties = []
    if assignment['kind'] == 'milestone':
        duties.append(MILESTONE)
    if assignment['recheck']:
        duties.append(RECHECK)
    if not assignment['integration']:
        duties.append('This unit is not integration. Its evidence proves only this unit, not the integrated behavior.')
    duties += [IMPLEMENTATION_DUTY, COMPLETION]
    return '\n'.join(lines) + '\n\n' + '\n\n'.join(duties) + '\n'


def _context(context):
    lines = ['## Context only (not this assignment)', '']
    if 'decision' in context:
        lines.append(f"- Gate decision: {context['decision']}")
    if 'retained' in context:
        lines.append(f"- Retained from approved code/{context['retained']['source']}; its writers do not review "
                     'this verification')
    if 'parent' in context:
        lines.append(f"- Parent checkpoint `{context['parent']['id']}` acceptance: {context['parent']['check']}")
    if 'integrate' in context:
        lines.append(f"- Integrated behavior (`integrate`, a later assignment): {context['integrate']['check']}")
    if len(lines) == 2:
        lines.append('- None beyond the coordinator notes.')
    return '\n'.join(lines) + '\n'


def dispatch_body(metadata, notes):
    """The assigned unit (None without a checkpoint) and the dispatch body that leads with it.

    A checkpoint dispatch or a retained verification reads: the assigned unit, then its context, then the
    coordinator's notes unchanged. A verification carries the verify duty, never the implementation duty.
    Other dispatches keep the notes first, followed by the implementation duty when it applies.
    """
    assignment = assignment_brief(metadata)
    if assignment is None:
        if implementation(metadata):
            notes += f'\n{IMPLEMENTATION_DUTY}\n'
        return None, notes
    body = '\n'.join([_header(assignment), _context(assignment['context']), '## Coordinator notes', '', notes])
    return assignment, body if body.endswith('\n') else body + '\n'
