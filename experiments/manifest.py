import hashlib
import json
import platform
import subprocess
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "experiments" / "results"


def _run(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, check=True, cwd=ROOT).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _version(package):
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def manifest(config, packages=(), data_files=()):
    return {
        "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "code_version": _run("git", "rev-parse", "--short", "HEAD"),
        "uncommitted_changes": bool(_run("git", "status", "--porcelain")),
        "python": platform.python_version(),
        "cpu": _run("sh", "-c", "lscpu | sed -n 's/^Model name: *//p'"),
        "gpu": _run("nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"),
        "packages": {p: _version(p) for p in packages},
        "data": {Path(f).name: file_hash(f) for f in data_files},
        "config": config,
    }


def save(name, config, results, packages=(), data_files=()):
    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{name}.json"
    payload = {"manifest": manifest(config, packages, data_files), "results": results}
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    return path
