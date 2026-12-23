"""Schedule records: the only code that parses the factory's scheduling records."""
import json


def parse_owner(raw):
    """The scheduling owner (`factory/owner.lock/owner.json`), from its bytes or text."""
    return json.loads(raw)


def parse_process(raw):
    """The harness process a coordinator's launcher recorded, from its environment."""
    return json.loads(raw)
