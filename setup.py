"""One-time setup: create a Python 3.12 venv and install dependencies.

JARVIS must run on Python 3.12: pyaudio has no wheels for 3.13+ and the
stdlib `audioop` module was removed in 3.13. Running this with the system
`python` (3.15 on this machine) installs into the wrong interpreter, so we
explicitly locate a 3.12 interpreter and build `.venv` with it.
"""
import platform
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
VENV = BASE / ".venv"


def find_python312() -> list[str] | None:
    if sys.version_info[:2] == (3, 12):
        return [sys.executable]
    candidates: list[list[str]] = []
    if platform.system() == "Windows":
        candidates.append(["py", "-3.12"])
    candidates += [["python3.12"], ["python3"]]
    for cmd in candidates:
        try:
            r = subprocess.run(cmd + ["-c", "import sys; print(sys.version_info[:2])"],
                               capture_output=True, text=True, timeout=30)
            if r.returncode == 0 and "(3, 12)" in r.stdout:
                return cmd
        except Exception:
            continue
    return None


def main() -> None:
    py = find_python312()
    if py is None:
        sys.exit("ERROR: Python 3.12 not found. Install it from python.org "
                 "(on Windows: `py -3.12` must work), then re-run setup.py.")

    print(f"Using interpreter: {' '.join(py)}")
    if not VENV.exists():
        print("Creating .venv ...")
        subprocess.run(py + ["-m", "venv", str(VENV)], check=True)

    venv_py = str(VENV / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python"))
    print("Installing requirements ...")
    subprocess.run([venv_py, "-m", "pip", "install", "--upgrade", "pip"], check=True)
    subprocess.run([venv_py, "-m", "pip", "install", "-r", str(BASE / "requirements.txt")], check=True)

    print("Installing Playwright Chromium ...")
    subprocess.run([venv_py, "-m", "playwright", "install", "chromium"], check=True)

    print("\nSetup complete! Start JARVIS with:  run.bat   (or: .venv\\Scripts\\python main.py)")


if __name__ == "__main__":
    main()
