"""Planning decisions: projects, intakes, ticket readiness and transitions, questions, docs, ID allocation and bootstrap.

Pure: the fields and bodies of vault notes, and observations, in; decisions out. Commands read the
notes, run the I/O and write what was decided.
"""
import copy
import hashlib
import re

from ..core import Failure


# Note bodies

def field(body, name):
    """The value of a one-line `Name: value` field, or '' when it is missing or repeated."""
    matches = re.findall(r'(?im)^[ \t]*(?:-[ \t]*)?' + re.escape(name) + r':[ \t]*([^\n]*)', body)
    return matches[0].strip() if len(matches) == 1 else ''


def meaningful(value):
    """Whether a value is substantive, not empty or a template placeholder."""
    return bool(value and not re.search(r'\.\.\.|…|<[^>]+>|\[[A-Z][A-Z /_-]*\]', str(value)))


def section(body, name):
    """The text of a named section, up to the next heading or field label ('' when absent)."""
    match = re.search(r'(?im)^(?:#{1,6}[ \t]+)?' + re.escape(name) + r'[^\n]*:?[ \t]*\n', body)
    if not match:
        return ''
    tail = body[match.end():]
    end = re.search(r'(?m)^(?:#{1,6}\s+|[A-Za-z][^\n]*:\s*$)', tail)
    return tail[:end.start()] if end else tail


def _collector(code):
    violations = []

    def require(condition, message):
        if not condition:
            violations.append({'code': code, 'message': message})
    return violations, require


# Project

def _invalid(message):
    raise Failure("invalid_project", message)


# The reserved Process Improvement type, exactly as every project registers it (ADR-009).
PROCESS_IMPROVEMENT = {"name": "Process Improvement", "level": "ticket"}


def process_improvement_type(definition):
    """Whether a project's PI type definition is the reserved Process Improvement type, and nothing more."""
    return definition == PROCESS_IMPROVEMENT


def _positive_int(value):
    return type(value) is int and value > 0


def validate_project(metadata):
    """Whether project metadata is valid: its projectKey, or Failure('invalid_project') naming the fault."""
    if not isinstance(metadata.get("name"), str) or not metadata["name"].strip():
        _invalid("name must be a non-empty project name")
    key = metadata.get("projectKey")
    if not isinstance(key, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*", key):
        _invalid("projectKey must be an uppercase project identifier")
    types = metadata.get("ticketTypes")
    if not isinstance(types, dict) or not types:
        _invalid("ticketTypes must be a non-empty mapping")
    for code, definition in types.items():
        if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9]*", code) or not isinstance(definition, dict):
            _invalid("ticketTypes contains an invalid type definition")
        if not isinstance(definition.get("name"), str) or not definition["name"].strip() or definition.get("level") not in ("epic", "ticket"):
            _invalid(f"Invalid ticket type definition: {code}")
        if code == "R" and definition != {"name": "Request Intake", "level": "ticket"}:
            _invalid("Legacy R type must represent Request Intake")
        if code == "PI" and not process_improvement_type(definition):
            _invalid("PI is reserved for Process Improvement tickets")

    if ("nextTicketNumbers" in metadata) == ("nextTicketNumber" in metadata):
        _invalid("Project must use exactly one ticket counter schema")
    per_type = metadata.get("nextTicketNumbers")
    shared = metadata.get("nextTicketNumber")
    if "nextIntakeNumber" in metadata and not _positive_int(metadata["nextIntakeNumber"]):
        _invalid("nextIntakeNumber must be a positive integer")
    if "nextTicketNumbers" in metadata:
        expected = set(types) - {"R"}
        if not isinstance(per_type, dict) or set(per_type) != expected or not all(_positive_int(n) for n in per_type.values()):
            _invalid("nextTicketNumbers must contain a positive counter for each configured non-R type")
        if "R" in types:
            _invalid("Per-type projects cannot configure the reserved R type")
    elif not _positive_int(shared):
        _invalid("nextTicketNumber must be a positive integer")
    if "R" in types and "nextIntakeNumber" in metadata:
        _invalid("Mixed R ticket and intake numbering metadata requires reconciliation")
    return key


