"""Planning content: what a pull request of a project's planning branch may change without its owner (ADR-045). Pure."""
import re

COUNTERS = ('nextTicketNumbers', 'nextTicketNumber', 'nextIntakeNumber')
PERMISSIONS_RECORD = 'standing-permissions.md'
_INSTRUCTIONS = {'agents.md', 'claude.md', 'gemini.md', 'copilot-instructions.md'}
REGULAR = '100644'


def permission_record_project(path):
    """The project whose permission record this repository path is, or None."""
    found = re.fullmatch(r'obsidian-vault/tickets-system/([^/]+)/' + re.escape(PERMISSIONS_RECORD), path)
    return found[1] if found else None


def planning_kind(path, mode, slug, intakes='intakes'):
    """What planning content of the project a changed path is, or None when it is the owner's.

    mode is its Git mode after the change, or None when it is removed: only regular files that are not executable count.
    """
    parts = path.split('/')
    if any(part.startswith('.') for part in parts) or parts[-1].lower() in _INSTRUCTIONS or not path.endswith('.md'):
        return None
    if mode != REGULAR:
        return None
    if path.startswith(f'obsidian-vault/docs/{slug}/'):
        return 'document'
    folder = f'obsidian-vault/tickets-system/{slug}/'
    if path == folder + 'project.md':
        return 'project'
    for kind, name in (('ticket', 'tickets'), ('epic', 'epics'), ('intake', intakes.strip('/'))):
        if name and '..' not in name.split('/') and path.startswith(f'{folder}{name}/'):
            return kind
    return None


def _same(before, after):
    """Equality of YAML data that keeps types apart: 1, 1.0 and true are three values."""
    if type(before) is not type(after):
        return False
    if isinstance(before, dict):
        return list(before) == list(after) and all(_same(before[key], after[key]) for key in before)
    if isinstance(before, list):
        return len(before) == len(after) and all(map(_same, before, after))
    return before == after


def _raised(before, after):
    return type(before) is int and type(after) is int and before > 0 and after >= before


def counters_only(before, after):
    """Whether two valid versions of a project's note differ only in the allocator's counters, none of them lowered.

    Each version is `{metadata, body, comments}`. The counter schema and its keys must be the same: registering a ticket type
    or moving to another schema changes what the project is, not only how far it has counted.
    """
    if before is None or after is None or before['body'] != after['body'] or before['comments'] != after['comments']:
        return False
    old, new = before['metadata'], after['metadata']
    if not _same({key: value for key, value in old.items() if key not in COUNTERS},
                 {key: value for key, value in new.items() if key not in COUNTERS}):
        return False
    for key in COUNTERS:
        if (key in old) != (key in new):
            return False
        if key not in old:
            continue
        if isinstance(old[key], dict):
            if (not isinstance(new[key], dict) or old[key].keys() != new[key].keys()
                    or not all(_raised(old[key][code], new[key][code]) for code in old[key])):
                return False
        elif not _raised(old[key], new[key]):
            return False
    return True


def intake_confirmed(metadata, interpretation):
    """Whether an intake says, in either place, that its interpretation is confirmed."""
    return metadata.get('status') == 'Confirmed' or interpretation.strip() == 'Confirmed'


def planning_problems(changes):
    """Why a planning pull request is the owner's to merge.

    changes lists each path that differs from the base (`final`) or that an outgoing commit touches: `path`, `kind`
    (planning_kind's answer), `removed`, `settled`, whether `project.md` differs in the counters only, and `intake`: for a note that
    says it is a Confirmed intake at the head, in whatever folder, Intake's answer about its text there, or `unreadable`. Commits in
    between are not asked about their intakes: the base keeps only the last text. A note that the branch itself added and
    removed again is gone, not removed.
    """
    found = {}
    for change in changes:
        path, code, following = change['path'], 'owner_content', {}
        if change['removed'] and change['final']:
            message = f'It removes or renames {path}, to which other notes may link'
        elif permission_record_project(path):
            message = f'It changes the permission record {path}'
        elif change['kind'] is None:
            message = f'{path} is not planning content of this project'
        elif change['kind'] == 'project' and not change['settled']:
            message = f'{path} changes more than the counters'
        elif change['intake'] == 'unreadable':
            message = f'{path} is an intake that cannot be read'
        elif change['intake'] and change['intake']['answer'] != 'confirmed':
            code, message = 'intake_unconfirmed', change['intake']['reason']
            following = dict(intake=change['intake']['id'])
        else:
            continue
        found.setdefault(path, dict(code=code, path=path, message=message, **following))
    return list(found.values())
