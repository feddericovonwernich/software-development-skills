"""Retained evidence: is it execution output? (ADR-025)

One answer for progress (does this submission prove execution?) and for a gate's bound proof (does
this field cite an observation?). The callers observe the facts: whether an authored capture of the
same bytes sits in the evidence directory, and whether the retained bytes are blank.
"""
import re

_ROUND = re.compile(r'round-[0-9]{2,}')

# Why retained evidence is not execution output.
NOT_OUTPUT = {
    'authored': 'Typed through the authored evidence tool, not captured from a run',
    'not_captured': "Not a capture of a run's output file under its digest",
    'empty': 'The captured output is empty',
}


def evidence_directory(path):
    """The delivery-root-relative round evidence directory that holds a retained path, or None."""
    parts = path.split('/')
    for index, part in enumerate(parts[:-2]):
        if _ROUND.fullmatch(part) and parts[index + 1] == 'evidence':
            return '/'.join(parts[:index + 2])
    return None


def authored_twin(path, digest):
    """Where an authored capture of the same bytes would sit, for the caller to observe; None outside a round."""
    directory = evidence_directory(path)
    return f'{directory}/authored/{digest}' if directory else None


def execution_output(path, digest, *, authored, empty):
    """Is this retained evidence execution output? None when it is, else the reason it is not (a NOT_OUTPUT key).

    Execution output is a file the factory captured under its digest in a round's evidence directory
    (`<round>/evidence/<sha256>/<name>`), as `--evidence`, `factory_capture_evidence` with a file, and an
    observed check's retained outputs (ADR-023) are. Text typed through the authored evidence tool, a second
    capture of such text (authored: an authored capture of the same bytes sits beside it), a worktree
    snapshot and a capture placed at a chosen name are not; nor is blank output.
    """
    directory = evidence_directory(path)
    rest = path[len(directory) + 1:].split('/') if directory else []
    if rest[:1] == ['authored'] or authored:
        return 'authored'
    if len(rest) != 2 or rest[0] != digest:
        return 'not_captured'
    if empty:
        return 'empty'
    return None