def lifecycle(body):
    """The Application Lifecycle a project note records ('' when absent)."""
    match = re.search(r"(?im)^#{1,6} Application Lifecycle\s*$", body)
    if not match:
        return ""
    tail = body[match.end():]
    next_heading = re.search(r"(?m)^#{1,6} ", tail)
    return tail[:next_heading.start() if next_heading else len(tail)].strip()


def policies_support_numbering(ticket_rules, requirement_rules):
    """Whether the vault's governing policies support per-type tickets and separate intake numbering."""
    return ('Per-type' in ticket_rules and 'nextTicketNumbers' in ticket_rules
            and 'nextIntakeNumber: 1' in requirement_rules)


# Note identity and links

# A canonical planning ID is KEY-TYPE-NNN: its number is ASCII digits, padded to at least three and
# positive. Every surface that reads or checks an intake, ticket or epic ID uses these (ADR-010).
CODE = r'[A-Z][A-Z0-9]*'
NUMBER = r'(?!0+(?![0-9]))[0-9]{3,}'


def planning_id(key=CODE, code=CODE):
    """The pattern of a canonical planning ID of project key and type code (any by default), each a group."""
    return f'({key})-({code})-({NUMBER})'


def ticket_type(identifier):
    """The type code of a canonical planning ID, or None when identifier is not one."""
    match = TICKET_ID.fullmatch(identifier) if isinstance(identifier, str) else None
    return match[2] if match else None


def filename_id(stem):
    """The note ID a filename carries ('' when none)."""
    filename = re.match(r'^(' + planning_id() + r')(?:-|$)', stem)
    return filename.group(1) if filename else ''


def note_matches(identifier, file_id, body_id, label, path):
    """Whether a note answers to identifier; Failure('conflicting_id') when its filename and body IDs disagree."""
    if file_id == identifier or body_id == identifier:
        if file_id and file_id != body_id and not (label == 'Request Intake ID' and not body_id):
            raise Failure('conflicting_id', f'Filename and body IDs disagree: {path}')
        return True
    return False


def only_note(matches, identifier):
    """The one note that answers to identifier; Failure('ambiguous_id' or 'not_found') otherwise."""
    if len(matches) != 1:
        raise Failure('ambiguous_id' if matches else 'not_found', f'Expected one note for {identifier}, found {len(matches)}')
    return matches[0]


def link_target(value, project, name, directory):
    """The note path, relative to the project directory, that a wiki-link field names; Failure('invalid_link') when it leaves it."""
    match = re.fullmatch(r'\[\[([^\]|#]+)(?:\|[^\]]+)?\]\]', value)
    prefix = f'tickets-system/{project}/' + (f'{directory}/' if directory else '')
    if not match or not match.group(1).startswith(prefix):
        raise Failure('invalid_link', f'{name} must link to a project {directory} note')
    relative = match.group(1)[len(prefix):]
    if not relative or any(part in ('', '.', '..') for part in relative.split('/')):
        raise Failure('invalid_link', f'Invalid {name} link')
    return relative if relative.endswith('.md') else relative + '.md'


# Intake

REPLAY_OWNER = 'Replay owner (one delivery ticket or verification-only integration checklist in the decomposition)'
INTAKE_FIELDS = ('Title', 'Owner', 'Problem statement', 'Desired outcomes', 'Scope included', 'Scope excluded', 'Confirmation method')
INTAKE_SECTIONS = ('Conversation Evidence', 'Requirement Atoms', 'Decomposition Proposal', 'Traceability Plan')
DEMO_SECTION = 'Demo contract (for delivery intake)'
DEMO_FIELDS = ('Actor, action, and observable result', 'Approved verification target and exposure (usable before the review gate; separate from release target if needed)', 'Steps or command to replay', 'Decision the result informs', 'First show-or-rescope checkpoint', REPLAY_OWNER)


def intake_violations(identifier, meta, body, project_meta, project, require_demo=True):
    """Why an intake is not confirmed and ready for decomposition: its violations, in order."""
    violations, require = _collector('invalid_intake')
    key = project_meta.get('projectKey')
    require(isinstance(key, str) and bool(re.fullmatch(planning_id(re.escape(key), 'R'), identifier)), 'Intake ID must belong to this project')
    require(meta.get('projectKey') == key, 'Intake projectKey must match project')
    require(field(body, 'Project Note') == f'[[tickets-system/{project}/project]]', 'Project Note must identify this project')
    require(meta.get('entity') == 'request-intake', 'Expected request-intake entity')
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


