"""Проверки формата потока статусов и переходов фоновой задачи."""

import app as web
from app import app
import db


def test_events_for_finished_task(queue):
    task = db.create_instruction('abc', queue, db.WAITING)
    db.finish_instruction(task['key'], db.COMPLETED, 'results/1.xz', '')
    response = app.test_client().get(
        '/core/api/v2/events/instruction?key=1',
        headers={'Accept': 'text/event-stream'},
    )
    assert response.mimetype == 'text/event-stream'
    assert response.data == b'data: completed\n\n'


def test_events_emit_changes_once(queue, monkeypatch):
    task = db.create_instruction('abc', queue, db.WAITING)
    key = task['key']
    ticks = iter([
        lambda: None,
        db.take_instruction,
        lambda: db.finish_instruction(key, db.ERROR, '', 'test error'),
    ])
    monkeypatch.setattr(web.time, 'sleep', lambda delay: next(ticks)())
    response = app.test_client().get(
        f'/core/api/v2/events/instruction?key={key}',
        headers={'Accept': 'text/event-stream'},
    )
    assert response.data.split(b'\n\n') == [
        b'data: waiting', b'data: executing', b'data: error', b'',
    ]


def test_events_with_unknown_key(queue):
    response = app.test_client().get(
        '/core/api/v2/events/instruction?key=1000',
        headers={'Accept': 'text/event-stream'},
    )
    assert response.mimetype == 'text/xml'
    assert response.data.startswith(b'<error>')


def test_events_require_sse_accept(queue):
    response = app.test_client().get(
        '/core/api/v2/events/instruction?key=1',
        headers={'Accept': 'text/xml'},
    )
    assert response.status_code == 406
