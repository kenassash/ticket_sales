#!/usr/bin/env python3
"""
Единый раннер: запускает web и бота; корректно завершает оба по Ctrl+C (Windows-friendly)
"""

import os
import signal
import subprocess
import sys
import time
from typing import Optional


def start_process(args: list[str], env: Optional[dict[str, str]] = None) -> subprocess.Popen:
    creationflags = 0
    if os.name == "nt":
        # Create a new process group on Windows so we can terminate the whole tree
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    return subprocess.Popen(
        args,
        env=env,
        stdout=None,
        stderr=None,
        stdin=None,
        creationflags=creationflags,
    )


def terminate_process(proc: subprocess.Popen, name: str) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            # Send CTRL_BREAK_EVENT to the process group; fallback to terminate
            try:
                proc.send_signal(signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
            except Exception:
                proc.terminate()
        else:
            proc.terminate()
    except Exception:
        pass


def kill_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.kill()
    except Exception:
        pass


def main() -> int:
    print("🚀 Запуск магазина: web + bot")

    # Ensure uvicorn doesn't spawn a reloader child when supervised
    env_web = os.environ.copy()
    env_web["UVICORN_RELOAD"] = "0"

    web_cmd = [sys.executable, "web_app.py"]
    bot_cmd = [sys.executable, "start_bot.py"]

    web_proc = start_process(web_cmd, env=env_web)
    print(f"🌐 Web запущен (pid={web_proc.pid})")

    # Give web a head start
    time.sleep(1.5)

    bot_proc = start_process(bot_cmd)
    print(f"🤖 Бот запущен (pid={bot_proc.pid})")

    try:
        # Monitor both; exit if любой упал или Ctrl+C
        while True:
            web_ret = web_proc.poll()
            bot_ret = bot_proc.poll()
            if web_ret is not None or bot_ret is not None:
                break
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n🛑 Получен Ctrl+C. Останавливаю службы...")
    finally:
        # Graceful stop
        terminate_process(bot_proc, "bot")
        terminate_process(web_proc, "web")

        # Wait a bit
        deadline = time.time() + 6
        while time.time() < deadline:
            if (bot_proc.poll() is not None) and (web_proc.poll() is not None):
                break
            time.sleep(0.2)

        # Force kill if still alive
        if bot_proc.poll() is None:
            kill_process(bot_proc)
        if web_proc.poll() is None:
            kill_process(web_proc)

        print("✅ Обе службы остановлены")

    # Propagate non-zero if any failed unexpectedly
    web_code = web_proc.returncode or 0
    bot_code = bot_proc.returncode or 0
    return 0 if web_code == 0 and bot_code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())