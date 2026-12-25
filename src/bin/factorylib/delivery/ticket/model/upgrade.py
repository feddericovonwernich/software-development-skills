"""Upgrade: restarting the original ticket session on a new factory build (cli/upgrade.py).

The upgrade history is a chain of startup reservations, each with an optional startup receipt and,
once acknowledged, its one committed prompt. After a prompt the chain goes on only for another build (ADR-054).
Runtime observations a command makes only on the branch that needs them are callables, so it reads no more than before.
"""
from uuid import UUID

from ....core import Failure


def upgrade_held(reason):
    """The Failure an upgrade that cannot proceed raises."""
    return Failure('upgrade_held', reason)


def check_upgrade_reservation(reservation, previous, binding, valid_pane, prompted=None):
    """Refuse a startup reservation that does not follow `previous`, bind the execution, or name a build, session and pane.

    `prompted` is the build of the reservation before it, if that one was prompted: only another build restarts its
    session. `valid_pane(pane)` says whether a pane id is a Herdr pane.
    """
    if not (reservation.get('previous') == previous and binding.items() <= reservation.items()
            and isinstance(reservation.get('build'), str) and reservation['build'].startswith('sha256:')
            and reservation['build'] != prompted
            and isinstance(reservation.get('session'), dict) and reservation['session'].get('id')
            and isinstance(reservation.get('pane'), str) and valid_pane(reservation['pane'])):
        raise upgrade_held('Conflicting startup reservation')


def check_upgrade_receipt(receipt, digest, reservation):
    """Refuse a startup receipt that does not acknowledge its reservation's digest, pane, build and session."""
    if not (receipt.get('upgrade_sha256') == digest and receipt.get('pane') == reservation['pane']
            and receipt.get('build') == reservation.get('build') and receipt.get('instance')
            and isinstance(receipt.get('session'), dict) and isinstance(receipt['session'].get('path'), str)
            and reservation['session'].items() <= receipt['session'].items()):
        raise upgrade_held('Conflicting startup receipt')


def check_upgrade_prompt(receipt, receipt_sha256, prompt):
    """Refuse a prompt that does not commit exactly the startup receipt before it.

    `prompt()` reads the prompt record.
    """
    if not (receipt and prompt() == {'started_sha256': receipt_sha256}):
        raise upgrade_held('Conflicting or uncertain upgrade prompt')


def require_current_build(reservation, build):
    """Refuse an upgrade host reserved for another factory build than this one."""
    if reservation['build'] != build:
        raise upgrade_held('Upgrade host belongs to another factory build')


def require_upgrade_host(current, token, instance):
    """Refuse a process other than the acknowledged upgraded host: the prompted reservation and its instance."""
    if (not current or not current.sent or current.digest != token
            or current.receipt.get('instance') != instance):
        raise Failure('execution_stale', 'Only the acknowledged upgraded ticket host may continue')


def require_upgraded_session(pane, located, status, settled):
    """Refuse an upgraded host whose pane is not the unique located session, settled or working."""
    if pane != located or status not in (*settled, 'working'):
        raise Failure('execution_stale', 'Reconcile the unique upgraded ticket session before continuing')


def require_attachable(current, component_name, token, instance, root, worktree, session, *, caller, matches):
    """Refuse attaching a startup host other than the reserved one, or a second time.

    A startup receipt alone is not writer authority: the scheduler must still rediscover the host and
    commit the single prompt. `caller()` is the calling pane; `matches()` whether the transcript is the session's.
    """
    if not (current and not current.receipt and component_name == 'ticket_orchestrator'
            and current.digest == token and instance
            and current.reservation['pane'] == caller() and root == worktree
            and current.reservation['session'].items() <= session.items() and matches()):
        raise upgrade_held('Wrong or duplicate upgraded native host')


def upgrade_receipt(current, session, instance):
    """The startup receipt an attached host publishes for its reservation."""
    return dict(upgrade_sha256=current.digest, pane=current.reservation['pane'], session=session,
                instance=instance, build=current.reservation['build'])