# Ticket readiness

ROLES = ('Delivery', 'Integration checklist')
TICKET_ID = re.compile(planning_id())
STATUSES = ('Draft', 'Ready', 'In Progress', 'Blocked', 'Done', 'Cancelled')
RESUMABLE = ('In Progress', 'Blocked')
TRANSITIONS = {('Ready', 'In Progress'), ('Blocked', 'In Progress'),
               ('In Progress', 'Blocked'), ('In Progress', 'Done')}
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


def admit_planning(planning, brief, ticket_path=None):
    """Whether a delivery's planning ticket and route still match its pin; Failure('invalid_route') otherwise."""
    if planning != brief.get('planning') or (ticket_path and (not planning or planning['path'] != str(ticket_path))):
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


# Ticket transitions

def require_authorization(authorize, reason):
    """Whether a ticket transition is authorized with a reason; Failure('authorization_required') otherwise."""
    if not authorize or not reason or not reason.strip():
        raise Failure('authorization_required', 'Explicit authorization and a reason are required')


def require_recovery_branch(recovery, branch):
    """Whether a recovered ticket transitions from its authorized successor planning branch; Failure('invalid_recovery') otherwise."""
    if recovery['planning'].get('branch') != branch:
        raise Failure('invalid_recovery', 'Return to the authorized successor planning branch')


def admit_transition(old, to, reason, body):
    """Whether a ticket may move from status old to to; Failure naming why not."""
    if not isinstance(old, str) or old not in STATUSES:
        raise Failure('invalid_ticket', 'Expected a canonical ticket status')
    if (old, to) not in TRANSITIONS:
        raise Failure('invalid_transition', 'Requested ticket transition is not permitted')
    if to == 'Blocked' and reason not in body:
        raise Failure('blocker_missing', 'Record the blocker reason in the ticket body before blocking')


def require_brief_pin(brief, opened):
    """Whether the delivery brief belongs to the planning pin; Failure('dispatch_identity') otherwise."""
    if brief.get('record') != opened['record']:
        raise Failure('dispatch_identity', 'Delivery brief differs from the planning pin')


def require_preflight(to, preflight):
    """Whether starting a ticket carries its capability preflight attestation; Failure('preflight_required') otherwise."""
    if to == 'In Progress' and not preflight:
        raise Failure('preflight_required', 'Explicit capability preflight attestation is required')


def require_closure(to, manifest):
    """Whether finishing a ticket names its verified closure manifest; Failure('closure_required') otherwise."""
    if to == 'Done' and not manifest:
        raise Failure('closure_required', 'A verified closure manifest is required')


def journal_pin(history, record):
    """Whether the journal's latest delivery of a ticket, which must be record, is complete; Failure('dispatch_identity') otherwise."""
    if not history or history[-1].get('record') != record:
        raise Failure('dispatch_identity', 'Delivery record differs from the planning journal')
    return history[-1].get('handoff', {}).get('outcome_status') == 'COMPLETE'


def single_pin(record, candidate):
    """The one open planning pin of a ticket: candidate, or Failure('dispatch_identity') when one was already found."""
    if record:
        raise Failure('dispatch_identity', 'Reconcile multiple planning pins for this ticket')
    return candidate


def blocking_record(record, assigned):
    """The delivery record a block applies to: the planning pin or the assigned record, which must agree."""
    if record and assigned and assigned != record:
        raise Failure('dispatch_identity', 'Use the pinned planning delivery record')
    return record or assigned


def require_pin_identity(opened, ticket, root):
    """Whether an opened delivery record pins this ticket and planning checkout; Failure('dispatch_identity') otherwise."""
    if opened['ticket'] != ticket or opened['planning_root'] != str(root):
        raise Failure('dispatch_identity', 'Use the pinned ticket and planning checkout')


# Questions

