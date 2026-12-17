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


def _collector(code):
    violations = []

    def require(condition, message):
        if not condition:
            violations.append({'code': code, 'message': message})
    return violations, require
