# HTTP API для сжатия файлов по алгоритму LZMA2 (XZ)

Практическое задание №3, вариант 19. Тема курсовой №5 «Веб-приложение
с HTTP API для асинхронного сжатия файлов по алгоритму LZMA2 (XZ)».

HTTP API на Flask принимает XML-запросы и хранит задания в SQLite через
SQLAlchemy. При создании задания сервер возвращает запись Instruction
со статусом waiting. Отдельный процесс берёт незавершённые задания по ключу
и запускает утилиту xzpack.py. Утилита пишет файл .xz, а процесс сохраняет
Reply и конечный статус. Изменения статуса можно читать через SSE.

| Таблица | Поля |
|---------|------|
| Profile | key, timestamp, platform, user_agent |
| Instruction | key, timestamp, parameter, profile, stage |
| Reply | key, timestamp, response, stage, failure, instruction, cache_hit |

В поле parameter передаётся текст, который утилита получает в stdin
в кодировке UTF-8. В response хранится путь к файлу .xz на сервере,
в failure сообщение об ошибке. Поле cache_hit равно нулю.

## Функции и настройки

Утилита xzpack.py читает stdin, принимает путь к выходному файлу
и печатает размеры до и после сжатия:

    python src/xzpack.py results/text.xz < examples/text.txt

Маршруты HTTP API:

| № | Метод | Маршрут | Параметры запроса |
|---|-------|---------|-------------------|
| 1.1 | POST | /core/api/v2/save/profile | XML: platform, user_agent |
| 1.2 | POST | /core/api/v2/fetch/profile | XML: поля профиля |
| 1.3 | GET | /core/api/v2/inspect/profile | ?key=N |
| 2.1 | POST | /core/api/v2/save/instruction | XML: parameter, profile |
| 2.2 | POST | /core/api/v2/fetch/instruction/:profile | profile в пути, поля в XML |
| 2.3 | GET | /core/api/v2/inspect/instruction | ?key=N |
| 3.1 | POST | /core/api/v2/fetch/reply/:instruction | instruction в пути, поля в XML |
| 3.2 | GET | /core/api/v2/inspect/reply | ?key=N |
| 4.1 | POST | /core/api/v2/fetch/report | нет |
| 5.1 | GET | /core/api/v2/events/instruction | ?key=N, заголовок Accept: text/event-stream |

save возвращает созданную запись. В запросе можно передать timestamp,
иначе сервер подставит текущее время. fetch ищет совпадения по значениям
полей, inspect читает одну запись по ключу. Отчёт возвращает parameter
и cache_hit для Reply, записанных за последние восемь минут.

Для XML-запросов нужен Accept: text/xml, для POST ещё Content-Type:
text/xml. При отсутствии Content-Type сервер возвращает 415. Если
не совпал Accept, возвращается 406. Ошибки обработки идут с кодом 200
и телом <error><message>…</message></error>.

Для SSE первым приходит текущий статус. Дальше сервер отправляет
изменения. После статуса completed или error поток закрывается.

| Модуль | Функции |
|--------|---------|
| db.py | connect открывает SQLite. create_profile и create_instruction создают записи. get_* читают по ключу. find_* ищут по полям. select_recent_replies строит отчёт. take_instruction берёт первую задачу. finish_instruction сохраняет Reply и статус одной транзакцией. reset очищает БД для тестов. |
| worker.py | run запускает цикл обработки. step обрабатывает одну задачу или ждёт при пустой очереди. compress передаёт параметр утилите через stdin. |
| client.py | ApiClient(url) хранит адрес сервера. Методы core_api_v2_* соответствуют XML-маршрутам из таблицы. send возвращает код и тело ответа. |
| xmlio.py | dump и load переводят запись между словарём и XML, dump_list и load_list работают со списками записей. |

Сервер слушает 127.0.0.1:5019. База data.sqlite, файлы results/<key>.xz
и журнал journal.log находятся в каталоге запуска. Аргумент --interval N
задаёт интервал при пустой очереди, по умолчанию одна секунда.

## Сборка и запуск

    make install       # виртуальное окружение и зависимости
    make examples      # утилита на пяти примерах
    make server N=1    # сервер и фоновый процесс
    make demo          # два входных файла по HTTP и SSE, нужен curl
    make lint          # проверка flake8
    make test-base     # текущие проверки сервера и отчёт по ветвям
    make test-client   # проверка submit_and_wait по HTTP и SSE
    make test          # полный прогон и отчёт по ветвям

Запускать make demo в другом терминале после make server.

## Примеры использования

На чистой базе make demo показывает статус сразу после POST, события
SSE, путь файла и число байтов. В конце каждого примера демо распаковывает
.xz и сравнивает его содержимое с исходным файлом.

    curl -N -H 'Accept: text/event-stream' \
        'http://127.0.0.1:5019/core/api/v2/events/instruction?key=1'

Корутина ApiClient.submit_and_wait(parameter, profile) создаёт задачу,
ждёт конечного статуса по SSE и возвращает запись Reply. При ошибке
утилиты в failure будет сообщение, а response останется пустым.

    PYTHONPATH=src .venv/bin/python - <<'PYCODE'
    import asyncio
    from client import ApiClient

    api = ApiClient("http://127.0.0.1:5019")
    profile = api.core_api_v2_save_profile("local", "example")
    reply = asyncio.run(api.submit_and_wait("Привет, XZ!", profile["key"]))
    print(reply)
    PYCODE

Команда make test проверяет API, фоновый процесс и SSE-клиент. В отчёт
coverage входят шесть модулей приложения. Сценарий demo.py запускается
отдельно через make demo.
