"""Проверки очереди, утилиты XZ и журнала."""

import logging
import lzma
from pathlib import Path

import pytest

from app import app
import db
import worker


@pytest.fixture
def queue(tmp_path, monkeypatch):
    """Создать отдельную БД и каталог для артефактов теста."""
    monkeypatch.chdir(tmp_path)
    bind = db.session_factory.kw.get('bind')
    db.connect('sqlite:///test.sqlite')
    try:
        yield db.create_profile('linux', 'pytest')['key']
    finally:
        db.session_factory.configure(bind=bind)


def test_save_only_queues_work(queue):
    response = app.test_client().post(
        '/core/api/v2/save/instruction',
        data=f'<instruction><parameter>abc</parameter>'
             f'<profile>{queue}</profile></instruction>',
        headers={'Accept': 'text/xml', 'Content-Type': 'text/xml'},
    )
    assert b'<stage>waiting</stage>' in response.data
    assert db.find_replies(1, {}) == []
    assert not Path('results').exists()


def test_worker_completes_and_resumes(queue, caplog):
    first = db.create_instruction('привет', queue, db.WAITING)
    second = db.create_instruction('{"message": "XZ"}', queue, db.EXECUTING)
    with caplog.at_level(logging.INFO):
        worker.step(0)
        worker.step(0)
    for task in (first, second):
        key = task['key']
        assert db.get_instruction(key)['stage'] == db.COMPLETED
        reply, = db.find_replies(key, {})
        result = lzma.decompress(Path(reply['response']).read_bytes())
        assert result == task['parameter'].encode('utf-8')
        assert reply['failure'] == ''
    assert 'Instruction 1: executing' in caplog.text
    assert 'Instruction 2: completed' in caplog.text
    assert len(db.select_recent_replies()) == 2


def test_worker_saves_failure(queue):
    Path('results').touch()
    task = db.create_instruction('abc', queue, db.WAITING)
    worker.step(0)
    assert db.get_instruction(task['key'])['stage'] == db.ERROR
    reply, = db.find_replies(task['key'], {})
    assert reply['stage'] == db.ERROR
    assert 'FileExistsError' in reply['failure']


def test_worker_waits_if_queue_is_empty(queue, monkeypatch):
    waits = []
    monkeypatch.setattr(worker.time, 'sleep', waits.append)
    worker.step(3)
    assert waits == [3]
