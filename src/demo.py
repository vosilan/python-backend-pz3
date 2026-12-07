"""Два примера сжатия через HTTP API. Сервер запускается отдельно."""

import lzma
from pathlib import Path
import subprocess

from client import PREFIX, ApiClient

URL = "http://127.0.0.1:5019"
INPUTS = ("examples/text.txt", "examples/profiles.json")


def show_result(api, profile, source):
    """Показать статусы SSE и сверить распакованные данные."""
    data = Path(source).read_bytes()
    task = api.core_api_v2_save_instruction(data.decode("utf-8"), profile)
    key = task["key"]
    stage = task["stage"]
    print(f"\n{source}: Instruction {key}, POST -> {stage}", flush=True)
    subprocess.run(
        ["curl", "-fsSN", "--connect-timeout", "10",
         "-H", "Accept: text/event-stream",
         f"{URL}{PREFIX}/events/instruction?key={key}"],
        check=True,
    )
    reply, = api.core_api_v2_fetch_reply(key)
    output = Path(reply["response"])
    packed = output.read_bytes()
    assert lzma.decompress(packed) == data
    print(f"{output}: {len(data)} -> {len(packed)} байт")
    print("Распакованные байты совпадают с исходными")


def main():
    """Создать профиль и проверить два входных файла."""
    api = ApiClient(URL)
    profile = api.core_api_v2_save_profile("local", "demo.py")
    for source in INPUTS:
        show_result(api, profile["key"], source)


if __name__ == "__main__":
    main()
