# HTTP API для асинхронного сжатия файлов по алгоритму LZMA2 (XZ)

Практическое задание №3, вариант 19. Тема курсовой работы №5.

## Общее описание

Продолжение [ПЗ2](https://github.com/vosilan/python-backend-pz2). Сервер
на Flask принимает задачи сжатия и сохраняет их в SQLite через
SQLAlchemy. Фоновый процесс запускает `xzpack.py`, а клиент следит за
статусом через Server-Sent Events (SSE).

1. `POST /core/api/v2/save/instruction` создаёт задачу со статусом `waiting`.
   Фоновый процесс сжимает данные и записывает результат.
2. Клиент `submit_and_wait` создаёт задачу, ждёт конечного статуса по SSE
   и возвращает запись `Reply`.
3. Интеграционные тесты проверяют HTTP API, сжатие и ожидание по SSE.
   Команда `make test` выводит отчёт о покрытии по ветвям.

Структура репозитория:

```text
src/app.py                  HTTP API и поток SSE
src/db.py                   операции с SQLite
src/worker.py               фоновый процесс
src/xzpack.py               сжатие stdin в XZ
src/xmlio.py                запись и чтение XML
src/client.py               клиент HTTP API
src/demo.py                 два примера сжатия через API
tests/                      модельные и интеграционные тесты
examples/                   входные файлы
```

## Функции и настройки

### Утилита (`src/xzpack.py`)

```sh
.venv/bin/python src/xzpack.py results/text.xz < examples/text.txt
```

Утилита читает данные из стандартного ввода, пишет файл `.xz` и печатает
два числа в байтах: размер исходных данных и размер результата.

### HTTP API (`src/app.py`)

| № | Метод | Маршрут | Параметры запроса |
|---|-------|---------|-------------------|
| 1.1 | POST | `/core/api/v2/save/profile` | XML: `platform`, `user_agent` |
| 1.2 | POST | `/core/api/v2/fetch/profile` | поля профиля в XML |
| 1.3 | GET | `/core/api/v2/inspect/profile` | `?key=N` |
| 2.1 | POST | `/core/api/v2/save/instruction` | XML: `parameter`, `profile` |
| 2.2 | POST | `/core/api/v2/fetch/instruction/:profile` | ключ профиля в пути, поля в XML |
| 2.3 | GET | `/core/api/v2/inspect/instruction` | `?key=N` |
| 3.1 | POST | `/core/api/v2/fetch/reply/:instruction` | ключ задачи в пути, поля в XML |
| 3.2 | GET | `/core/api/v2/inspect/reply` | `?key=N` |
| 4.1 | POST | `/core/api/v2/fetch/report` | пустое тело |
| 5.1 | GET | `/core/api/v2/events/instruction` | `?key=N`, `Accept: text/event-stream` |

`save` возвращает созданную запись. В запросе можно передать `timestamp`,
по умолчанию берётся время сервера. `fetch` ищет совпадения по значениям
полей, `inspect` читает запись по ключу. Отчёт возвращает `parameter` и
`cache_hit` для записей `Reply` за последние восемь минут.

У XML-маршрутов заголовок `Accept: text/xml`, у POST ещё
`Content-Type: text/xml`. При неверном `Content-Type` сервер возвращает
`415`, при неверном `Accept` возвращает `406`. Ошибка обработки приходит
с кодом `200` и телом `<error><message>…</message></error>`.

В потоке SSE первым приходит текущий статус. Дальше сервер отправляет
изменения, которые успел прочитать из базы. После `completed` или `error`
соединение закрывается.

### Слой данных (`src/db.py`)

| Таблица | Поля |
|---------|------|
| `Profile` | `key`, `timestamp`, `platform`, `user_agent` |
| `Instruction` | `key`, `timestamp`, `parameter`, `profile`, `stage` |
| `Reply` | `key`, `timestamp`, `response`, `stage`, `failure`, `instruction`, `cache_hit` |

| Функция | Назначение |
|---------|------------|
| `connect(url)` | открыть SQLite и создать таблицы |
| `create_profile`, `create_instruction` | сохранить запись |
| `get_profile`, `get_instruction`, `get_reply` | получить запись по ключу |
| `find_profiles`, `find_instructions`, `find_replies` | найти записи по заданным полям |
| `take_instruction` | выбрать первую незавершённую задачу и выставить `executing` |
| `finish_instruction` | сохранить `Reply` и конечный статус одной транзакцией |
| `select_recent_replies` | сформировать отчёт за восемь минут |
| `reset` | очистить таблицы для тестов |

Модуль `src/xmlio.py` переводит записи между XML и словарями. Для одной
записи используются `dump` и `load`, для списков `dump_list` и `load_list`.

### Фоновый процесс (`src/worker.py`)

`run(N)` запускает цикл. `step(N)` берёт первую задачу в состоянии
`waiting` или `executing`. Задачи в `executing` подбираются повторно
после перезапуска. При пустой очереди процесс ждёт `N` секунд.

`compress(instruction)` передаёт `parameter` в стандартный ввод `xzpack.py`
в UTF-8. При успехе путь к файлу записывается в `Reply.response`. При сбое
сообщение сохраняется в `Reply.failure`. Поле `cache_hit` равно нулю.

Сервер слушает `127.0.0.1:5019`. Файлы `data.sqlite`, `journal.log` и
каталог `results/` создаются в каталоге запуска. Интервал задаётся как
`make server N=1` или аргументом `--interval`, по умолчанию одна секунда.

### Клиент (`src/client.py`)

`ApiClient(url)` хранит адрес сервера. Методы `core_api_v2_*` повторяют
маршруты XML API. Например, `core_api_v2_fetch_reply(key)` возвращает
список результатов задачи. `send` возвращает код и тело ответа.

`await api.submit_and_wait(parameter, profile)` возвращает одну запись
`Reply`. При сбое утилиты у записи будет статус `error` и заполнится
`failure`. Если поток закрылся до конечного события или пришёл ответ
другого типа, клиент выбрасывает `ApiError`.

## Сборка и запуск

| Команда | Действие |
|---------|----------|
| `make install` | создать `.venv` и установить зависимости |
| `make examples` | проверить утилиту на пяти входах |
| `make server N=1` | запустить HTTP-сервер и фоновый процесс |
| `make demo` | передать два файла через API и проверить распаковку |
| `make demo-client` | отправить задачу через Python-клиент и получить путь к архиву |
| `make test-base` | вывести покрытие без тестов из `test_async_client.py` |
| `make test-client` | проверить асинхронный клиент |
| `make test` | запустить тесты и вывести покрытие по ветвям |
| `make lint` | проверить стиль Python через `flake8` |

Для `make demo`, `make test` и `make test-client` нужен `curl`.

## Примеры использования

В одном терминале запусти сервер:

```sh
make install
make server N=1
```

В другом терминале запусти `make demo`. Он читает статусы по SSE и
проверяет, что после распаковки получились исходные байты.

| Вход | До сжатия, байт | После сжатия, байт |
|------|---------------|-------------------|
| `examples/text.txt` | 617 | 408 |
| `examples/profiles.json` | 5878 | 468 |

Асинхронный вызов из Python. Запусти `PYTHONPATH=src .venv/bin/python`
при работающем сервере.

```python
import asyncio

from client import ApiClient

api = ApiClient("http://127.0.0.1:5019")
profile = api.core_api_v2_save_profile("local", "example")
reply = asyncio.run(api.submit_and_wait("Привет, XZ!", profile["key"]))
print(reply["stage"], reply["response"])
```

`make test` проверяет XML API на модели Hypothesis, а SSE-клиент
через локальный HTTP-сервер. Последний прогон дал 21 успешный тест и
покрытие 34 из 34 ветвей в семи модулях приложения.
