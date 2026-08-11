import importlib
import sys
import threading


def load_main():
    if not sys.stdout.isatty():
        return importlib.import_module("agent_console.main").main

    command = sys.argv[1] if len(sys.argv) > 1 else "command"
    message = f"Starting {command}"
    stopped = threading.Event()
    frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def animate() -> None:
        index = 1
        while not stopped.wait(0.1):
            print(
                f"\r{frames[index % len(frames)]} {message}",
                end="",
                flush=True,
            )
            index += 1

    print(f"\r{frames[0]} {message}", end="", flush=True)
    worker = threading.Thread(target=animate, daemon=True)
    worker.start()
    try:
        main = importlib.import_module("agent_console.main").main
    except BaseException:
        stopped.set()
        worker.join()
        print(f"\r✗ {message}\033[K", flush=True)
        raise
    stopped.set()
    worker.join()
    print("\r\033[K", end="", flush=True)
    return main


if __name__ == "__main__":
    raise SystemExit(load_main()())
