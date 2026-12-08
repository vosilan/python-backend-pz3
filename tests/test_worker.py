"""Проверки очереди, утилиты XZ и журнала."""

import io
import logging
import lzma
import sys
from pathlib import Path

import pytest

from app import app
import db
import worker
import xmlio
from client import ApiClient
from xzpack import main


def test_save_only_queues_work(queue):
    response = app.test_client().post(
        '/core/api/v2/save/instruction',
        data=f'<instruction><parameter>abc</parameter>'
             f'<profile>{queue}</profile></instruction>',
        headers={'Accept': 'text/xml', 'Content-Type': 'text/xml'},
    )
    assert b'<stage>waiting</stage>' in response.data
    instruction = xmlio.load(response.data)
    assert db.find_replies(instruction['key'], {}) == []
    assert not Path('results').exists()


def test_worker_completes_and_resumes(queue, caplog):
    first = db.create_instruction('привет', queue, db.WAITING)
    second = db.create_instruction('{"message": "XZ"}', queue, db.EXECUTING)
    with caplog.at_level(logging.INFO):
        worker.step(0)
        worker.step(0)
    tasks = (first, second)
    for task in tasks:
        key = task['key']
        assert db.get_instruction(key)['stage'] == db.COMPLETED
        reply, = db.find_replies(key, {})
        result = lzma.decompress(Path(reply['response']).read_bytes())
        assert result == task['parameter'].encode('utf-8')
        assert reply['failure'] == ''
    assert 'Instruction 1: executing' in caplog.text
    assert 'Instruction 2: completed' in caplog.text
    assert len(db.select_recent_replies()) == len(tasks)


def test_worker_saves_failure(queue):
    Path('results').touch()
    task = db.create_instruction('abc', queue, db.WAITING)
    worker.step(0)
    assert db.get_instruction(task['key'])['stage'] == db.ERROR
    reply, = db.find_replies(task['key'], {})
    assert reply['stage'] == db.ERROR
    assert 'FileExistsError' in reply['failure']


def test_worker_waits_if_queue_is_empty(queue, monkeypatch):
    interval = 3
    waits = []
    monkeypatch.setattr(worker.time, 'sleep', waits.append)
    worker.step(interval)
    assert waits == [interval]


def test_worker_handles_missing_executable(queue, monkeypatch):
    monkeypatch.setattr(worker.sys, 'executable', '/missing/python')
    task = db.create_instruction('abc', queue, db.WAITING)
    worker.step(0)
    reply, = db.find_replies(task['key'], {})
    assert reply['stage'] == db.ERROR
    assert '/missing/python' in reply['failure']


def test_worker_run_opens_own_connection_and_journal(queue, monkeypatch):
    monkeypatch.setattr(worker.db, 'DATABASE', 'sqlite:///test.sqlite')
    poll_interval = 2
    visited = []

    def stop_after_step(interval):
        visited.append(interval)
        raise StopIteration

    monkeypatch.setattr(worker, 'step', stop_after_step)
    with pytest.raises(StopIteration):
        worker.run(poll_interval)
    assert visited == [poll_interval]


def test_xzpack_cli(tmp_path, monkeypatch, capsys):
    data = b'XZ ' * 25
    output = tmp_path / 'results' / 'text.xz'
    stdin = io.TextIOWrapper(io.BytesIO(data))
    monkeypatch.setattr(sys, 'stdin', stdin)
    monkeypatch.setattr(sys, 'argv', ['xzpack.py', str(output)])
    main()
    assert lzma.decompress(output.read_bytes()) == data
    assert capsys.readouterr().out.split() == [
        str(len(data)), str(output.stat().st_size),
    ]


def test_reply_endpoint_returns_saved_reply(queue, monkeypatch):
    task = db.create_instruction('abc', queue, db.WAITING)
    db.finish_instruction(task['key'], db.COMPLETED, 'result.xz', '')
    reply, = db.find_replies(task['key'], {})
    api = ApiClient('http://localhost')

    def request(method, path, body, headers=None):
        response = app.test_client().open(
            path, method=method, data=body,
            headers=headers or {'Accept': 'text/xml'},
        )
        return response.status_code, response.data

    monkeypatch.setattr(api, 'send', request)
    assert api.core_api_v2_inspect_reply(reply['key']) == reply
