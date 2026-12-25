"""Ticket readiness."""
import re

from ...core import Failure
from .bodies import field, meaningful, patch_text, section, _collector
from .identity import TICKET_ID, ticket_type

ROLES = ('Delivery', 'Integration checklist')
RESUMABLE = ('In Progress', 'Blocked')
OWNERSHIP_FIELDS = ('Outcome and implementation ownership', 'Excludes / other owners', 'Dependencies', 'Verification')
PI_EVIDENCE_FIELDS = ('Actor/role', 'Run and ticket', 'Observation', 'Impact', 'Affected instruction or tool')


def registered_type(project, code, level):
    """Whether code is a ticket type the project registers at level (never the reserved R)."""
    types = project.get('ticketTypes')
    definition = types.get(code) if isinstance(types, dict) else None
    return code != 'R' and isinstance(definition, dict) and definition.get('level') == level


WIKI_LINK = r'\[\[([^]|#]+)(?:[|#][^]]*)?\]\]'


def wiki_links(text):
    """The targets of the wiki links in text, as written."""
    return re.findall(WIKI_LINK, text)


def replay_required(owner, stems, project, identifier):
    """Whether the intake's replay owner names this ticket and only it.

    stems maps each wiki-link target in owner to the filename stem of the note it names: a link
    identifies its target note, not its directories, slug, heading or alias.
    """
    def target(link):
        match = re.match(TICKET_ID.pattern + r'(?=-|$)', stems[link[1]])
        return f' {match[0]} ' if match else ' '

    text = re.sub(WIKI_LINK, target, owner)
    owners = {m[0] for m in re.finditer(r'(?<![A-Za-z0-9])' + TICKET_ID.pattern + r'(?![A-Za-z0-9])', text)
              if m[1] == project.get('projectKey') and registered_type(project, m[2], 'ticket')}
    return owners == {identifier}


def names_ticket(stem, identifier):
    """Whether a ticket filename belongs to identifier."""
    return stem == identifier or stem.startswith(identifier + '-')


def planning_ticket(matches):
    """The planning ticket among the candidate notes: None when there is none, Failure('ambiguous_id') when several."""
    if not matches:
        return None
    if len(matches) != 1:
        raise Failure('ambiguous_id', 'Expected a unique planning ticket for this delivery')
    return matches[0]


def planning_holds(planning, brief, *, waiting=False):
    """Whether a delivery's planning requirements are the ones its brief pinned.

    waiting: it has no confirmed intake yet (ADR-046). Its scope can still be corrected, so only the ticket itself has to be the same.
    """
    pinned = brief.get('planning')
    if waiting:
        return bool(planning) and planning['path'] == pinned['path']
    return planning == pinned


def pinned_project(pinned, now):
    """The project whose owner answers for a delivery: the one its brief pinned (None before there is a brief). now: the project in
    which its ticket's note is. Refused when that is another, since nobody was asked there about this delivery."""
    if pinned and pinned != now:
        raise Failure('project_changed', f'The ticket was started in the project {pinned}, and its note is in {now} now: put it back')
    return now


def admit_planning(planning, brief, ticket_path=None, *, waiting=False):
    """Whether a delivery's planning ticket and route still match its pin; Failure('invalid_route') otherwise."""
    if not planning_holds(planning, brief, waiting=waiting) or (ticket_path and (not planning or planning['path'] != str(ticket_path))):
        raise Failure('invalid_route', 'Planning ticket or replay ownership differs from the pinned requirements')
    if planning and brief['routes']:
        active = brief['routes'][-1]
        if (active['checklist'] != (planning['role'] == 'Integration checklist') or
                planning['replay_required'] and not active['replay_required']):
            raise Failure('invalid_route', 'Route conflicts with ticket ownership or required replay')


def is_process_improvement(ticket_type, queue):
    """Whether a ticket is process improvement: its type (from its canonical ID) is PI, or its queue says so.

    Readiness and the schedule both ask this (ADR-009); readiness then requires the type and queue to agree.
    """
    return ticket_type == 'PI' or queue in ('PI', 'process-improvement')


def resumes(status, resume):
    """Whether readiness is checked for a ticket already under way that delivery resumes."""
    return resume and status in RESUMABLE


def ticket_identity_violations(identifier, stem, in_tickets, meta, project, *, resumed, allow_pi):
    """Why a ticket's identity, status or queue keeps it from delivery: its violations, in order."""
    violations, require = _collector('invalid_ticket')
    key = project.get('projectKey')
    match = TICKET_ID.fullmatch(identifier)
    require(bool(match and match.group(1) == key), 'Ticket ID must be a padded positive ID belonging to this project')
    require(match is not None and registered_type(project, match.group(2), 'ticket'), 'Ticket type must be registered at ticket level')
    require(in_tickets and bool(re.match(re.escape(identifier) + r'(?:-|$)', stem)), 'Ticket filename ID must match in the tickets folder')
    require(meta.get('projectKey') == key, 'Ticket projectKey must match project')
    require(meta.get('entity') == 'ticket', 'Expected ticket entity')
    status = meta.get('status')
    code = match.group(2) if match else None
    require(status == 'Ready' or resumed, 'Ticket is not ready for delivery')
    if is_process_improvement(code, meta.get('queue')):
        require(code == 'PI' and meta.get('queue') == 'process-improvement', 'PI type and process-improvement queue must agree')
        require(allow_pi, 'Process improvement requires an explicit request')
    return violations


