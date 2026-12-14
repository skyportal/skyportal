import io
import os
import re
import shutil
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath

import requests

from .. import __version__
from .cache import cache_folder

SKYPORTAL_ROOT = Path(__file__).resolve().parents[2]
SKYPORTAL_PATHS = (
    "skyportal",
    "static/js",
    "services",
    "baselayer",
    "doc",
    "config.yaml.defaults",
    "README.md",
    "ARCHITECTURE.md",
)
BOOM_REPO = "boom-astro/boom"
BOOM_CACHE = Path(cache_folder) / "source_code"
TAG_TTL_SECONDS = 3600

EXTENSIONS = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".rs",
    ".md",
    ".rst",
    ".yaml",
    ".yml",
    ".toml",
    ".json",
    ".avsc",
    ".proto",
    ".sql",
    ".defaults",
    ".css",
    ".html",
}
SKIPPED_DIRS = {"node_modules", "__pycache__", ".git", "build", "dist"}
HIDDEN_NAMES = {"config.yaml", ".env"}
MAX_FILE_BYTES = 512_000
MAX_LINE_CHARS = 200
MAX_READ_CHARS = 15_000

_indexes = {}
_boom_tag = {"tag": None, "checked": 0.0}


def _readable(relative, size):
    path = PurePosixPath(relative)
    return (
        path.suffix in EXTENSIONS
        and path.name not in HIDDEN_NAMES
        and not SKIPPED_DIRS.intersection(path.parts[:-1])
        and size <= MAX_FILE_BYTES
    )


def _index(root, entries):
    files = []
    for entry in entries:
        base = root / entry
        if base.is_file():
            files.append(entry)
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIPPED_DIRS]
            for name in filenames:
                path = Path(dirpath) / name
                relative = path.relative_to(root).as_posix()
                if _readable(relative, path.stat().st_size):
                    files.append(relative)
    return sorted(files)


def _latest_boom_tag():
    now = time.time()
    if _boom_tag["tag"] and now - _boom_tag["checked"] < TAG_TTL_SECONDS:
        return _boom_tag["tag"]
    try:
        response = requests.get(
            f"https://api.github.com/repos/{BOOM_REPO}/releases/latest", timeout=20
        )
        response.raise_for_status()
        _boom_tag.update(tag=response.json()["tag_name"], checked=now)
    except (requests.RequestException, KeyError, ValueError):
        if not _boom_tag["tag"]:
            raise
    return _boom_tag["tag"]


def _boom_root(tag):
    root = BOOM_CACHE / f"boom-{tag}"
    if root.is_dir():
        return root
    response = requests.get(
        f"https://codeload.github.com/{BOOM_REPO}/tar.gz/refs/tags/{tag}", timeout=60
    )
    response.raise_for_status()
    BOOM_CACHE.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=BOOM_CACHE))
    with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
        for member in archive:
            parts = PurePosixPath(member.name).parts[1:]
            if not member.isfile() or not parts or ".." in parts:
                continue
            relative = "/".join(parts)
            if not _readable(relative, member.size):
                continue
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())
    try:
        staging.rename(root)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)
    return root


def code_tree(repo):
    if repo == "skyportal":
        key = ("skyportal", __version__)
        if key not in _indexes:
            _indexes[key] = _index(SKYPORTAL_ROOT, SKYPORTAL_PATHS)
        return SKYPORTAL_ROOT, __version__, _indexes[key]
    tag = _latest_boom_tag()
    root = _boom_root(tag)
    key = ("boom", tag)
    if key not in _indexes:
        _indexes[key] = _index(root, ("",))
    return root, tag, _indexes[key]


def _clean_path(path):
    return PurePosixPath("/", path or "").as_posix().strip("/")


def search_code(repo, pattern, path=None, limit=30):
    root, ref, files = code_tree(repo)
    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error:
        regex = re.compile(re.escape(pattern), re.IGNORECASE)
    prefix = _clean_path(path)
    matches = []
    for relative in files:
        if prefix and not (relative == prefix or relative.startswith(f"{prefix}/")):
            continue
        text = (root / relative).read_text(errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if regex.search(line):
                if len(matches) == limit:
                    return {"repo": repo, "ref": ref, "matches": matches, "more": True}
                matches.append(
                    {
                        "path": relative,
                        "line": number,
                        "text": line.strip()[:MAX_LINE_CHARS],
                    }
                )
    return {"repo": repo, "ref": ref, "matches": matches, "more": False}


def read_code(repo, path, start_line=1, line_count=200):
    root, ref, files = code_tree(repo)
    relative = _clean_path(path)
    if relative in files:
        lines = (root / relative).read_text(errors="replace").splitlines()
        shown, size = [], 0
        for number in range(start_line, min(start_line + line_count, len(lines) + 1)):
            line = f"{number}: {lines[number - 1]}"
            size += len(line) + 1
            if shown and size > MAX_READ_CHARS:
                break
            shown.append(line)
        return {
            "repo": repo,
            "ref": ref,
            "path": relative,
            "total_lines": len(lines),
            "start_line": start_line,
            "end_line": start_line + len(shown) - 1,
            "text": "\n".join(shown),
        }
    prefix = f"{relative}/" if relative else ""
    children = set()
    for name in files:
        if name.startswith(prefix):
            child, _, rest = name.removeprefix(prefix).partition("/")
            children.add(f"{child}/" if rest else child)
    if not children:
        raise FileNotFoundError(f"{relative} is not a readable file or directory")
    return {
        "repo": repo,
        "ref": ref,
        "path": relative or "/",
        "entries": sorted(children),
    }
