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
_MARKER = re.compile(r' {0,3}(?:[-*+]|\d{1,9}[.)]) {1,4}')
_FENCE = re.compile(r'( {0,3})(`{3,}|~{3,})(.*)')
_CLOSER = re.compile(r' {0,3}(`{3,}|~{3,}) *')
_BLOCK = re.compile(r' {0,3}(?:>|#{1,6}(?: |$)|([-*_])(?: *\1){2,} *$)')  # A quote, heading or break starts here.
_ITEM = re.compile(r'( {0,3}(?:[-*+]|\d{1,9}[.)]))( *)')


def _item(line, start=0):
    """The content column of the list item a line opens at start, or None: also an empty item, such as `+`."""
    item = _ITEM.match(line, start)
    if not item or (not item[2] and item.end() < len(line)):
        return None
    if item.end() == len(line) or len(item[2]) > 4:  # Empty, or indented code: content starts one space in.
        return item.end(1) + 1
    return item.end()


def _unquote(line, depth):
    """The line inside depth block-quote markers, or None when it has fewer: its block quote has ended."""
    for _ in range(depth):
        inner = line.lstrip(' ')
        if len(line) - len(inner) > 3 or not inner.startswith('>'):
            return None
        line = inner[2:] if inner.startswith('> ') else inner[1:]
    return line


def _opened_fence(line):
    """The code fence a line opens, as (quote depth, content column, fence), or None.

    The fence may sit in block quotes and list items, as in > - ```diff; its content column is where the lines
    of its list item start, or 0 for a fence without a list marker on its line.
    """
    depth = 0
    while (inner := _unquote(line, 1)) is not None:
        depth, line = depth + 1, inner
    column = 0
    while (marker := _MARKER.match(line)):
        column, line = column + marker.end(), line[marker.end():]
    opened = _FENCE.fullmatch(line)
    if not opened or (opened[2][0] == '`' and '`' in opened[3]):  # CommonMark: no backtick after one.
        return None
    return depth, column, opened[2]


def _in_fence(line, fence):
    """Whether a line stays inside an open fence, and whether it closes it: (inside, closes).

    A line leaves the fence's container when it has fewer block-quote markers, or is not blank and starts
    left of the content column; the fence ends there. Only a fence in that container closes it.
    """
    depth, column, opener = fence
    inner = _unquote(line, depth)
    if inner is None:
        return False, False
    indent = len(inner) - len(inner.lstrip(' '))
    if inner.strip() and indent < column:
        return False, False
    closing = _FENCE.fullmatch(inner[column:]) if indent >= column else None
    return True, bool(closing and closing[2][0] == opener[0] and len(closing[2]) >= len(opener)
                      and not closing[3].strip())


def _fenced(texts):
    """The indices of the lines that fenced code blocks hold, read a line at a time as CommonMark reads them.

    A fence inside a list item ends with the item, so the open items are followed: an item stays open through
    blank lines, indented lines and the lazy lines of its paragraph. Where unsure, an item is kept open, which
    can only show more lines. A fence at the margin that never closes hides nothing, unlike in CommonMark: it is
    read as a line, so a stray or misread opening fence cannot hide what follows it (ADR-039).
    """
    lines = [text.expandtabs(4) for text in texts]
    below, longest = [None] * len(lines), {'`': 0, '~': 0}  # The longest closing fence of each kind below.
    for index in range(len(lines) - 1, -1, -1):
        below[index] = dict(longest)
        closing = _CLOSER.fullmatch(lines[index])
        if closing:
            longest[closing[1][0]] = max(longest[closing[1][0]], len(closing[1]))
    hidden, fence, items, paragraph = set(), None, [], False
    for index, line in enumerate(lines):
        if fence:
            inside, closes = _in_fence(line, fence)
            if inside:
                hidden.add(index)
                fence = None if closes else fence
                continue
            fence, paragraph = None, False  # Its container ended here: this line is read as Markdown again.
        if not line.strip():
            paragraph = False
            continue
        opened, column = _opened_fence(line), _item(line)
        indent = len(line) - len(line.lstrip(' '))
        if not (paragraph and not (opened or column or _BLOCK.match(line))):  # Not a lazy line of a paragraph.
            while items and indent < items[-1]:
                items.pop()
        while column:
            items.append(column)
            column = _item(line, column) if column < len(line) else None
        if opened and opened[:2] == (0, 0):
            opened = (0, items[-1], opened[2]) if items else opened  # A fence a list item holds.
            if opened[1] == 0 and below[index][opened[2][0]] < len(opened[2]):
                opened = None  # It never closes.
        if opened:
            hidden.add(index)
        fence, paragraph = opened, not opened and not _BLOCK.match(line)
    return hidden


def patch_text(body):
    """Why a note body holds patch text instead of Markdown, or None (#183).

    An agent that writes a note from a diff can leave its markers in: `+- Blocker: ...` is then a paragraph,
    not the list item it was meant to be, and the factory no longer reads it as one. Lines such as `+1 from
    review` are left alone, and so is a diff quoted in a fenced code block. A line starting `+- ` is read as a
    marker even where it was meant as plus-minus (ADR-039).
    """
    texts = [line.rstrip() for line in body.splitlines()]
    hidden = _fenced(texts)
    found, blank = [], []
    for index, text in enumerate(texts):
        if index in hidden:
            continue
        if _PATCH.fullmatch(text):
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
