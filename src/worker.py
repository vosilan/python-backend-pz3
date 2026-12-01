"""Фоновый процесс последовательно выполняет задачи сжатия."""

import logging
import subprocess
import sys
import time
from pathlib import Path

import db

XZPACK = Path(__file__).with_name("xzpack.py")
JOURNAL = logging.getLogger(__name__)


def compress(instruction):
    """Передать параметр в stdin утилиты и вернуть поля результата."""
    filename = f'results/{instruction["key"]}.xz'
    try:
        result = subprocess.run(
            [sys.executable, XZPACK, filename],
            input=instruction["parameter"].encode("utf-8"),
            capture_output=True, check=True,
        )
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip()
        return db.ERROR, "", detail
    except OSError as error:
        return db.ERROR, "", str(error)
    return db.COMPLETED, filename, result.stdout.decode("utf-8").strip()


def step(interval):
    """Выполнить следующую задачу или подождать при пустой очереди."""
    instruction = db.take_instruction()
    if instruction is None:
        time.sleep(interval)
        return
    key = instruction["key"]
    JOURNAL.info("Instruction %s: %s", key, db.EXECUTING)
    stage, response, detail = compress(instruction)
    failure = detail if stage == db.ERROR else ""
    db.finish_instruction(key, stage, response, failure)
    JOURNAL.info("Instruction %s: %s %s", key, stage, detail)


def run(interval):
    """Подключить БД процесса и обрабатывать очередь."""
    logging.basicConfig(filename="journal.log", level=logging.INFO,
                        format="%(asctime)s %(message)s")
    db.connect(db.DATABASE)
    while True:
        step(interval)