def question_entry(entries, assignment, writer, answering=False):
    """The pinned ticket dispatch of a question operation, whose writer must match; Failure otherwise.

    entries are (attempt, path, fields, assignment, orchestrator) rows of the ticket's dispatches.
    """
    matches = [entry for entry in entries if entry[3] == assignment]
    if not matches:
        raise Failure('assignment_missing', 'No pinned ticket dispatch matches the assignment')
    if len(matches) != 1:
        raise Failure('assignment_ambiguous', 'Assignment appears in multiple ticket attempts')
    entry = matches[0]
    expected_writer = entry[2].get('writer') if answering else entry[4]
    if expected_writer != writer:
        raise Failure('writer_mismatch', 'Writer does not match this question operation')
    return entry


def require_active_asker(environment, attempt, assignment, writer):
    """Whether a ticket orchestrator asks as its active assignment, attempt and writer; Failure('dispatch_identity') otherwise."""
    if environment.get('SOFTWARE_FACTORY_COMPONENT') == 'ticket_orchestrator' and (
            str(attempt) != environment.get('SOFTWARE_FACTORY_ATTEMPT', '1')
            or assignment != environment.get('SOFTWARE_FACTORY_ASSIGNMENT_ID')
            or writer != environment.get('SOFTWARE_FACTORY_WORKER_NAME')):
        raise Failure('dispatch_identity', 'Use the active ticket assignment, attempt and writer')


def require_body(content):
    """Whether a question or answer body says something; Failure('invalid_body') otherwise."""
    if not content.strip():
        raise Failure('invalid_body', 'Question or answer body must not be empty')


def sequence_file(name):
    """The (kind, digits) of a question or answer original's filename, or None for other files."""
    match = re.fullmatch(r'(question|answer)-([0-9]+)[.]md', name)
    return (match.group(1), match.group(2)) if match else None


def canonical_sequence(digits):
    """The sequence a question filename's digits name; Failure('question_corrupt') when they are not canonical."""
    sequence = int(digits)
    if sequence < 1 or f'{sequence:02d}' != digits:
        raise Failure('question_corrupt', 'Question sequence filename is not canonical')
    return sequence


def require_answered_questions(questions, answers):
    """Whether every answer original has its question; Failure('question_corrupt') otherwise."""
    if not answers <= questions:
        raise Failure('question_corrupt', 'Answer original has no matching question')


def next_sequence(questions):
    """The sequence the next question takes."""
    return max(questions, default=0) + 1


def digest(text):
    """The SHA-256 of a text, as questions and answers record their bodies."""
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def check_original(kind, fields, body, expected):
    """Whether a question or answer original has the expected identity and its recorded body hash; Failure('<kind>_mismatch') otherwise."""
    if (type(fields.get('attempt')) is not int or type(fields.get('sequence')) is not int
            or any(fields.get(key) != value for key, value in expected.items())
            or not body.strip() or fields.get(f'{kind}_sha256') != digest(body)):
        raise Failure(f'{kind}_mismatch', f'{kind.capitalize()} identity or original hash does not match')


def require_earlier_attempt(fields, attempt):
    """Whether a bound answer comes from an attempt before the replacement's; Failure('answer_mismatch') otherwise."""
    if type(fields.get('attempt')) is not int or not 0 < attempt < fields['attempt']:
        raise Failure('answer_mismatch', 'Answer must come from an earlier ticket attempt')


def answer_source_conflicts(prior, attempt, opened, outcome, source, question, assignment):
    """Whether the dispatch an answer came from conflicts with the pin, its paths or its question."""
    return (type(prior.get('attempt')) is not int or prior['attempt'] != attempt
            or any(prior.get(key) != opened[key] for key in ('run', 'ticket', 'factory_run', 'record'))
            or prior.get('outcome') != outcome or prior.get('dispatch', source) != source
            or question.get('assignment') != assignment)


def replacement_conflicts(fields, prior, assignment):
    """Whether a replacement dispatch reuses the answer's assignment or changes its writer."""
    return fields.get('assignment') == assignment or fields.get('writer') != prior['writer']


def binding_sequence(binding):
    """The question sequence an answer binding names, or None when it names none."""
    sequence = binding.get('sequence') if isinstance(binding, dict) else None
    return sequence if type(sequence) is int and sequence >= 1 else None


ANSWER_BINDING_FIELDS = {'answer_binding', 'answer_sha256', 'answer_file_sha256', 'question_sha256', 'question_file_sha256'}