def ticket_content_violations(body, meta, project):
    """Why a ticket's fields, story, ownership and traceability are not ready: its violations, in order."""
    violations, require = _collector('invalid_ticket')
    for name in ('Title', 'Owner'):
        require(meaningful(field(body, name)), f'{name} is required')
    require(field(body, 'Project Note') == f'[[tickets-system/{project}/project]]', 'Project Note must identify this project')
    story = section(body, 'User Story').strip()
    require(meaningful(story) and bool(re.search(r'(?is)\bAs\s+.+?,\s*I want\s+.+?,\s*so that\s+.+', story)), 'User story must identify actor, behavior and outcome')
    require(meaningful(section(body, 'Constraints/Assumptions')), 'Explicit constraints or assumptions are required')
    ownership = section(body, 'Scope and ownership')
    require(field(ownership, 'Role') in ROLES, 'Role must be Delivery or Integration checklist')
    for name in OWNERSHIP_FIELDS:
        require(meaningful(field(ownership, name)), f'Scope and ownership: {name} is required')
    mode = field(body, 'Traceability Mode')
    require(mode in ('Standalone', 'Epic-Linked'), 'Traceability mode must be Standalone or Epic-Linked')
    if mode == 'Standalone':
        require(not meta.get('epic'), 'Standalone ticket must not have an epic')
        for name in ('Standalone Rationale', 'Standalone Local Success Criterion'):
            require(meaningful(field(body, name)), f'{name} is required')
    elif mode == 'Epic-Linked':
        epic = meta.get('epic')
        require(isinstance(epic, str) and meaningful(epic), 'Epic ID is required')
        require(meaningful(field(body, 'Contribution to Epic Outcome')), 'Epic contribution is required')
    return violations


def ticket_content_judgments(body):
    """What readiness asks a person to fix in a ticket's content without refusing it: patch text (ADR-039).

    Starting and resuming read the ticket as recorded, so readiness reports patch text instead of refusing it;
    blocking or finishing the ticket refuses it until the note is fixed.
    """
    problem = patch_text(body)
    return (f'{problem}. Blocking or finishing the ticket is refused until then.',) if problem else ()


def parent_epic(body, meta):
    """The epic an Epic-Linked ticket names, whose note must be resolved and checked (None otherwise)."""
    epic = meta.get('epic')
    if field(body, 'Traceability Mode') == 'Epic-Linked' and isinstance(epic, str) and epic:
        return epic
    return None


def epic_parent_violations(epic, project):
    """Whether a parent epic ID is a padded positive epic ID registered in this project: its violations."""
    violations, require = _collector('invalid_ticket')
    parent = TICKET_ID.fullmatch(epic)
    require(parent and parent[1] == project.get('projectKey') and registered_type(project, parent[2], 'epic'),
            'Parent ID must be a padded positive epic ID registered in this project')
    return violations


def canonical_epic_violations(linked, epic, stem, epic_meta, key):
    """Whether the Parent Epic Note is the canonical project epic: its violations.

    linked is whether the ticket's link resolves to the epic's note inside the project's epics folder.
    """
    violations, require = _collector('invalid_ticket')
    require(linked
            and re.fullmatch(re.escape(epic) + r'-[a-z0-9]+(?:-[a-z0-9]+)*', stem)
            and epic_meta.get('entity') == 'epic' and epic_meta.get('projectKey') == key,
            'Parent Epic Note must resolve to the canonical project epic')
    return violations


def scenario_violations(body):
    """Why a ticket's Gherkin acceptance criteria are incomplete: its violations, in order."""
    violations, require = _collector('invalid_ticket')
    scenarios = section(body, 'Acceptance Criteria (Gherkin)')
    parts = re.split(r'(?im)^[ \t]*Scenario(?: Outline)?:[ \t]*', scenarios)[1:]
    require(len(parts) >= 2, 'Happy path and edge/failure/constraint scenarios are required')
    for part in parts:
        steps = re.findall(r'(?im)^[ \t]*(Given|When|Then|And|But)(?:[ \t]+(.*))?$', part)
        require({'given', 'when', 'then'} <= {word.lower() for word, _ in steps},
                'Each scenario requires Given, When and Then')
        for word, text in steps:
            require(meaningful(text.strip()), f'Each {word} requires substantive text on the same line')
    return violations


def pi_feedback_entries(body):
    """The feedback entry IDs a PI ticket's Sanitized Evidence cites, as written."""
    return field(section(body, 'Sanitized Evidence'), 'Feedback entry IDs')


def pi_evidence_violations(body):
    """Why a PI ticket's Sanitized Evidence is incomplete: its violations, in order."""
    violations, require = _collector('invalid_ticket')
    evidence = section(body, 'Sanitized Evidence')
    for name in PI_EVIDENCE_FIELDS:
        require(meaningful(field(evidence, name)), f'Sanitized Evidence: {name} is required')
    return violations


def readiness_template(is_pi):
    """The template whose Definition of Ready checklist a ticket must complete."""
    return f"{'process-improvement' if is_pi else 'ticket'}-template.md"


def checklist_violations(body, template):
    """Why a ticket's Definition of Ready checklist misses or leaves open the template's items: its violations."""
    violations, require = _collector('invalid_ticket')
    checks = re.findall(r'(?m)^[ \t]*-[ \t]*\[([ xX])\][ \t]*(.*)$', section(body, 'Definition of Ready Checklist'))
    required = re.findall(r'(?m)^- \[ \] (.+)$', section(template, 'Definition of Ready Checklist'))
    require(bool(required) and {s.strip() for s in required} <= {text.strip() for _, text in checks},
            'Missing required readiness items')
    require(all(mark.lower() == 'x' and meaningful(text.strip()) for mark, text in checks),
            'Definition of Ready checklist must be complete')
    return violations
