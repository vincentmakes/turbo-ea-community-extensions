"""Every number and name the rules use, in one place (documented in SECURITY_PIPELINE.md)."""

from __future__ import annotations

import re

# --- names (community contract §1) -------------------------------------------------------

# A publisher is a lower-cased GitHub login; never two hyphens in a row, so "--" is an
# unambiguous separator inside an extension key.
PUBLISHER_RE = re.compile(r"^[a-z0-9](?:[a-z0-9]|-(?=[a-z0-9])){0,38}\Z")
EXT_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z")
# Core's KEY_PATTERN (bundle.py / teax.py).
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}\Z")
VERSION_RE = re.compile(r"^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\Z")

DATA_PREFIX = "community-"
CODE_PREFIX = "local-"
KEY_SEPARATOR = "--"

TIER_DATA = "data"
TIER_CODE = "code"

# --- listing text (community contract §3) ------------------------------------------------
# Each is at most Turbo EA's own limit, so the catalogue never drops an entry we publish:
# core's catalogue (community_catalog.py) takes name <= 100, summary <= 160,
# description <= 2000, reason <= 300; its data-only rules (teax.py) name <= 100,
# description <= 2000 on a single line. tests/test_limits_vs_core.py pins the comparison.

MAX_NAME_LENGTH = 80
MAX_SUMMARY_LENGTH = 160
MAX_DESCRIPTION_LENGTH = 2000
MAX_REASON_LENGTH = 300

# --- anti-spam ---------------------------------------------------------------------------

MIN_ACCOUNT_AGE_DAYS = 30
MAX_MERGED_SUBMISSIONS_PER_WEEK = 3
MAX_LISTINGS_PER_PUBLISHER = 10
MAX_OPEN_SUBMISSIONS = 1
# A submission pull request changes at most this many files. The pull request files API
# lists at most 3000 entries, so a cap well below that also means the list is complete.
MAX_PR_FILES = 300

# --- size and row caps -------------------------------------------------------------------

MiB = 1024 * 1024
# A data extension's files (core: at most 8 MiB unpacked, COMMUNITY_MAX_UNPACKED_BYTES).
MAX_DATA_SOURCE_BYTES = 5 * MiB
# The signed data bundle (core's catalogue drops a data entry over 5 MiB).
MAX_DATA_BUNDLE_BYTES = 5 * MiB
MAX_CONTENT_ROWS = 5000  # core: COMMUNITY_MAX_ROWS
MAX_CONTENT_FILES = 50
# An author-signed bundle (core's catalogue takes up to 20 MiB).
MAX_CODE_BUNDLE_BYTES = 5 * MiB
MAX_CODE_SOURCE_BYTES = 10 * MiB
MAX_SOURCE_FILES = 500
MAX_TEXT_FILE_BYTES = 2 * MiB
# Each source or text file of an author-signed extension (what the scanners read).
MAX_CODE_FILE_BYTES = 512 * 1024
MAX_LOGO_BYTES = 512 * 1024
# Third-party dependency wheels in one author-signed bundle (each is looked up on PyPI).
MAX_DEPENDENCY_WHEELS = 20

# --- archives (a .teax bundle and the wheels inside it) ----------------------------------

MAX_ARCHIVE_MEMBERS = 1000
MAX_ARCHIVE_UNPACKED_BYTES = 32 * MiB
MAX_ARCHIVE_MEMBER_BYTES = 16 * MiB
# A member that unpacks to more than this many times its compressed size is refused once it
# is at least RATIO_FLOOR_BYTES big (tiny files compress absurdly well and harm nobody).
MAX_COMPRESSION_RATIO = 100
RATIO_FLOOR_BYTES = 64 * 1024

# --- obfuscation heuristics (code tier; .py, .js, .mjs, .css) ----------------------------

MAX_LINE_LENGTH = 400
MAX_AVERAGE_LINE_LENGTH = 160
AVERAGE_LINE_FLOOR_BYTES = 2048
# A run of base64/hex-looking characters this long is an embedded blob, not source.
MAX_OPAQUE_RUN = 256
MAX_FILE_ENTROPY = 5.6
ENTROPY_FLOOR_BYTES = 1024

# --- publishing --------------------------------------------------------------------------

# How long a version stays on main before it is listed: the only window in which a harmful
# one that was merged automatically can be revoked before any instance sees it.
PUBLISH_DELAY_SECONDS = 48 * 3600
# An update of a listed extension waits less, because its publisher is known. It still waits:
# an update is also how a stolen account or signing key would strike. One that adds a
# capability or a grant, changes its backend dependencies or is signed with another key, one of
# an extension with a revoked version, and one that cannot be compared with the listed version
# get the full wait (_wait_for in publish.py).
UPDATE_DELAY_SECONDS = 24 * 3600
COMMUNITY_KEY_ID = "community-1"
INDEX_FORMAT = "turbo-ea-community-extensions-index"
INDEX_FORMAT_VERSION = 1
MAX_INDEX_ENTRIES = 2000

# --- Dependabot security updates (merged automatically, see automerge.py) ----------------

DEPENDABOT_LOGIN = "dependabot[bot]"
DEPENDABOT_ID = 49699333
# The account GitHub itself commits with (Dependabot's commits, the web editor), which signs
# with GitHub's key.
GITHUB_WEB_FLOW_ID = 19864447
# dependabot/<ecosystem>/<directory>/<group>-<digest>, from .github/dependabot.yml.
SECURITY_UPDATE_BRANCH_PREFIX = "dependabot/pip/tools/tooling-security-"
# The only files such an update may change (without an owner in .github/CODEOWNERS). The
# principle: nothing unreviewed is installed in a job that holds a secret or a write token.
# These three are installed only by the checks, with a read-only token and no secret.
SECURITY_UPDATE_PATHS = frozenset(
    {
        "tools/requirements-dev.txt",
        "tools/requirements-lint.txt",
        "tools/requirements-scan.txt",
    }
)
# Installed by the publish job, next to the signing key and a write token, and by the
# validators: the owner reviews every change to it.
PUBLISHER_REQUIREMENTS = "tools/requirements.txt"

# --- required checks: check-run name -> the workflow file that must have produced it -----

REQUIRED_CHECKS: dict[str, str] = {
    "Submission rules": ".github/workflows/validate.yml",
    "Submission scanners": ".github/workflows/validate.yml",
    "Tests and lint": ".github/workflows/ci.yml",
    "Secret scan": ".github/workflows/security.yml",
    "Dependency audit": ".github/workflows/security.yml",
    "Workflow lint": ".github/workflows/security.yml",
    "CodeQL (python)": ".github/workflows/codeql.yml",
    "CodeQL (actions)": ".github/workflows/codeql.yml",
}
DEFAULT_BRANCH = "main"


def human_bytes(n: int) -> str:
    """``5 MiB``, ``512 KiB`` or ``1500 bytes``: limits in messages come from the constants."""
    for unit, size in (("MiB", 1024 * 1024), ("KiB", 1024)):
        if n >= size and n % size == 0:
            return f"{n // size} {unit}"
    return f"{n} bytes"