def require_plain_draft(fields, body):
    """Whether a dispatch draft has instructions and no hand-written answer binding; Failure('invalid_draft') otherwise."""
    if not body.strip() or fields.keys() & ANSWER_BINDING_FIELDS:
        raise Failure('invalid_draft', 'Supply assignment instructions without manual answer bindings or digests')


def latest_attempt(attempts, fields):
    """The latest ticket dispatch, which a draft must follow with a new assignment and orchestrator; Failure('dispatch_identity') otherwise."""
    latest = max(attempts, key=lambda row: row[0], default=None)
    if (not latest or fields.get('attempt') != latest[0] + 1
            or fields.get('orchestrator') == latest[4]
            or any(fields.get('assignment') == row[3] for row in attempts)):
        raise Failure('dispatch_identity', 'Expected a new assignment and orchestrator on the next attempt')
    return latest


def require_current_owner(brief, opened, owner, attempt):
    """Whether the pinned brief's latest owner is the latest attempt's; Failure('dispatch_identity') otherwise."""
    if (any(brief.get(key) != opened[key] for key in ('record', 'run', 'ticket'))
            or owner.get('attempt', attempt) != attempt):
        raise Failure('dispatch_identity', 'The latest assignment does not match the pinned brief')


# Project docs

DOC_SECTIONS = {
    "architecture-overview": ("Purpose", "Source Requirements", "Architecture Drivers", "System Context", "Implementation References"),
    "interface-contract": ("Summary", "Provider", "Consumers", "Request / Input", "Response / Output", "Implementation References"),
    "module": ("Purpose", "Responsibilities", "Interfaces", "Related Requirements", "Implementation References"),
    "flow": ("Purpose", "Trigger", "Main Path", "Edge and Failure Paths", "Related Requirements", "Implementation References"),
    "adr": ("Status", "Context", "Decision", "Consequences", "Implementation References"),
}


