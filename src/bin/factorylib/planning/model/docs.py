"""Project docs."""
import re

from .bodies import section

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
