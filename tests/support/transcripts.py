"""Small synthetic native session transcripts, in the shapes OMP and Claude Code write (ADR-027).

Claude Code entries follow real transcripts of Claude Code 2.1: bookkeeping lines first (some without a
sessionId), then conversational entries with `cwd`, `uuid`, `timestamp` and `message: {role, content}`.
"""
import json

KEEP = 'Keep blocked'


def write(path, entries, mode='a'):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode) as stream:
        for entry in entries:
            print(json.dumps(entry), file=stream)


# OMP

def omp_header(session, cwd):
    return [dict(type='title', title='Owner'), dict(type='session', id=session, cwd=str(cwd))]


def omp_ask(form, call='call-1'):
    part = dict(type='toolCall', name='ask', id=call, arguments=dict(html=form))
    return dict(type='message', message=dict(role='assistant', content=[part]))


def omp_answer(field, label, *, approved=True, call='call-1', value='approve'):
    text = 'User answers:\n' + json.dumps({field: value if approved else 'deny'})
    return dict(type='message', message=dict(
        role='toolResult', toolName='ask', toolCallId=call, isError=False,
        details=dict(answers=[dict(name=field, answer=label if approved else KEEP)]),
        content=[dict(type='text', text=text)]))


def omp_chat(text):
    return dict(type='message', message=dict(role='user', content=[dict(type='text', text=text)]))


# Claude Code

def _entry(kind, session, cwd, message, number, **extra):
    return {**dict(parentUuid=None, isSidechain=False, type=kind, message=message,
                   uuid=f'00000000-0000-4000-8000-{number:012d}', timestamp='2026-12-17T16:18:48.348Z',
                   userType='external', entrypoint='cli', cwd=str(cwd), sessionId=session, version='2.1.352',
                   gitBranch='main'), **extra}


def claude_header(session, cwd):
    """The bookkeeping lines and first prompt a Claude Code session starts with."""
    return [
        dict(type='session-owner', accountUuid='a', organizationUuid='o', via='login', sessionId=session),
        dict(type='file-history-snapshot', messageId='m', snapshot={}, isSnapshotUpdate=False),
        dict(type='mode', mode='default', sessionId=session),
        _entry('user', session, cwd, dict(role='user', content='Start the factory'), 1),
    ]


def claude_ask(session, cwd, form, label, *, call='toolu_01', **extra):
    question = dict(question=form, header='Decision', multiSelect=False,
                    options=[dict(label=KEEP, description='No change'), dict(label=label, description='Approve')])
    part = dict(type='tool_use', id=call, name='AskUserQuestion', input=dict(questions=[question]))
    return _entry('assistant', session, cwd, dict(role='assistant', content=[part]), 2, **extra)


def claude_asked(session, cwd, ask, call):
    """A native ask with exactly the given input."""
    part = dict(type='tool_use', id=call, name='AskUserQuestion', input=ask)
    return _entry('assistant', session, cwd, dict(role='assistant', content=[part]), 2)


def claude_answer(session, cwd, form, label, *, call='toolu_01', error=False, **extra):
    text = f'Your questions have been answered: "{form}"="{label}". You can now continue with these answers in mind.'
    part = dict(type='tool_result', content=text, tool_use_id=call, **({'is_error': True} if error else {}))
    result = dict(questions=[dict(question=form)], answers={form: label})
    return _entry('user', session, cwd, dict(role='user', content=[part]), 3, toolUseResult=result, **extra)


def claude_typed(session, cwd, text, **extra):
    return _entry('user', session, cwd, dict(role='user', content=text), 4, **extra)
