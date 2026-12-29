import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
NPM = "npm.cmd" if os.name == "nt" else "npm"


def backend_python():
    interpreter = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(interpreter) if interpreter.is_file() else sys.executable


def current_build(version):
    try:
        build_id = (ROOT / ".next" / "BUILD_ID").read_text(encoding="utf-8").strip()
    except (FileNotFoundError, UnicodeError):
        return False
    prefix = version + "-"
    return build_id.startswith(prefix) and len(build_id) > len(prefix)


def ensure_build():
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    if current_build(version):
        return
    print(f"NovelOS {version}: missing or outdated frontend. Rebuilding…", flush=True)
    result = subprocess.run([NPM, "run", "build"], cwd=ROOT)
    if result.returncode or not current_build(version):
        sys.exit("Frontend build failed or version mismatch. Check npm run build before restarting.")


def occupied(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.settimeout(0.3)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def stop_processes(processes):
    for process in processes:
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGTERM)
            elif process.poll() is None:
                process.terminate()
        except ProcessLookupError:
            pass
    for process in processes:
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            process.wait()


def main():
    parser = argparse.ArgumentParser(description="Start the NovelOS desktop writing workstation.")
    parser.add_argument("--dev", action="store_true", help="Use the Next.js development server.")
    options = parser.parse_args()
    for port in (2527, 8787):
        if occupied(port):
            sys.exit(f"Port {port} is occupied. Stop the existing NovelOS service first.")
    if not options.dev:
        ensure_build()
    environment = dict(os.environ)
    environment.setdefault("WATCHPACK_POLLING", "true")
    backend_command = [backend_python(), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8787"]
    if options.dev:
        backend_command.extend(["--reload", "--reload-dir", str(ROOT / "backend")])
    commands = [
        backend_command,
        [NPM, "run", "dev" if options.dev else "start"],
    ]
    processes = []
    try:
        for command in commands:
            processes.append(subprocess.Popen(command, cwd=ROOT, env=environment, start_new_session=os.name == "posix"))
        print("\nStarting NovelOS → http://127.0.0.1:2527\nPress Ctrl+C to stop.\n", flush=True)
        while True:
            for service, process in zip(("FastAPI", "Next.js"), processes):
                code = process.poll()
                if code is not None:
                    sys.exit(f"{service} stopped unexpectedly (exit {code}). Shutting down NovelOS.")
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        stop_processes(processes)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    main()