def require_native_owner(owner):
    """Refuse an upgrade scheduled by a pane-only owner rather than the native scheduling session."""
    if not (owner.get('session_id') or owner.get('session')):
        raise upgrade_held('Expected the native scheduling session, not a pane-only owner')


def require_upgrade_pin(history, dispatch):
    """Refuse upgrading a dispatch that is not the ticket's latest unaccepted journal pin."""
    if not (history and history[-1].get('dispatch') == dispatch and 'handoff' not in history[-1]):
        raise upgrade_held('Expected the latest unaccepted scheduling pin')


def require_original_host(session, build, matches):
    """Refuse an upgrade without the original launch host, an identified build and the original session's
    transcript on its harness.

    `build()` is this factory's build; `matches()` says whether the session's recorded transcript, read by
    the session's harness adapter, is still the session's.
    """
    if not (session and 'id' in session and build() != 'unknown'):
        raise upgrade_held('Expected the original launch host and an identified factory build')
    try:
        valid = str(UUID(session['id'])) == session['id']
    except ValueError:
        valid = False
    if not (valid and ('path' not in session or matches())):
        raise upgrade_held('Missing or conflicting original session transcript on its harness')


def _prompted_before(current, build):
    """Whether the last restart was prompted on another build than this one. No command lets that host write any more
    (require_current_build), so its session is stopped and restarted like the original, with a prompt of its own."""
    return bool(current and current.sent and current.reservation['build'] != build)


def upgrade_hold(current, status, build):
    """What an upgrade to `build` does before reconciling the delivery: (action, reason), or None to go on."""
    if current and current.sent and not _prompted_before(current, build):
        return 'reconcile_prompt', 'Prompt committed, delivery uncertain; inspect the original session, never repeat it'
    if status in ('working', 'blocked'):
        return 'wait', 'Original session is still active'
    return None


def require_upgradable_delivery(delivery):
    """Refuse an upgrade while the delivery has questions, or violations other than its missing outcome."""
    if not (not delivery.get('questions') and 'violations' in delivery
            and not any(v['code'] != 'outcome_missing' for v in delivery['violations'])):
        raise upgrade_held('Reconcile the delivery originals, questions and effects')


def upgrade_action(current, status, settled, panes, build):
    """What an upgrade of a reconciled, inactive delivery to `build` does: (action, reason).

    'stop_required' for an idle session no startup of this upgrade replaced, 'prompt' for an acknowledged startup, and
    'resume' once the previous session and any pending startup are gone. `panes` are the live panes.
    """
    if _prompted_before(current, build):
        current = None  # Its startup is complete, so only the session itself can still be there.
    if not current and status in settled:
        return 'stop_required', 'Have the operator stop only this verified idle session, then recheck'
    if current and current.receipt and status in settled:
        return 'prompt', None
    if not (status == 'missing' and (not current or current.reservation['pane'] not in panes)):
        raise upgrade_held('Cannot prove the previous session and any pending startup are gone')
    return 'resume', None


def require_prompt_target(current, pane, status, locate):
    """Refuse prompting unless the acknowledged startup is the located session in its reserved pane.

    `locate()` is the (status, pane) of the receipt's session.
    """
    if not (pane == current.receipt['pane'] and locate() == (status, pane)):
        raise upgrade_held('Reconcile the changed upgraded session before prompting')


def require_startup_pane(pane, panes, agents, shell_only):
    """Refuse a startup pane that is not live, runs an agent, or holds more than a shell.

    `shell_only()` says whether the pane holds only a shell.
    """
    if not (pane in panes and pane not in agents and shell_only()):
        raise upgrade_held('Expected an unused startup pane')


def upgrade_reservation(binding, build, session, pane, current):
    """The next startup reservation and its file suffix: the first has none, later ones count up from 2."""
    reservation = dict(binding, build=build, session=session, pane=pane,
                       previous=current.digest if current else None)
    return (f'.{current.index + 1}' if current else ''), reservation