def missing_sections(kind, body):
    """The required sections a document of this kind lacks, or None when its kind is unclassified."""
    if not isinstance(kind, str) or kind not in DOC_SECTIONS:
        return None
    present = set(re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", body))
    return [heading for heading in DOC_SECTIONS[kind] if heading not in present]


def doc_links(body):
    """The documentation notes a document links to, as written."""
    return [target.strip() for target in re.findall(r"\[\[(docs/[^\]#|]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]", body)]


def implementation_references(body):
    """The implementation references a document's Implementation References section lists, as written."""
    section = re.search(r"(?ims)^#{1,6}\s+Implementation References\s*$([\s\S]*?)(?=^#{1,6}\s|\Z)", body)
    return re.findall(r"`([^`]+)`", section.group(1)) if section else []


def placeholder(reference):
    """Whether an implementation reference is a template placeholder, not a path to check."""
    return "<" in reference


# ID allocation

def _allocation_failed(message):
    raise Failure('allocation_failed', message)


def note_slug(name):
    """The filename slug of a new note's title; Failure('allocation_failed') when it has none."""
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    if not slug or '\n' in name or '\r' in name:
        _allocation_failed('Name must contain a single-line title with ASCII letters or digits')
    return slug


class IssuedIds:
    """The intake and ticket IDs a project has issued, refusing invalid IDs and duplicates."""

    def __init__(self, key, shared, managed_r):
        self.pattern = re.compile(planning_id(re.escape(key)))
        self.shared, self.managed_r = shared, managed_r
        self.found, self.suffixes = {}, {}

    def add(self, identifier, source, external=False):
        """Record an issued ID; Failure('allocation_failed') when it is invalid or collides."""
        match = self.pattern.fullmatch(identifier)
        if not match:
            _allocation_failed(f'Invalid issued ID: {identifier}')
        code, number = match.group(2), int(match.group(3))
        identity = (code, number)
        if identity in self.found and not external:
            _allocation_failed(f'Duplicate issued ID: {identifier}')
        if (self.shared and (code != 'R' or self.managed_r) and number in self.suffixes
                and self.suffixes[number] != identity):
            _allocation_failed(f'Duplicate shared ticket number: {number}')
        self.found[identity] = source
        if code != 'R' or self.managed_r:
            self.suffixes[number] = identity


def inventory_filename_id(key, stem, path):
    """The ID a project note's filename issues ('' when none); Failure('allocation_failed') when it is malformed."""
    filename = re.match(r'^(' + planning_id(re.escape(key)) + r')(?:-|$)', stem)
    file_id = filename.group(1) if filename else ''
    if not file_id and re.match(r'^[A-Z][A-Z0-9]*-[A-Z][A-Z0-9]*-\d+(?:-|$)', stem):
        _allocation_failed(f'Invalid filename ID: {path}')
    return file_id


def inventory_note_id(key, file_id, text, types, path):
    """The (ID, type) a project note issues, ('', None) when none; Failure('allocation_failed') when inconsistent."""
    pattern = re.compile(planning_id(re.escape(key)))
    fields = re.findall(r'(?im)^(Request Intake|Ticket|Epic) ID:[ \t]*([^\n]*)', text)
    if len(fields) > 1:
        _allocation_failed(f'Multiple IDs in {path}')
    ids = [value.strip() for _, value in fields if value.strip().lower() not in ('unallocated', '')]
    if ids and (not pattern.fullmatch(ids[0]) or (fields[0][0].lower() == 'request intake') != (pattern.fullmatch(ids[0]).group(2) == 'R')):
        _allocation_failed(f'Invalid or inconsistent body ID: {path}')
    body_id = ids[0] if ids else ''
    if file_id and body_id and file_id != body_id:
        _allocation_failed(f'Filename/body ID conflict: {path}')
    identifier = file_id or body_id
    if not identifier:
        return '', None
    code = pattern.fullmatch(identifier).group(2)
    if code != 'R' and code not in types and code != 'PI':
        _allocation_failed(f'Unregistered type in {path}')
    if fields and ids and code in types and code != 'R' and fields[0][0].lower() != types[code]['level']:
        _allocation_failed(f'ID field does not match type level: {path}')
    return identifier, code


def filed_feedback(text):
    """The Feedback entry IDs values a PI note files, as written."""
    return re.findall(r'(?im)^[ \t]*-[ \t]+Feedback entry IDs:[ \t]*(.*)$', text)


def allocation_type(kind, code, types):
    """Whether a note of this kind may take type code, and whether it is an epic; Failure('allocation_failed') otherwise."""
    if kind == 'ticket' and code == 'R':
        _allocation_failed('R is reserved for request intakes')
    if kind == 'ticket' and code != 'PI' and code not in types:
        _allocation_failed('Type must be registered in the project')
    return kind == 'ticket' and code != 'PI' and types[code]['level'] == 'epic'


def require_unnumbered_intake(meta, body, stem, key):
    """Whether an existing note is an unnumbered request intake of this project; Failure('allocation_failed') otherwise."""
    if meta.get('entity') != 'request-intake' or meta.get('projectKey') != key:
        _allocation_failed('Existing note must be a project request intake')
    values = re.findall(r'(?im)^Request Intake ID:[ \t]*([^\n]*)', body)
    if len(values) > 1 or (values and values[0].strip().lower() not in ('', 'unallocated')) or re.match(planning_id(re.escape(key), 'R') + r'(?:-|$)', stem):
        _allocation_failed('Existing intake is already numbered or ambiguous')


def filing_location(kind, epic, metadata, project):
    """The project-relative folder a new note of this kind is filed in; Failure('allocation_failed') when invalid."""
    location = metadata.get('intakeFilingLocation', 'intakes') if kind == 'intake' else ('epics' if epic else 'tickets')
    if not isinstance(location, str) or not location:
        _allocation_failed('Invalid filing location')
    if location.startswith(f'tickets-system/{project}/'):
        location = location[len(f'tickets-system/{project}/'):]
    return location


def note_template(kind, code, epic):
    """The (template filename, ID field label) of a new note of this kind and type."""
    template = 'request-intake-template.md' if kind == 'intake' else ('process-improvement-template.md' if code == 'PI' else ('epic-template.md' if epic else 'ticket-template.md'))
    label = 'Request Intake ID' if kind == 'intake' else ('Epic ID' if epic else 'Ticket ID')
    return template, label


def require_single_label(template_body, label):
    """Whether a template has exactly one ID field; Failure('allocation_failed') otherwise."""
    if len(re.findall(r'(?m)^' + re.escape(label) + r':', template_body)) != 1:
        _allocation_failed(f'Template must contain exactly one {label} field')


PI_EVIDENCE = (('Feedback entry IDs', 'feedback_entry_ids'), ('Actor/role', 'actor_role'), ('Run and ticket', 'run_ticket'),
               ('Observation', 'observation'), ('Impact', 'impact'), ('Affected instruction or tool', 'affected_tool'))


def require_pi_evidence(evidence):
    """Whether PI evidence has every sanitized single-line field; Failure('allocation_failed') otherwise.

    A field is substantive as readiness judges it (`meaningful`), so allocation never files evidence that
    `pi_evidence_violations` would reject (ADR-009).
    """
    required = tuple(name for _, name in PI_EVIDENCE)
    if not isinstance(evidence, dict) or any(not isinstance(evidence.get(k), str) or not evidence[k].strip() or '\n' in evidence[k] or '\r' in evidence[k] or not meaningful(evidence[k]) for k in required):
        _allocation_failed('PI evidence must contain substantive single-line feedback_entry_ids, actor_role, run_ticket, observation, impact and affected_tool')


def require_unfiled(consumed, entries):
    """Whether no feedback entry is already filed by another PI ticket; Failure('allocation_failed') otherwise."""
    duplicate = consumed & entries
    if duplicate:
        _allocation_failed(f'Feedback already filed: {", ".join(sorted(duplicate))}')


def fill_pi_evidence(template_body, evidence):
    """A PI template body with its Sanitized Evidence filled in; Failure('allocation_failed') when a field is not unique."""
    for label, key_name in PI_EVIDENCE:
        template_body, count = re.subn(r'(?m)^([ \t]*- ' + re.escape(label) + r':)[^\n]*', lambda m: m.group(1) + ' ' + evidence[key_name], template_body)
        if count != 1:
            _allocation_failed(f'PI template must contain exactly one {label} field')
    return template_body


def allocate_number(kind, code, metadata, found):
    """The number the next note takes: (number, project metadata migrated to issue it, whether counters stay shared).

    found holds the (type, number) of every issued ID.
    """
    metadata = copy.deepcopy(metadata)
    types = metadata['ticketTypes']
    shared = 'nextTicketNumber' in metadata
    high = lambda c: max((number for (typ, number) in found if typ == c), default=0)
    if kind == 'intake':
        number = max(metadata.get('nextIntakeNumber', 1), high('R') + 1)
        if 'nextIntakeNumber' not in metadata:
            if 'R' in types:
                del types['R']
            metadata['nextIntakeNumber'] = high('R') + 1
    else:
        if code == 'PI' and code not in types:
            types[code] = dict(PROCESS_IMPROVEMENT)
            if not shared:
                metadata['nextTicketNumbers'][code] = high(code) + 1
        if shared and 'R' not in types:
            del metadata['nextTicketNumber']
            metadata['nextTicketNumbers'] = {typ: high(typ) + 1 for typ in types}
            shared = False
        if shared:
            number = max(metadata['nextTicketNumber'], max((n for (t, n) in found if t != 'R' or 'R' in types), default=0) + 1)
        else:
            number = max(metadata['nextTicketNumbers'][code], high(code) + 1)
    return number, metadata, shared


def issued_id(key, code, number):
    """The ID of the note number of type code in project key."""
    return f'{key}-{code}-{number:03d}'


def advance_counter(metadata, kind, code, shared, number):
    """The project metadata with the counter that issued number moved past it."""
    metadata = copy.deepcopy(metadata)
    if kind == 'intake':
        metadata['nextIntakeNumber'] = number + 1
    elif shared:
        metadata['nextTicketNumber'] = number + 1
    else:
        metadata['nextTicketNumbers'][code] = number + 1
    return metadata


def number_intake(text, identifier):
    """An existing intake's text with its Request Intake ID set to identifier."""
    if re.search(r'(?im)^Request Intake ID:', text):
        return re.sub(r'(?im)^Request Intake ID:[^\n]*', f'Request Intake ID: {identifier}', text, count=1)
    parts = text.splitlines(keepends=True)
    end = next(i for i in range(1, len(parts)) if parts[i].strip() == '---')
    parts.insert(end + 1, f'Request Intake ID: {identifier}\n')
    return ''.join(parts)


def new_note_body(template_body, label, identifier, name, project):
    """A new note's body from its template: its ID, title and project filled in and its source intake cleared."""
    template_body = re.sub(r'(?m)^' + label + r':[^\n]*', lambda _: f'{label}: {identifier}', template_body, count=1)
    template_body = re.sub(r'(?m)^Title:[^\n]*', lambda _: f'Title: {name}', template_body, count=1)
    template_body = re.sub(r'(?m)^Project Note:[^\n]*', lambda _: f'Project Note: [[tickets-system/{project}/project]]', template_body, count=1)
    return re.sub(r'(?im)^([ \t]*(?:- )?Source intake:)[^\n]*', r'\1', template_body, count=1)


# Bootstrap

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEY = re.compile(r"[A-Z][A-Z0-9]*\Z")


def _bootstrap_invalid(message):
    raise Failure("bootstrap_invalid", message)


def default_types():
    """The ticket types a new project gets when none are given."""
    return {"E": {"name": "Epic", "level": "epic"}, "T": {"name": "Task", "level": "ticket"}}


def bootstrap_types(value):
    """The ticket types a new project registers, PI included; Failure('bootstrap_invalid') when the requested ones are invalid."""
    if not isinstance(value, dict) or not value:
        _bootstrap_invalid("Ticket types must be a non-empty JSON object")
    types = dict(value)
    if "R" in types:
        _bootstrap_invalid("R is reserved for Request Intake and cannot be configured as a ticket type")
    if "PI" in types and not process_improvement_type(types.pop("PI")):
        _bootstrap_invalid("PI is reserved for Process Improvement tickets")
    for code, definition in types.items():
        if not isinstance(code, str) or not KEY.fullmatch(code) or not isinstance(definition, dict):
            _bootstrap_invalid("Ticket type codes and definitions are invalid")
        if not isinstance(definition.get("name"), str) or not definition["name"].strip() or definition.get("level") not in ("epic", "ticket"):
            _bootstrap_invalid(f"Ticket type definition is invalid: {code}")
    if {definition["level"] for definition in types.values()} != {"epic", "ticket"}:
        _bootstrap_invalid("At least one ordinary epic and one ordinary ticket type are required")
    types["PI"] = PROCESS_IMPROVEMENT
    return types


def require_project_identity(slug, name, key):
    """Whether a new project's slug, name and key are well formed; Failure('bootstrap_invalid') otherwise."""
    if not isinstance(slug, str) or not SLUG.fullmatch(slug):
        _bootstrap_invalid("Project slug must be lowercase kebab-case")
    if not isinstance(name, str) or not name.strip():
        _bootstrap_invalid("Project name must not be empty")
    if not isinstance(key, str) or not KEY.fullmatch(key):
        _bootstrap_invalid("Project key must contain uppercase alphanumeric characters only")


def require_reuse_root_alone(workspace_slug, reuse):
    """Whether reusing the planning root names no other workspace; Failure('bootstrap_invalid') otherwise."""
    if workspace_slug is not None or reuse is not None:
        _bootstrap_invalid("--reuse-root cannot be combined with --workspace-slug or --reuse")


def require_workspace_slug(workspace_slug):
    """Whether a workspace slug is lowercase kebab-case; Failure('bootstrap_invalid') otherwise."""
    if not SLUG.fullmatch(workspace_slug):
        _bootstrap_invalid("Workspace slug must be lowercase kebab-case")


def strictly_inside(path, root):
    """Whether path lies strictly below root."""
    try:
        return path.is_relative_to(root) and path != root
    except AttributeError:
        return path != root and root in path.parents


def new_project(name, key, types):
    """The metadata of a new project: its types, each with a first per-type counter, and separate intake numbering."""
    return {
        "name": name.strip(), "projectKey": key, "ticketTypes": types,
        "nextTicketNumbers": {code: 1 for code in types}, "nextIntakeNumber": 1,
    }


def require_scaffold(parsed, metadata):
    """Whether published project metadata is the requested scaffold; Failure('bootstrap_verification') otherwise."""
    if validate_project(parsed) != metadata["projectKey"] or any(parsed.get(key) != value for key, value in metadata.items()):
        raise Failure("bootstrap_verification", "Published project metadata did not match the requested scaffold")
