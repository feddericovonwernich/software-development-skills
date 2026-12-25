"""What an agent reads of a dispatch or an outcome (ADR-050).

The records keep every binding, digest and baseline; these views keep what their reader acts on, in plain text. They are
presentation: they grant nothing, prove nothing, and no command reads them back.
"""
from .rulings import short_ref
from .vocabulary import REVIEW_LANES


def _code(values):
    return ', '.join(f'\x60{value}\x60' for value in values)


def _bullets(items):
    return [f'  - \x60{item}\x60' for item in items]


def task_sheet(dispatch, body, *, worktree, scratch, path, feedback=None):
    """A producer's assignment: who it is for, its task as dispatched, and where to work."""
    if dispatch['role'] in REVIEW_LANES:
        return None  # A reviewer reads its verified packet instead.
    baseline = dispatch.get('progress_baseline', {})
    lines = [f"# Assignment \x60{dispatch['assignment']}\x60", '',
             f"You are the {dispatch['role']} for {dispatch['gate']}/{dispatch['scope']} of ticket {dispatch['ticket']}, "
             f"attempt {dispatch['attempt']}.", '', body.strip('\n'), '', '## Where', '', f'- Worktree: \x60{worktree}\x60']
    if 'step' not in dispatch and 'verify_retained' not in dispatch:
        lines.append(f"- Change only: {_code(baseline.get('writes', ())) or 'what the task says may change. No paths were bound to it'}")
    lines.append(f'- Scratch, for logs, drafts and temporary files: \x60{scratch}\x60')
    lines.append(f"- Outcome, which the factory writes when you submit: \x60{dispatch['outcome']}\x60")
    protected = sorted(baseline.get('protected', {}))
    if protected:
        lines += ['- Approved files you must not change:', *_bullets(protected)]
    approved = [*dispatch.get('approved_inputs', {}), *([dispatch['approved_tests']['path']] if dispatch.get('approved_tests') else [])]
    if approved:
        lines += ['- Approved decisions behind this task. The factory checked their bindings, so you need not. Read what the task '
                  'tells you to read, and stop if it contradicts the task:', *_bullets(dict.fromkeys(approved))]
    if feedback:
        lines.append(f'- Friction with a tool or an instruction, only if you met some: \x60{feedback}\x60')
    lines.append(f'- Full record, with every revision, digest and binding: \x60{path}\x60. Open it only to look one up')
    return '\n'.join(lines) + '\n'


def _evidence(metadata, progress):
    proof = set(progress.get('execution_proof') or ())
    rows = []
    for item in metadata.get('evidence') or ():
        digest = '' if item['sha256'] in item['path'] else f" (sha256 {item['sha256']})"
        rows.append(f"  - \x60{item['path']}\x60{digest}" + (' - credited as execution proof' if item['sha256'] in proof else ''))
    return ['- Evidence, relative to the delivery root:', *rows] if rows else ['- Evidence: none']


def _worktree(progress):
    """What the factory saw in the worktree, exceptions first."""
    lines = []
    if progress.get('error'):
        lines.append(f"- **The worktree could not be observed**: {progress['error']}. What changed is unknown")
    if progress.get('outside_scope'):
        lines.append(f"- **Changed outside its scope**: {_code(progress['outside_scope'])}")
    inputs = progress.get('protected_inputs') or {}
    if inputs.get('changed_paths'):
        lines.append(f"- **Approved files changed**: {_code(inputs['changed_paths'])}")
    if inputs and not inputs.get('retained_intact'):
        lines.append('- **Approved inputs are no longer intact**')
    changed = sorted(progress.get('changed_paths') or ())
    if changed:
        lines += ['- Changed in its scope:', *_bullets(changed)]
    elif not progress.get('error'):
        lines.append('- Changed in its scope: nothing')
    if progress.get('publication_inputs'):
        lines.append(f"- Files submitted as text or evidence, never counted as product changes: {_code(progress['publication_inputs'])}")
    receipt = progress.get('check_receipt')
    if receipt:
        cause = receipt.get('cause')
        lines.append(f"- Observed check: {f'failed ({cause})' if cause else 'passed'}, receipt \x60{receipt['path']}\x60")
    return lines


def _claims(metadata):
    """What a checked round adds: a reviewer's findings, a checker's items or a fixer's reasons (ADR-051)."""
    def row(entry, label):
        risk = (', private data, security or lost data at stake' if entry['data_risk'] else '') + (
            ', serious on the finished product' if entry.get('serious') else '')
        source = f" (from {', '.join(short_ref(ref) for ref in entry['from'])})" if entry.get('from') else ''
        return [f"  - \x60{entry['id']}\x60 {label}{risk}: {entry['title']}{source}",
                *(f'    - {name}: {" ".join(entry[key].split())}' for name, key in (('why', 'why'), ('where', 'places'), ('resolved when', 'fix'))
                  if entry.get(key))]
    lines = []
    if metadata.get('findings'):
        lines += ['- Findings. The checker gives each a state, you do not:',
                  *(line for entry in metadata['findings'] for line in row(entry, f"to fix {entry['mark']}"))]
    if 'items' in metadata:
        lines += ['- Items' + ('' if metadata['items'] else ': none'),
                  *(line for entry in metadata['items'] for line in row(entry, entry['state']))]
    if metadata.get('issues'):
        lines += ['- Issues it wrote for the items that stay:',
                  *(f"  - {', '.join(entry['items'])}: {entry['title']}" for entry in metadata['issues'])]
    if metadata.get('gap_reasons'):
        lines += ['- Gaps left as they are. The next ruling judges the reasons:',
                  *(f'  - \x60{identity}\x60: {" ".join(reason.split())}' for identity, reason in metadata['gap_reasons'].items())]
    return lines


def handoff_view(metadata, body, *, digest, validation, judgments):
    """One validated outcome or verdict, for the orchestrator that decides on it: the result first, the report whole."""
    result = metadata.get('verdict') or metadata.get('disposition') or metadata['status']
    status = '' if result == metadata['status'] else f" (status {metadata['status']})"
    lines = [f"# {result}{status}: \x60{metadata['assignment']}\x60, attempt {metadata['attempt']}", '',
             f"- Role: {metadata['role']} for {metadata['gate']}/{metadata['scope']}, round {metadata['round']}",
             f"- Writer it claims: \x60{metadata['writer']}\x60",
             f"- Decision: {metadata['decision']}", f"- Binding: \x60{metadata['binding']}\x60"]
    for name in ('handoff', 'impediment'):
        if metadata.get(name):
            lines += [f'- {name.capitalize()}:', *(f'  - {key}: {value}' for key, value in metadata[name].items())]
    if metadata.get('evidence_not_applicable'):
        lines.append(f"- No evidence, because: {metadata['evidence_not_applicable']}")
    progress = metadata.get('progress') or {}
    if progress:
        lines += _worktree(progress)
    lines += [*_claims(metadata), *_evidence(metadata, progress)]
    lines += [f"- Original: \x60{metadata['outcome']}\x60", f'- SHA-256: \x60{digest}\x60',
              f'- Complete validation, for \x60handoff accept --validation\x60: \x60{validation}\x60', '',
              '## Yours to judge', '', *(f'- {item}' for item in judgments), '', '## Report', '', body.strip('\n'), '', '(end of report)']
    return '\n'.join(lines) + '\n'
