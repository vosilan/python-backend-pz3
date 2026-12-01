"""Общая временная база для интеграционных проверок."""

import pytest

import db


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
