"""Проверки метода submit_and_wait по живому HTTP."""

import asyncio
import lzma
import time
from pathlib import Path
from threading import Thread

import pytest
from werkzeug.serving import make_server

import app as web
from app import app
from client import ApiClient, ApiError
import db
import demo
import worker

TIMEOUT = 5
EVENT_PATH = '/core/api/v2/events/instruction'


@pytest.fixture
def live_api(queue):
    """Запустить локальный сервер, вернуть клиент и ключ профиля."""
    requests = []

    def record_request(environ, start_response):
        requests.append((environ['PATH_INFO'], environ.get('HTTP_ACCEPT')))
        return app(environ, start_response)

    server = make_server('127.0.0.1', 0, record_request, threaded=True)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        client = ApiClient(f'http://127.0.0.1:{server.server_port}')
        yield client, queue, requests
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def take_waiting_task(profile, failure):
    """Выполнить задачу после того, как клиент поставит её в очередь."""
    interval = 0.02
    expires = time.monotonic() + TIMEOUT
    while time.monotonic() < expires:
        if db.find_instructions(profile, {'stage': db.WAITING}):
            if failure:
                Path('results').touch()
            worker.step(interval)
            return
        time.sleep(interval)


async def finish_task(client, profile, text, failure):
    """Ограничить время проверки и параллельно обработать очередь."""
    method = getattr(client, 'submit_and_wait', None)
    if method is None:
        pytest.fail('Добавь ApiClient.submit_and_wait(parameter, profile)')
    thread = Thread(target=take_waiting_task, args=(profile, failure),
                    daemon=True)
    thread.start()
    try:
        return await asyncio.wait_for(method(text, profile), timeout=TIMEOUT)
    finally:
        await asyncio.to_thread(thread.join)


@pytest.mark.parametrize('text', ['Привет, XZ!', '{"format": "xz"}'])
def test_submit_and_wait_round_trip(live_api, text):
    client, profile, requests = live_api
    reply = asyncio.run(finish_task(client, profile, text, False))
    assert (EVENT_PATH, 'text/event-stream') in requests
    assert reply['stage'] == db.COMPLETED
    result = Path(reply['response']).read_bytes()
    assert lzma.decompress(result) == text.encode('utf-8')
    assert client.core_api_v2_inspect_reply(reply['key']) == reply


def test_submit_and_wait_returns_failure(live_api):
    client, profile, requests = live_api
    reply = asyncio.run(finish_task(client, profile, 'abc', True))
    assert (EVENT_PATH, 'text/event-stream') in requests
    assert reply['stage'] == db.ERROR
    assert reply['response'] == ''
    assert 'FileExistsError' in reply['failure']


def test_submit_and_wait_rejects_early_eof(live_api, monkeypatch):
    client, profile, _ = live_api
    monkeypatch.setattr(
        web, 'watch_instruction', lambda key: iter(('data: waiting\n\n',)),
    )
    with pytest.raises(ApiError, match='закрыт до завершения'):
        asyncio.run(client.submit_and_wait('abc', profile))


def test_submit_and_wait_requires_event_stream(live_api, monkeypatch):
    client, profile, _ = live_api
    monkeypatch.setitem(app.view_functions, 'events', lambda: 'plain')
    with pytest.raises(ApiError, match='не открыл поток'):
        asyncio.run(client.submit_and_wait('abc', profile))


def test_demo_round_trip(live_api, monkeypatch, capsys):
    """Проверить оба входа команды make demo через HTTP и curl."""
    client, _, requests = live_api
    examples = Path(__file__).resolve().parents[1] / 'examples'
    Path('examples').symlink_to(examples, target_is_directory=True)
    monkeypatch.setattr(demo, 'URL', client.url)
    watch = web.watch_instruction

    def execute_on_subscription(key):
        worker.step(web.EVENT_INTERVAL)
        return watch(key)

    monkeypatch.setattr(web, 'watch_instruction', execute_on_subscription)
    demo.main()

    output = capsys.readouterr().out
    for source in demo.INPUTS:
        assert source in output
    assert output.count('Распакованные байты совпадают') == len(demo.INPUTS)
    sse_requests = requests.count((EVENT_PATH, 'text/event-stream'))
    assert sse_requests == len(demo.INPUTS)
