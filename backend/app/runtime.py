import asyncio
import sys


def database_loop():
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop()
    return asyncio.new_event_loop()


def uvicorn_loop(*, use_subprocess=False):
    return database_loop


def run_database(coroutine):
    with asyncio.Runner(loop_factory=database_loop) as runner:
        return runner.run(coroutine)
