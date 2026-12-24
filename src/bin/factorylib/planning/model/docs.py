"""Project docs."""
import re

from .bodies import meaningful, section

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


_ADR_TEMPLATE = ('What problem, requirement, constraint, or tradeoff led to this decision.', 'What was decided. Keep this explicit and current.')


def _heading(body, name):
    """The text under a heading that starts with name, down to the next heading of its level or above."""
    found = re.search(rf"(?im)^(#{{1,6}})[ \t]+{name}[^\n]*\n", body)
    if not found:
        return ''
    tail = body[found.end():]
    end = re.search(rf"(?m)^#{{1,{len(found[1])}}}[ \t]", tail)
    return (tail[:end.start()] if end else tail).strip()


def _labelled(text, label):
    """Whether a labelled entry has text of its own, on its line or on the next."""
    return any(meaningful(found) for found in re.findall(
        rf"(?im)^[ \t]*(?:[-*][ \t]+)?\**(?:{label})[^:\n]*:\**[ \t]*(?:\n[ \t]+)?([^\s\-*][^\n]*)", text))


def adr_gaps(body):
    """What an ADR lacks to stand as a decision taken: accepted, reasoned, with a rejected alternative and a cost."""
    gaps = []
    if not re.match(r'\**Accepted\b', _heading(body, 'Status')):
        gaps.append('the status Accepted')
    for name in ('Context', 'Decision'):
        text = _heading(body, name).partition('Status discipline:')[0]  # The template's own guidance.
        for sentence in _ADR_TEMPLATE:
            text = text.replace(sentence, '')
        if not meaningful(text.strip()):
            gaps.append(f'a {name} of its own')
    alternatives = _heading(body, 'Alternatives')
    if not _labelled(alternatives, 'alternative|option') and not re.search(r'(?m)^#{2,6}[ \t]+\S', alternatives):
        gaps.append('a named "Alternative:"')
    if not _labelled(alternatives, 'why not'):
        gaps.append('its "Why not chosen:"')
    if not _labelled(_heading(body, 'Consequences'), 'negative|trade-?offs?|costs?'):
        gaps.append('a consequence under "Negative/tradeoff:"')
    return gaps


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
