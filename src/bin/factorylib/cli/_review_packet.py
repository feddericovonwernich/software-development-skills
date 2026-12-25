"""A review dispatch's verified packet: the sources its lane reads, with their digests, and what its text says of them."""
import hashlib
import json
from pathlib import Path

from .._layout import layout
from .._records import publish
from ..core import Failure, resource
from ..delivery.assignment import (
    CHECKER, LAST_LOOK, artifact_roles, evidence_roles, read_dispatch, require_lane_inputs, require_review_input,
)
from ..delivery.gate import is_checked, obligations_footer, review_obligations
from ..delivery.ticket import decisions_text

_BODY = ' and body (your findings)'
# A checked round keeps findings as entries, so its body holds only what was checked (ADR-051).
_CHECKED_BODY = ', findings (every problem, as entries) and body (only the coverage list and what you checked)'
_PUBLISH = ('\n\n## Publish your verdict\n\n'
            'Predecessor RED means the original behavior should fail the new assertion, not that '
            'the candidate failed. Evidence and artifact labels describe the bound purpose, not a verdict. '
            'Read review_sources in the JSON text from factory_assignment_context. For each ID call '
            'factory_review_source with {"source":"S1"} (replace S1 with that ID). Read the returned '
            'text directly, not .data. For omitted content use the exact packet path with :N-M:raw. '
            'Call factory_submit_verdict with verdict '
            f'(APPROVED, REQUEST_CHANGES or BLOCKED){_BODY}. For APPROVED cite '
            'only current_evidence source IDs in evidence_refs. Only architecture and tests/plan reviews '
            'may substitute evidence_not_applicable with a reason.\n')


def lane_sources(paths):
    """What this dispatch gives its own lane beside the round's binding: (kind, path, digest, purpose), each verified."""
    dispatch = Path(paths['dispatch'])
    fields = read_dispatch(dispatch)[0] if dispatch.is_file() else {}
    sources = fields.get('lane_inputs', [])
    require_lane_inputs(fields.get('role'), sources)
    root = Path(layout('open', fields['record'])['delivery_root']) if sources else None
    for item in sources:
        path = root / item['path']
        if (path.resolve() != path or not path.is_relative_to(root) or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']):
            raise Failure('invalid_manifest', f"Missing or changed review source {item['path']}")
        yield 'lane_input', path, item['sha256'], item['purpose']


def review_sources(paths, root, inputs):
    policy = resource('skills/software-development/'
                      'socratic-requirements-intake/references/application-lifecycle-policy.md')
    for kind, path in [('dispatch', Path(paths['dispatch'])), ('lifecycle_policy', policy)]:
        yield kind, path, hashlib.sha256(path.read_bytes()).hexdigest()
    for category, kind in [('requirements', 'requirements'), ('artifact', 'current_artifact'),
                           ('evidence', 'current_evidence')]:
        for item in inputs[category]:
            path = root / item['path']
            # The binding admits only safe relative paths, so they always sit under the root.
            require_review_input(item['path'], path.name, path.parent.name, path.relative_to(root).parts,
                                 inputs.get('producers', []))
            yield kind, path, item['sha256']


def packet(paths, root, *, create_inputs=None):
    from .handoff import review_inputs
    inputs = create_inputs if create_inputs is not None else review_inputs(paths, root)
    sources = {}
    for kind, path, digest in [*review_sources(paths, root, inputs), *(item[:3] for item in lane_sources(paths))]:
        ref = hashlib.sha256(str(path).encode()).hexdigest()
        sources.setdefault(ref, dict(path_ref=ref, source_kind=kind, source_ref=digest, allowed=True))
    text = json.dumps(dict(version='sdlc-v1', sources=list(sources.values())))
    manifest = Path(paths['dispatch'] + '.audit.json')
    if create_inputs is not None:
        try:
            publish(manifest, text)
        except FileExistsError:
            pass  # Reconcile a prior publication before registering the dispatch.
    if manifest.resolve() != manifest or not manifest.is_file() or manifest.read_bytes() != text.encode():
        raise Failure('invalid_manifest', 'Missing or changed review access manifest')
    return dict(audit_manifest=str(manifest), audit_sha256=hashlib.sha256(text.encode()).hexdigest())


def describe(opened, brief, fields, metadata, target, body, verified, observations):
    """Complete a review dispatch: label its sources in metadata and return (its body, the round's bound inputs)."""
    from .gate import matches_baseline
    from .handoff import review_inputs
    inputs = review_inputs(target, Path(opened['delivery_root']))
    if fields['gate'] == LAST_LOOK:
        from ._last_look import instructions
        return body + instructions(opened, brief, metadata, target), inputs
    metadata['evidence_roles'] = evidence_roles(fields, inputs, verified, observations, matches_baseline)
    metadata['artifact_roles'] = artifact_roles(inputs)
    staged = fields['scope'] == 'plan' or fields['scope'].startswith('slice-')
    obligations = obligations_footer(review_obligations(fields['gate'], fields['scope'], staged,
                                                        bool(fields.get('checklist'))))
    decisions = '\n\n' * ('decisions' in fields) + decisions_text(fields.get('decisions'))
    publish = _PUBLISH
    if is_checked(fields):
        from ._lane_inputs import instructions
        body += instructions(opened, brief, fields, metadata, target)
        publish = '' if metadata['role'] == CHECKER else _PUBLISH.replace(_BODY, _CHECKED_BODY)
    return body + '\n\n' + obligations + decisions + publish, inputs
