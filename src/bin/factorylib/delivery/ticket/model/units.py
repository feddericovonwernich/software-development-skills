"""Assigned units: the task one producer dispatch asks of its writer (ADR-020, ADR-050).

The selected checkpoint (or milestone) is the assignment, and the body leads with it. The coordinator's notes are its
details, then comes how to finish. The gate decision, a parent checkpoint and the integrated behavior close the body as
background: they explain why the unit exists and never widen its scope or credit.
"""
import shlex

from ...assignment import HANDOFFS, SAFE_STOPS, completion_requirement, implementation, partial_needs_check

# A verification of a retained candidate (ADR-022) never carries the implementation duty.
VERIFY_DUTY = ('Verify the retained candidate without changing it. Do not edit product or the approved tests: any '
               'change, even one you revert, refuses completion.')
IMPLEMENTATION_DUTY = ('Make the change this task describes. The behavior, and even the files you are to change, may not exist yet: '
                       'create them.')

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
    return ', '.join(f'\x60{value}\x60' for value in values)


def _lead(assignment):
    unit = f"\x60{assignment['unit']}\x60"
    if assignment['kind'] == 'verify':
        return VERIFY_DUTY
    if assignment['recheck']:
        return (f'Check that {unit} still works, with a fresh run. The code already exists: change it only if the check '
                'fails because of a defect in the paths below.')
    if assignment['integration']:
        return f'Complete {unit}: connect the finished parts and prove the integrated behavior with a fresh run.'
    return f'Complete {unit} and prove it with a fresh run. ' + IMPLEMENTATION_DUTY


def _task(assignment):
    lines = ['## Task', '', _lead(assignment), '',
             f"- Change only: {_code(assignment['writes']) or 'nothing'}",
             f"- Done when: {assignment['verify']}"]
    if not assignment['integration']:
        lines.append('- This proves only this unit, not the integrated behavior.')
    return '\n'.join(lines) + '\n'


def _proof(metadata, requirement):
    changes = implementation(metadata) and requirement['change'] != 'forbidden'
    if requirement['proof'] == 'observed_check':
        check = metadata['check']
        first = f"first \x60{shlex.join(check['setup'])}\x60, then " if check.get('setup') else ''
        diff = ' If you changed code, save the diff with \x60factory_capture_evidence\x60 and add its path.' if changes else ''
        return (f"Run the bound check with \x60factory_run_check\x60. It runs {first}\x60{shlex.join(check['test'])}\x60, and replaces "
                f"\x60{check['report']['path']}\x60. Only this run proves the task: do not run the check another way instead. When it passes, "
                f'submit the \x60evidence\x60 paths it returned as \x60evidence_refs\x60.{diff}')
    never = "Capture a check's output from the run; never type or edit it."
    if changes:
        return f'Attach the output file of each check you ran and, if you changed code, its diff. {never}'
    return f'Attach the full text of what you wrote, not a summary, and the output file of each check you ran. {never}'


def _complete(metadata, requirement):
    if requirement['kind'] == 'verify':
        return 'the check passes on the unchanged candidate.'
    if requirement['kind'] == 'recheck':
        return 'a fresh run passes. No edit is needed for that.'
    if requirement['kind'] == 'implement':
        return 'the change is made in full and its check passes on it. Later work does not count against you.'
    if metadata['gate'] == 'tests':
        return ('the assigned tests or plan are written in full, and each run you were asked for gave the result this task expects now. '
                'A test of behavior that does not exist yet should fail at that behavior; go through an existing entry point if one '
                'reaches it. Where the task says the code itself is absent, show from your run that the setup worked and only that module or '
                'function is missing, and say that the behavior did not run. That finishes the task, but it is not a failing behavior: do '
                'not call it one. If the setup failed or you cannot tell, the task is not finished.')
    return 'the assigned work is done in full and checked as this task asks.'


