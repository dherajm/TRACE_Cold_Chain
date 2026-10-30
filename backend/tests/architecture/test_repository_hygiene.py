"""AC-13 (NFR-05): .env is git-ignored, .env.example lists names only, no credentials in the repository.

The credential scan is a pattern check over files git tracks or would track. It
is not a substitute for a dedicated secret scanner.
"""

import re
import subprocess
from pathlib import Path

import pytest

from app.config import ENV_VAR_NAMES

REPO_ROOT = Path(__file__).resolve().parents[3]

# Names read by demo authentication rather than Settings (FR-AUTH-02, confirmed).
AUTH_ENV_VAR_NAMES = {"TRACE_DEMO_USERS"}

SECRET_PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "quoted credential assignment": re.compile(
        r"""(?i)\b(?:password|passwd|secret|client_?secret|api_?key|access_?token|auth_?token)\b["']?[ \t]*[:=][ \t]*["'][^"'\s]{6,}["']"""
    ),
    "demo password value": re.compile(r"(?m)^[ \t]*(?:export[ \t]+)?TRACE_DEMO_PASSWORD_[A-Z0-9_]+[ \t]*=[ \t]*\S"),
    "bearer token": re.compile(r"\bBearer[ \t]+[A-Za-z0-9\-._~+/]{20,}=*"),
    "credentials in URL": re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@\"'<>]+:[^/\s@\"'<>]+@"),
}


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False)


def _repository_files() -> list[Path]:
    result = _git("ls-files", "--cached", "--others", "--exclude-standard", "-z")
    assert result.returncode == 0, result.stderr
    return [REPO_ROOT / name for name in result.stdout.split("\0") if name]


def _env_example_names() -> list[str]:
    lines = (REPO_ROOT / ".env.example").read_text().splitlines()
    return [line.split("=", 1)[0] for line in lines if line.strip() and not line.lstrip().startswith("#")]


def test_dotenv_is_git_ignored() -> None:
    assert _git("check-ignore", "-q", ".env").returncode == 0
    assert _git("check-ignore", "-q", "backend/.env").returncode == 0


def test_env_example_is_not_ignored() -> None:
    assert _git("check-ignore", "-q", ".env.example").returncode == 1


@pytest.mark.parametrize(
    "path",
    [
        ".env.local",
        "frontend/.env.local",
        ".venv/bin/python",
        "frontend/node_modules/react/index.js",
        "trace.sqlite3",
        "backend/trace.sqlite3",
        "backend/app/__pycache__/config.cpython-311.pyc",
        ".pytest_cache/README.md",
        "frontend/dist/index.html",
    ],
)
def test_local_and_generated_files_are_ignored(path: str) -> None:
    assert _git("check-ignore", "-q", path).returncode == 0


@pytest.mark.parametrize(
    "path",
    ["frontend/package-lock.json", "frontend/src/lib/format.ts", "frontend/src/App.tsx", "backend/app/main.py"],
)
def test_source_and_lock_files_are_not_ignored(path: str) -> None:
    assert _git("check-ignore", "-q", path).returncode == 1


def test_no_dotenv_file_is_tracked() -> None:
    tracked = _git("ls-files", "-z").stdout.split("\0")
    assert not [name for name in tracked if Path(name).name == ".env"]


def test_env_example_contains_names_only() -> None:
    lines = (REPO_ROOT / ".env.example").read_text().splitlines()
    for line in lines:
        if line.strip() and not line.lstrip().startswith("#"):
            assert re.fullmatch(r"[A-Z][A-Z0-9_]*=", line), f"not a bare name: {line!r}"


def test_env_example_matches_configuration() -> None:
    names = _env_example_names()
    assert len(names) == len(set(names))
    assert set(names) == set(ENV_VAR_NAMES.values()) | AUTH_ENV_VAR_NAMES


def test_secret_patterns_detect_examples() -> None:
    samples = {
        "private key": "-----BEGIN " + "RSA PRIVATE KEY-----",
        "AWS access key": "AKIA" + "ABCDEFGHIJKLMNOP",
        "quoted credential assignment": 'password = "' + 'hunter22"',
        "demo password value": "TRACE_DEMO_PASSWORD_ALICE" + "=s3cret",
        "bearer token": "Authorization: Bearer " + "abcdefghijklmnopqrstuvwxyz",
        "credentials in URL": "hana://user" + ":pass@host",
    }
    for name, sample in samples.items():
        assert SECRET_PATTERNS[name].search(sample), name
    assert not SECRET_PATTERNS["demo password value"].search("# e.g. TRACE_DEMO_PASSWORD_ALICE=\nTRACE_LLM_ENABLED=")


def test_repository_files_contain_no_credentials() -> None:
    files = _repository_files()
    assert any(path.name == "CLAUDE.md" for path in files)
    findings = []
    for path in files:
        try:
            text = path.read_text()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for name, pattern in SECRET_PATTERNS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                findings.append(f"{path.relative_to(REPO_ROOT)}:{line}: {name}")
    assert findings == []
