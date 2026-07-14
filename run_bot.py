"""Dev-раннер: перезапускает main.py при изменении файлов проекта."""
import asyncio
import subprocess
import sys

from watchfiles import awatch


async def run_bot() -> None:
    process: subprocess.Popen | None = None
    try:
        while True:
            if process:
                process.terminate()
                await asyncio.get_event_loop().run_in_executor(None, process.wait)

            process = subprocess.Popen([sys.executable, "main.py"])
            async for _ in awatch(".", ignore_permission_denied=True):
                print("Изменения обнаружены, перезапуск...")
                break
    finally:
        if process:
            process.terminate()
            await asyncio.get_event_loop().run_in_executor(None, process.wait)


if __name__ == "__main__":
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        pass