def _report(metadata, requirement):
    """What the report must say, which the reviews of this work rely on."""
    says = 'what you made and what each check showed'
    if requirement['kind'] == 'verify':
        says = 'what the check showed'
    elif implementation(metadata):
        says = 'what changed, if anything, and what each check showed'
        if metadata.get('step', 'integrate') == 'integrate' and not metadata.get('milestone'):  # Reviewed as a whole.
            used = ', which approved test matrix and baseline you worked from' if metadata['gate'] == 'code' else ''
            says += f'{used}, and which documentation changed or why none had to'
    elif metadata['gate'] == 'documentation':
        says = 'which decisions you documented, for which revision of the code'
    fixes = ' For each finding, say what you changed and what is still open.' if metadata['role'] == 'fixer' else ''
    return f'Report briefly: {says}.{fixes}'


def _finish(metadata):
    """How to end this assignment, in the words of its completion requirement (ADR-021)."""
    requirement = completion_requirement(metadata)
    lines = ['## Finish', '', _proof(metadata, requirement), '',
             'Then submit with \x60factory_submit_outcome\x60:', '',
             f'- **COMPLETE**: {_complete(metadata, requirement)}']
    if requirement['kind'] == 'verify':
        lines.append('- **NO_PROGRESS**: the check ran and failed. Leave the code as it is; the factory plans the change.')
    else:
        checked = 'the bound check passes on it' if partial_needs_check(metadata) else 'checked'
        lines += [f'- **PARTIAL**: part of the task is done and {checked}, and the rest waits on a repair outside it, a real limit or an '
                  f'ordered pause. Give \x60handoff\x60: {_code(HANDOFFS)}, and the reason.',
                  '- **NO_PROGRESS**: you tried and have no working result. Attach the output that shows it.']
    lines += ['', 'Use \x60factory_report_blocker\x60 instead when you cannot do the task or its check: an input it needs is missing or '
              'unusable, instructions conflict, you lack permission, or you cannot tell what an action already did. Do not work around '
              'it. Give \x60impediment\x60, name the cause and attach the output that shows it. Only '
              f'{_code(SAFE_STOPS)} need no output: never try something forbidden to get some.', '',
              'Before you call an input missing, check the path you were given. For an input named without a path, search permitted '
              'locations in the worktree and the input paths under Where. A same-name file cannot replace a required original or revision. '
              'A new file the task asks you to create is not a missing prerequisite. If the task requires the input and it is not there, stop, even if the check would run '
              'without it. If it is only background, go on and name it in your report. Never retry an action whose effect is uncertain.', '',
              'Keep working while you can still make progress. If the factory answers \x60continuation_required\x60, do what it says and '
              'continue this same assignment.', '', _report(metadata, requirement)]
    return '\n'.join(lines) + '\n'


def _background(assignment):
    context = assignment['context']
    lines = ['## Background (not your task)', '']
    if 'decision' in context:
        lines.append(f"- This work belongs to: {context['decision']}")
    if 'retained' in context:
        lines.append(f"- The candidate is \x60{context['retained']['revision']}\x60, approved in code/"
                     f"{context['retained']['source']}. Its writers do not review this verification.")
    if 'parent' in context:
        lines.append(f"- It is one part of \x60{context['parent']['id']}\x60, which is checked separately: {context['parent']['check']}")
    if assignment['downstream']:
        lines.append(f"- Later, each in its own assignment: {_code(assignment['downstream'])}")
    if 'integrate' in context:
        lines.append(f"- What \x60integrate\x60 will show: {context['integrate']['check']}")
    return '\n'.join(lines) + '\n' if len(lines) > 2 else ''


def dispatch_body(metadata, notes):
    """The assigned unit (None without a checkpoint) and the body of a producer's dispatch.

    A checkpoint dispatch or a retained verification reads: the task, the coordinator's notes unchanged as its details,
    how to finish, then the background. Any other producer's dispatch starts with the notes, which are its task.
    """
    assignment = assignment_brief(metadata)
    notes = notes.rstrip('\n') + '\n'
    if assignment is None:
        duty = f'\n{IMPLEMENTATION_DUTY}\n' if implementation(metadata) else ''
        return None, notes + duty + '\n' + _finish(metadata)
    details = ('## Details\n\nFrom the coordinator. They explain this task and never widen what you may change or must prove.\n\n'
               + notes)
    return assignment, '\n'.join(part for part in (_task(assignment), details, _finish(metadata), _background(assignment)) if part)
