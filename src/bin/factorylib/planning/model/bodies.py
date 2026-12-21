"""Note bodies: fields and sections of a vault note."""
import re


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


# Diff markers Markdown never produces, at the start of a line: an added blank line, an added list item or
# heading, a hunk header, a file header.
_PATCH = re.compile(r'\+|\+(?:[-*] |#{1,6} ).*|@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@.*'
                    r'|(?:\+\+\+|---) (?:[ab]/|/dev/null).*|diff --git .*')
_FENCE = re.compile(r' {0,3}(`{3,}|~{3,})(.*)')


def patch_text(body):
    """Why a note body holds patch text instead of Markdown, or None (#183).

    An agent that writes a note from a diff can leave its markers in: `+- Blocker: ...` is then a paragraph,
    not the list item it was meant to be, and the factory no longer reads it as one. Only markers Markdown never
    produces count, so a line such as `+1 from review` is left alone, and so is a diff quoted in a fenced code
    block.
    """
    found, fence = [], None
    for line in body.splitlines():
        opened = _FENCE.fullmatch(line.rstrip())
        if fence:
            if opened and opened[1][0] == fence[0] and len(opened[1]) >= len(fence) and not opened[2].strip():
                fence = None
            continue
        if opened:
            fence = opened[1]
        elif _PATCH.fullmatch(line.rstrip()):
            found.append(line.rstrip())
    if not found:
        return None
    shown = '; '.join(repr(line[:60]) for line in found[:3]) + ('; ...' if len(found) > 3 else '')
    return (f'The note holds patch text, not Markdown ({shown}): remove the diff markers so each line reads as '
            'Markdown, or quote a diff in a fenced code block')


def _collector(code):
    violations = []

    def require(condition, message):
        if not condition:
            violations.append({'code': code, 'message': message})
    return violations, require
