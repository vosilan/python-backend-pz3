"""HTTP API на Flask: обработчики из табл. 19 варианта

Тело запросов и ответов в XML. Данные хранятся в SQLite (db.py).
Отдельный процесс забирает задачи сжатия из SQLite.
"""

import argparse
import logging
import time
from multiprocessing import Process
from xml.etree.ElementTree import ParseError

from flask import Flask, Response, request

import db as store
import worker
import xmlio

PREFIX = "/core/api/v2"
XML = "text/xml"
EVENT_STREAM = "text/event-stream"
EVENT_INTERVAL = 0.1
TERMINAL_STAGES = (store.COMPLETED, store.ERROR)
LEGACY_STAGES = {"done": store.COMPLETED, "failed": store.ERROR}
BODY_METHODS = ("POST", "PUT", "PATCH")
PORT = 5019
MIN_INTERVAL = 0
DEFAULT_INTERVAL = 1
JOURNAL = logging.getLogger(__name__)

app = Flask(__name__)


def xml_response(body, status=200):
    """Ответ с телом XML"""
    return Response(body, status=status, mimetype=XML)


def xml_error(status, message):
    """Ответ с ошибкой: <error>текст</error>"""
    return xml_response(xmlio.dump("error", {"message": message}), status)


@app.before_request
def check_headers():
    """Проверить обязательные заголовки до вызова обработчика.

    Если заголовка нет, вернуть код, указанный напротив первого
    отсутствующего: сначала Content-Type (415), потом Accept (406).
    None значит, что всё в порядке и запрос идёт дальше
    """
    if request.method in BODY_METHODS and request.mimetype != XML:
        return xml_error(415, "Не хватает Content-Type")
    accepted = EVENT_STREAM if request.endpoint == "events" else XML
    if accepted not in request.accept_mimetypes.values():
        return xml_error(406, "Не хватает Accept")
    return None


@app.errorhandler(store.ModelError)
@app.errorhandler(KeyError)
@app.errorhandler(ValueError)
@app.errorhandler(ParseError)
def request_error(error):
    """Нет записи, нет поля, не число или кривой XML.

    По заданию код всегда 200, ошибка передаётся в теле <error>
    """
    return xml_error(200, f"{type(error).__name__}: {error}")


def one(tag, record):
    """Ответ с одной записью"""
    return xml_response(xmlio.dump(tag, record))


def many(tag, records):
    """Ответ со списком записей"""
    return xml_response(xmlio.dump_list(tag, records, tag + "s"))


def key_from_query():
    """Ключ из строки запроса ?key=N"""
    return int(request.args["key"])


@app.post(PREFIX + "/save/profile")
def save_profile():
    """1.1 Создать Profile"""
    data = xmlio.load(request.get_data())
    return one("profile", store.create_profile(
        data["platform"], data["user_agent"], data.get("timestamp")
    ))


@app.post(PREFIX + "/fetch/profile")
def fetch_profile():
    """1.2 Поиск Profile по полям из тела"""
    filters = xmlio.load(request.get_data())
    return many("profile", store.find_profiles(filters))


@app.get(PREFIX + "/inspect/profile")
def inspect_profile():
    """1.3 Profile по ключу"""
    return one("profile", store.get_profile(key_from_query()))


@app.post(PREFIX + "/save/instruction")
def save_instruction():
    """2.1 Поставить Instruction в очередь."""
    data = xmlio.load(request.get_data())
    instruction = store.create_instruction(
        data["parameter"], data["profile"], store.WAITING,
        data.get("timestamp"),
    )
    JOURNAL.info("Instruction %s: %s", instruction["key"], store.WAITING)
    return one("instruction", instruction)


@app.post(PREFIX + "/fetch/instruction/<int:profile>")
def fetch_instruction(profile):
    """2.2 Поиск Instruction одного Profile"""
    filters = xmlio.load(request.get_data())
    return many("instruction", store.find_instructions(profile, filters))


@app.get(PREFIX + "/inspect/instruction")
def inspect_instruction():
    """2.3 Instruction по ключу"""
    return one("instruction", store.get_instruction(key_from_query()))


@app.post(PREFIX + "/fetch/reply/<int:instruction>")
def fetch_reply(instruction):
    """3.1 Поиск Reply одной Instruction"""
    filters = xmlio.load(request.get_data())
    return many("reply", store.find_replies(instruction, filters))


@app.get(PREFIX + "/inspect/reply")
def inspect_reply():
    """3.2 Reply по ключу"""
    return one("reply", store.get_reply(key_from_query()))


@app.post(PREFIX + "/fetch/report")
def fetch_report():
    """4.1 Отчёт по формуле (19)"""
    rows = store.select_recent_replies()
    return xml_response(xmlio.dump_list("row", rows, "report"))


def watch_instruction(key):
    """Отправлять текущий статус и его изменения до завершения задачи."""
    previous = None
    while True:
        stage = store.get_instruction(key)["stage"]
        stage = LEGACY_STAGES.get(stage, stage)
        if stage != previous:
            yield f"data: {stage}\n\n"
        if stage in TERMINAL_STAGES:
            return
        previous = stage
        time.sleep(EVENT_INTERVAL)


@app.get(PREFIX + "/events/instruction")
def events():
    """Открыть поток SSE для задачи с ключом из строки запроса."""
    key = key_from_query()
    store.get_instruction(key)
    return Response(watch_instruction(key), mimetype=EVENT_STREAM,
                    headers={"Cache-Control": "no-cache"})


def positive_seconds(value):
    """Прочитать положительный интервал опроса."""
    seconds = float(value)
    if not MIN_INTERVAL < seconds < float("inf"):
        raise argparse.ArgumentTypeError("N должен быть больше нуля")
    return seconds


def main():
    """Открыть общую SQLite и запустить сервер с фоновым процессом."""
    parser = argparse.ArgumentParser(description="HTTP API для сжатия XZ")
    parser.add_argument("--interval", metavar="N", type=positive_seconds,
                        default=DEFAULT_INTERVAL, help="интервал в секундах")
    args = parser.parse_args()
    logging.basicConfig(filename="journal.log", level=logging.INFO,
                        format="%(asctime)s %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    store.connect(store.DATABASE)
    process = Process(target=worker.run, args=(args.interval,))
    process.start()
    try:
        app.run(port=PORT)
    finally:
        process.terminate()
        process.join()


if __name__ == "__main__":
    main()
