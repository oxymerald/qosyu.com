"""Frozen research code vendored verbatim from QOSYU_Research_Stage4_v1_1.zip.

Nothing under ``vendor/qosyu_research`` or ``vendor/configs`` may be edited: the
files are byte-identical to the locked Stage 4 archive and are checked against
``MANIFEST.sha256`` by ``tests/test_vendor_qosyu_research.py``. Production glue
belongs outside this directory. See ``vendor/README.md``.

``vendor/qosyu_stage7/stage7_lib.py`` is the Stage 7 library (fast exact P construction,
Ruin & Recreate, relocate/swap/2-opt), byte-identical to the Stage 7 evidence archive and
imported only through ``load_stage7()``, which checks its SHA-256 first.
"""
from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
import threading

VENDOR_DIR = Path(__file__).resolve().parent
MANIFEST = VENDOR_DIR / "MANIFEST.sha256"
PARAMETER_LOCK = VENDOR_DIR / "configs" / "parameter_lock.json"
# Stage 7 library (Прил. 7), byte-identical to the line in QOSYU_Stage7_Evidence.zip/MANIFEST.sha256.
STAGE7_LIB = VENDOR_DIR / "qosyu_stage7" / "stage7_lib.py"
STAGE7_LIB_SHA256 = "b6aabc0d8da7352f8410ca6a464b9a1519b06cabb6707045c749b438a6404cbc"
_stage7_lock = threading.Lock()

_PACKAGE_PREFIX = "src/qosyu_research/"
_CONFIG_PREFIX = "configs/"
_FIXTURE_PREFIXES = ("datasets/", "runs/")


def enable_qosyu_research() -> None:
    """Make the frozen package importable under its original name ``qosyu_research``.

    The research code uses absolute imports, so its parent directory must be on
    ``sys.path``. It is appended, never prepended, so it cannot shadow anything.
    """
    path = str(VENDOR_DIR)
    if path not in sys.path:
        sys.path.append(path)


def load_stage7():
    """Import the vendored Stage 7 library after checking its SHA-256; cached in ``sys.modules``.

    It is registered under its original name ``stage7_lib`` and imports the frozen
    ``qosyu_research`` package, so that package is enabled first.
    """
    with _stage7_lock:
        module = sys.modules.get("stage7_lib")
        if module is not None:
            return module
        source = STAGE7_LIB.read_bytes()
        if sha256(source).hexdigest() != STAGE7_LIB_SHA256:
            raise ImportError("vendored stage7_lib.py does not match the Stage 7 evidence manifest")
        enable_qosyu_research()
        spec = importlib.util.spec_from_file_location("stage7_lib", STAGE7_LIB)
        module = importlib.util.module_from_spec(spec)
        sys.modules["stage7_lib"] = module
        try:
            # Execute exactly the bytes that were hashed.
            exec(compile(source, str(STAGE7_LIB), "exec"), module.__dict__)
        except BaseException:
            del sys.modules["stage7_lib"]
            raise
        return module


def stage7_digest() -> str:
    return STAGE7_LIB_SHA256


def manifest_entries() -> dict[str, str]:
    """Archive-relative path -> SHA-256, copied verbatim from the archive manifest."""
    entries = {}
    for line in MANIFEST.read_text(encoding="ascii").splitlines():
        digest, path = line.split("  ", 1)
        entries[path] = digest
    return entries


def manifest_digest() -> str:
    """Identifies the exact vendored model version; stored with every production run."""
    return sha256(MANIFEST.read_bytes()).hexdigest()


def _local_path(archive_path: str, vendor_dir: Path, fixtures_root: Path | None) -> Path | None:
    if archive_path.startswith(_PACKAGE_PREFIX):
        return vendor_dir / "qosyu_research" / archive_path.removeprefix(_PACKAGE_PREFIX)
    if archive_path.startswith(_CONFIG_PREFIX):
        return vendor_dir / archive_path
    if archive_path.startswith(_FIXTURE_PREFIXES):
        return None if fixtures_root is None else fixtures_root / archive_path
    raise ValueError(f"Unexpected manifest path: {archive_path}")


def manifest_problems(fixtures_root: Path | None = None, *, vendor_dir: Path = VENDOR_DIR) -> list[str]:
    """Empty when every vendored file matches the archive byte for byte.

    Also reports files added to the package that the archive does not contain.
    Test fixtures are checked only when ``fixtures_root`` is given (they are not
    shipped in the Docker image).
    """
    problems = []
    entries = manifest_entries()
    for archive_path, expected in sorted(entries.items()):
        local = _local_path(archive_path, vendor_dir, fixtures_root)
        if local is None:
            continue
        if not local.is_file():
            problems.append(f"missing: {archive_path}")
        elif sha256(local.read_bytes()).hexdigest() != expected:
            problems.append(f"modified: {archive_path}")
    listed = {p for p in entries if p.startswith(_PACKAGE_PREFIX)}
    package = vendor_dir / "qosyu_research"
    for local in sorted(package.rglob("*")):
        if not local.is_file() or "__pycache__" in local.parts:
            continue
        archive_path = _PACKAGE_PREFIX + local.relative_to(package).as_posix()
        if archive_path not in listed:
            problems.append(f"not in archive: {archive_path}")
    return problems
