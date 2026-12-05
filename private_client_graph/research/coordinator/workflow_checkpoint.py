"""Shared private checkpoint I/O and operator projection for Coordinator graphs."""

from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
import stat
from typing import TypeVar

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import CheckpointTuple
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command, Interrupt, StateSnapshot

from private_client_graph.research.benchmark_v5.storage import JournalIntegrityError


Input = TypeVar('Input', bound=Mapping[str, object])


def checkpoint_input(snapshot: StateSnapshot, initial: Input, *, resume: bool) -> Input | Command | None:
    if not snapshot.values:
        if resume:
            raise ValueError('This grant has no LangGraph checkpoint to resume')
        return initial
    if any(snapshot.values.get(key) != value for key, value in initial.items()):
        raise JournalIntegrityError('LangGraph checkpoint differs from the owner grant or runner binding')
    if not snapshot.next:
        raise JournalIntegrityError('LangGraph stopped without native study closure')
    return Command(resume=True) if snapshot.interrupts else None


def checkpoint_history(path: Path, config: RunnableConfig) -> list[CheckpointTuple]:
    if not path.exists() and not path.is_symlink():
        return []
    with private_checkpoint(path, create=False) as saver:
        # A status read may race table creation during the first invocation.
        schema = saver.conn.execute("SELECT name FROM sqlite_schema WHERE name IN ('checkpoints', 'writes')").fetchall()
        return list(saver.list(config)) if len(schema) == 2 else []


def checkpoint_status(retained: CheckpointTuple, active: CheckpointTuple,
                      history: list[CheckpointTuple]) -> dict:
    values = active.checkpoint['channel_values']
    next_nodes = pending_nodes(active)
    completed = [record.checkpoint['channel_values'].get('phase') for record in reversed(history)
                 if record.metadata.get('source') == 'loop'
                 and not record.checkpoint['channel_values'].get('recovery_phase')]
    pending = [event.value for _, channel, events in retained.pending_writes or ()
               if channel == '__interrupt__' for event in events if isinstance(event, Interrupt)]
    saved_phase = values.get('phase', 'initialization')
    return {'runner': 'langgraph', 'phase': next_nodes[0] if len(next_nodes) == 1 else saved_phase,
            'last_completed_phase': next((phase for phase in reversed(completed) if phase), None),
            'completed_nodes': list(dict.fromkeys(phase for phase in completed if phase)),
            'next_nodes': next_nodes, 'turn': values.get('turn'), 'mode': values.get('mode'),
            'checkpoint': {'id': active.checkpoint['id'], 'saved_at': active.checkpoint['ts'],
                           'state': 'paused' if pending else 'pending' if next_nodes else 'idle'},
            'operator_interrupts': pending}


def pending_nodes(record: CheckpointTuple) -> list[str]:
    # StateGraph 1.2 stores its committed triggers as branch channels. Pending writes
    # belong to tasks in this superstep and can precede promotion of the next checkpoint.
    return sorted(name.removeprefix('branch:to:') for name in record.checkpoint['channel_values']
                  if name.startswith('branch:to:'))


@contextmanager
def private_checkpoint(path: Path, *, create: bool) -> Iterator[SqliteSaver]:
    if create:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    for file in (path, path.with_name(f'{path.name}-wal'), path.with_name(f'{path.name}-shm')):
        try:
            metadata = file.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise JournalIntegrityError('LangGraph checkpoint requires private owner-controlled files')
    target = f"{path.as_uri()}?mode={'rw' if create else 'ro'}"
    with closing(sqlite3.connect(target, uri=True, check_same_thread=False)) as connection:
        yield SqliteSaver(connection, serde=JsonPlusSerializer(allowed_msgpack_modules=[]))
