"""Coordination history: the private, append-only archive of a run's coordination originals."""
import re

from ....core import Failure


COORDINATION_SCHEMA = 'factory-coordination-v1'


def check_coordination_names(names):
    """Refuse a coordination history with unknown or interrupted event names."""
    for number, name in enumerate(names, 1):
        if not name.startswith(f'{number:08}-') or not re.fullmatch(r'[0-9]{8}-[a-f0-9]{64}\.json', name):
            raise Failure('invalid_archive', 'Unknown or interrupted coordination history')
    return names


def check_coordination_event(event, run):
    """Refuse a coordination event of another schema or run, or with malformed files."""
    if (not isinstance(event, dict) or event.get('schema') != COORDINATION_SCHEMA or event.get('run') != run
            or not isinstance(event.get('action'), str) or not isinstance(event.get('planning_root'), str)
            or not event['planning_root'].startswith('/') or not isinstance(event.get('files'), list)
            or any(not isinstance(item, dict) or not isinstance(item.get('path'), str)
                   or not item['path'].startswith('/') or not isinstance(item.get('sha256'), str)
                   or not re.fullmatch('[0-9a-f]{64}', item['sha256']) for item in event['files'])):
        raise Failure('invalid_archive', 'Unknown or malformed coordination event')
    return event


def require_coordinator(env):
    """Refuse coordination history to anyone but the coordinator or workspace owner."""
    if (env.get('SOFTWARE_FACTORY_COMPONENT') not in (None, '', 'factory_orchestrator')
            or env.get('SOFTWARE_FACTORY_WORKER_NAME') or env.get('SOFTWARE_FACTORY_DELIVERY_RECORD')):
        raise Failure('dispatch_identity', 'Only the coordinator or workspace owner may inspect coordination history')
