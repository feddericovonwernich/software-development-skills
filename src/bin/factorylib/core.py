from functools import lru_cache
import json
import math
from pathlib import Path
import pickle
import re

try:
    import yaml
except ModuleNotFoundError:
    raise SystemExit("factory requires PyYAML; install it with `python3 -m pip install PyYAML`") from None


# Factory home: an installed .software-factory directory, or src/ in a source checkout.
HOME = Path(__file__).resolve().parents[2]
# An installation keeps the resources it ships beside its code. A checkout keeps them in resources/,
# beside src/, with factory-models.json at their top rather than in bin/.
CHECKOUT_RESOURCES = HOME.parent / 'resources' if HOME.name == 'src' else None


def resource(name):
    """A shipped resource, named by its path under .software-factory/, in an installation or a checkout."""
    if CHECKOUT_RESOURCES is None:
        return HOME / name
    return CHECKOUT_RESOURCES / ('factory-models.json' if name == 'bin/factory-models.json' else name)


class Failure(Exception):
    """A refusal. details, when given, are merged into the reported violation beside its code and message."""

    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


class UniqueSafeLoader(getattr(yaml, 'CSafeLoader', yaml.SafeLoader)):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in mapping
            except TypeError as exc:
                raise yaml.constructor.ConstructorError(None, None, "unhashable key", key_node.start_mark) from exc
            if duplicate:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key: {key}", key_node.start_mark)
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def component(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', value):
        raise Failure('invalid_component', f'Invalid path component: {value!r}')
    return value


@lru_cache(maxsize=1024)
def _parsed(text):
    return pickle.dumps(yaml.load(text, Loader=UniqueSafeLoader))


def parse_frontmatter(text):
    """The YAML frontmatter of any record, refusing duplicate keys. Record publication compares it.

    One check of a long delivery reads the same records many times. The files are read every time, but equal text is
    parsed once, and every caller gets a value of its own.
    """
    return pickle.loads(_parsed(text))


def load_note(path, *, raw=None):
    try:
        text = path.read_text(encoding='utf-8') if raw is None else raw.decode('utf-8')
        parts = text.splitlines(keepends=True)
        if not parts or parts[0].strip() != '---':
            raise Failure('invalid_frontmatter', f'Missing frontmatter in {path}')
        end = next((i for i in range(1, len(parts)) if parts[i].strip() == '---'), None)
        if end is None:
            raise Failure('invalid_frontmatter', f'Unterminated frontmatter in {path}')
        metadata = parse_frontmatter(''.join(parts[1:end]))
        if not isinstance(metadata, dict):
            raise Failure('invalid_frontmatter', f'Frontmatter must be a mapping in {path}')
        return metadata, ''.join(parts[end + 1:])
    except (ValueError, OverflowError, yaml.YAMLError):
        raise Failure('invalid_frontmatter', f'Invalid frontmatter in {path}') from None


def json_safe(value, active=None):
    from datetime import date, datetime

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite number")
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple, dict)):
        active = set() if active is None else active
        identity = id(value)
        if identity in active:
            raise ValueError("cyclic data")
        active.add(identity)
        try:
            if isinstance(value, dict):
                if not all(isinstance(key, str) for key in value):
                    raise ValueError("non-string mapping key")
                return {key: json_safe(item, active) for key, item in value.items()}
            return [json_safe(item, active) for item in value]
        finally:
            active.remove(identity)
    raise ValueError("unsupported data")


def result(data, judgment_required=(), violations=()):
    violations = list(violations)
    return {'ok': not violations, 'violations': violations,
            'judgment_required': list(judgment_required), 'data': data}


def parse_input(text):
    """JSON the caller passed in: an argument value, or the text of a file an argument names.

    Not a record: records are parsed only by their aggregate's records.py."""
    return json.loads(text)


def configured_models():
    """The installation's model routing (bin/factory-models.json)."""
    return json.loads(resource('bin/factory-models.json').read_text())
