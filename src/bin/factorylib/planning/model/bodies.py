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


# Diff markers at the start of a line that Markdown does not write: an added list item or heading, a hunk
# header, a file header. A lone `+`, an added blank line, is also an empty list item, so it only counts beside them.
_PATCH = re.compile(r'\+(?:[-*][ \t]|#{1,6}[ \t]).*|@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@.*'
                    r'|(?:\+\+\+|---) (?:[ab]/|/dev/null).*|diff --git .*')
# A code fence, also one inside a list item or block quote: - ```diff, an indented ```, > ~~~.
_FENCE = re.compile(r'(?:[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+|[ \t]*>[ \t]?)*[ \t]*(`{3,}|~{3,})(.*)')


def patch_text(body):
    """Why a note body holds patch text instead of Markdown, or None (#183).

    An agent that writes a note from a diff can leave its markers in: `+- Blocker: ...` is then a paragraph,
    not the list item it was meant to be, and the factory no longer reads it as one. Lines such as `+1 from
    review` are left alone, and so is a diff quoted in a fenced code block. A line starting `+- ` is read as a
    marker even where it was meant as plus-minus (ADR-039).
    """
    found, blank, fence = [], [], None
    for line in body.splitlines():
        text = line.rstrip()
        opened = _FENCE.fullmatch(text)
        if fence:
            if opened and opened[1][0] == fence[0] and len(opened[1]) >= len(fence) and not opened[2].strip():
                fence = None
            continue
        if opened and not (opened[1][0] == '`' and '`' in opened[2]):  # CommonMark: no backtick after one.
            fence = opened[1]
        elif _PATCH.fullmatch(text):
            found.append(text)
        elif text == '+':
            blank.append(text)
    if not found:
        return None
    found += blank  # Shown after the markers that decided it.
    shown = '; '.join(repr(line[:60]) for line in found[:3]) + ('; ...' if len(found) > 3 else '')
    return (f'The note holds patch text, not Markdown ({shown}): remove the diff markers so each line reads as '
            'Markdown, or quote a diff in a fenced code block')


def _collector(code):
    violations = []

    def require(condition, message):
        if not condition:
            violations.append({'code': code, 'message': message})
    return violations, require
