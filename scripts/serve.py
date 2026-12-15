import argparse
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def occupied(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.settimeout(0.3)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def main():
    parser = argparse.ArgumentParser(description="Start the NovelOS desktop writing workstation.")
    parser.add_argument("--dev", action="store_true", help="Use the Next.js development server.")
    options = parser.parse_args()
    for port in (2527, 8787):
        if occupied(port):
            sys.exit(f"Port {port} is occupied. Stop the existing NovelOS service first.")
    if not options.dev and not (ROOT / ".next" / "BUILD_ID").exists():
        sys.exit("Run npm run build first, or start with --dev.")
    environment = dict(os.environ)
    environment.setdefault("WATCHPACK_POLLING", "true")
    backend_command = [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8787"]
    if options.dev:
        backend_command.extend(["--reload", "--reload-dir", str(ROOT / "backend")])
    commands = [
        backend_command,
        ["npm.cmd" if os.name == "nt" else "npm", "run", "dev" if options.dev else "start"],
    ]
    processes = []
    try:
        for command in commands:
            processes.append(subprocess.Popen(command, cwd=ROOT, env=environment))
        print("\nNovelOS → http://127.0.0.1:2527\nPress Ctrl+C to stop.\n", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    main()
