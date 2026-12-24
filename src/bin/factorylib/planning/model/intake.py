"""Intake."""
import re

from .bodies import field, meaningful, section, _collector
from .identity import planning_id

REPLAY_OWNER = 'Replay owner (one delivery ticket or verification-only integration checklist in the decomposition)'
INTAKE_FIELDS = ('Title', 'Owner', 'Problem statement', 'Desired outcomes', 'Scope included', 'Scope excluded', 'Confirmation method')
INTAKE_SECTIONS = ('Conversation Evidence', 'Requirement Atoms', 'Decomposition Proposal', 'Traceability Plan')
DEMO_SECTION = 'Demo contract (for delivery intake)'
DEMO_FIELDS = ('Actor, action, and observable result', 'Approved verification target and exposure (usable before the review gate; separate from release target if needed)', 'Steps or command to replay', 'Decision the result informs', 'First show-or-rescope checkpoint', REPLAY_OWNER)


def replay_owner(body):
    """The ticket that an intake says replays its demo."""
    return field(section(body, DEMO_SECTION), REPLAY_OWNER)


def intake_of(identifier, project_meta):
    """Whether this is the ID of an intake of this project."""
    key = project_meta.get('projectKey')
    return isinstance(key, str) and bool(re.fullmatch(planning_id(re.escape(key), 'R'), identifier))


def _identity(require, identifier, meta, body, project_meta, project):
    key = project_meta.get('projectKey')
    require(intake_of(identifier, project_meta), 'Intake ID must belong to this project')
    require(meta.get('projectKey') == key, 'Intake projectKey must match project')
    require(field(body, 'Project Note') == f'[[tickets-system/{project}/project]]', 'Project Note must identify this project')
    require(meta.get('entity') == 'request-intake', 'Expected request-intake entity')


def scope_violations(identifier, meta, body, project_meta, project, text, misplaced=()):
    """What an intake lacks before its owner can confirm it. text is what they confirm, so the scope has to be in there.

    misplaced are the factory's own parts that are not as the template writes them: they would count, and its next edit would end the
    confirmation.
    """
    violations, require = _collector('incomplete_scope')
    _identity(require, identifier, meta, body, project_meta, project)
    require(meaningful(meta.get('source')), 'Source is required')
    for name in misplaced:
        require(False, f'{name}, though the factory edits it: write the sections and the frontmatter as the template does, '
                       'in its order, each once, with its labels and with plain `key: value` lines')
    place = 'in the text that the owner confirms'
    for name in INTAKE_FIELDS:
        require(name == 'Confirmation method' or meaningful(field(text, name)), f'{name} is required {place}')
    for name in ('Conversation Evidence', 'Requirement Atoms'):
        require(meaningful(section(text, name)), f'{name} is required {place}')
    demo = section(text, DEMO_SECTION)
    for name in DEMO_FIELDS:
        require(name == REPLAY_OWNER or meaningful(field(demo, name)), f'Demo contract: {name} is required {place}')
    return violations


def intake_violations(identifier, meta, body, project_meta, project, require_demo=True):
    """Why an intake is not confirmed and ready for decomposition: its violations, in order."""
    violations, require = _collector('invalid_intake')
    _identity(require, identifier, meta, body, project_meta, project)
    require(meta.get('status') == 'Confirmed', 'Intake frontmatter status must be Confirmed')
    require(field(body, 'Interpretation status') == 'Confirmed', 'Interpretation must be confirmed')
    require(field(body, 'Decomposition decision') == 'Ready', 'Decomposition must be Ready')
    evidence = section(body, 'Confirmation Evidence')
    phrase = field(evidence, 'Confirming phrase/event')
    qa = [field(evidence, name) for name in ('Question asked', 'User answer', 'Confirmed interpretation')]
    require(meaningful(phrase) or all(meaningful(value) for value in qa), 'Explicit confirmation evidence is required')
    require(meaningful(meta.get('source')), 'Source is required')
    for name in INTAKE_FIELDS:
        require(meaningful(field(body, name)), f'{name} is required')
    for name in INTAKE_SECTIONS:
        require(meaningful(section(body, name)), f'{name} is required')
    demo = section(body, DEMO_SECTION)
    if require_demo:
        for name in DEMO_FIELDS:
            require(meaningful(field(demo, name)), f'Demo contract: {name} is required')
    return violations


def source_intake_id(body, stem):
    """The ID a ticket's source intake carries: its Request Intake ID field, else its filename's."""
    identifier = field(body, 'Request Intake ID')
    if not identifier:
        match = re.match(r'^(' + planning_id(code='R') + r')(?:-|$)', stem)
        identifier = match[1] if match else ''
    return identifier
