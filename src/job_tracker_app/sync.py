"""Cross-device sync orchestration (desktop).

Turns the canonical sync state (see ``sync_core``) into the app's
local data files and the private GitHub repo files. The flow for one
sync:

1. read the local state from the app data files,
2. read the remote state from the sync repo (missing files are empty),
3. merge the three states (base snapshot, local, remote),
4. push the merged store files to the repo,
5. apply the merged state to the local app data files,
6. store the merged state as the new base snapshot.

The base snapshot is kept in ``user_data/.sync_base.json`` (see
``sync_core.save_base``).
"""

import json
import os
import tempfile
import threading

from . import app_core
from .app_core import (
    AI_CONFIG_FILE,
    DATA_FILE,
    DEFAULT_USER_DETAILS,
    INTRO_PROFILE_FIELDS,
    USER_CV_DIR,
    _read_user_details_data,
    ensure_cover_directories,
    find_cv_files,
    read_ai_config,
    read_applications,
    write_applications,
)
from .sync_api import GitHubClient
from .sync_core import (
    SYNC_STORE_FILES,
    empty_state,
    load_base,
    merge_states,
    save_base,
    state_to_store_files,
    states_equal,
    store_files_to_state,
)

# Where the sync repo settings (repo + token) live.
SYNC_SETTINGS_FILE = app_core.USER_DATA_DIR / "sync_settings.json"
# Base snapshot of the last synced state.
BASE_FILE = app_core.USER_DATA_DIR / ".sync_base.json"

DEFAULT_SYNC_CONFIG = {"repo": "MREnriza/jobtrackerprivate", "token": ""}


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def load_sync_config():
    """Load sync settings; missing file -> defaults (repo, no token)."""
    try:
        data = json.loads(SYNC_SETTINGS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return dict(DEFAULT_SYNC_CONFIG)
    if not isinstance(data, dict):
        return dict(DEFAULT_SYNC_CONFIG)
    config = dict(DEFAULT_SYNC_CONFIG)
    config.update({k: v for k, v in data.items() if k in ("repo", "token")})
    return config


def save_sync_config(config):
    """Persist sync settings (repo + token)."""
    config = dict(config)
    config.setdefault("repo", DEFAULT_SYNC_CONFIG["repo"])
    config.setdefault("token", "")
    SYNC_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=SYNC_SETTINGS_FILE.stem + "_", suffix=".tmp",
                               dir=str(SYNC_SETTINGS_FILE.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(config, indent=2) + "\n")
        os.replace(tmp, SYNC_SETTINGS_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def effective_sync_config(repo, token, saved=None):
    """Config to save from the dialog fields.

    A blank token field means "keep the saved token" - the field can be
    empty because the user only changed the repo, and overwriting the
    stored token with "" would silently disable sync.
    """
    saved = saved if isinstance(saved, dict) else {}
    return {
        "repo": (repo or "").strip() or saved.get("repo") or DEFAULT_SYNC_CONFIG["repo"],
        "token": (token or "").strip() or saved.get("token", ""),
    }


# --------------------------------------------------------------------------
# Local state <-> app data files
# --------------------------------------------------------------------------

def _person_from_data(data):
    """Flat person dict (details + intro keys) from a user_details.json dict."""
    person = {}
    for key in DEFAULT_USER_DETAILS:
        person[key] = data.get(key, "") if isinstance(data, dict) else ""
    for key, _label in INTRO_PROFILE_FIELDS:
        person[key] = data.get(key, "") if isinstance(data, dict) else ""
    return person


def read_local_state():
    """Read the canonical sync state from the app's local data."""
    ensure_cover_directories()
    # Jobs.
    if DATA_FILE.exists():
        rows, _ = read_applications(DATA_FILE, blank_date="")
    else:
        rows = []
    # Person (user_details.json holds details + intro in one flat object).
    data = _read_user_details_data()
    person = _person_from_data(data)
    # AI settings.
    ai = read_ai_config()
    # CV: exactly one PDF in userCV (bytes); otherwise none.
    cv_files = find_cv_files()
    cv = cv_files[0].read_bytes() if len(cv_files) == 1 else None
    return {"jobs": rows, "person": person, "ai": ai, "cv": cv}


def _atomic_write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.stem + "_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def apply_state_to_local(state):
    """Write a merged sync state into the app's local data files."""
    # Jobs CSV.
    write_applications(DATA_FILE, state["jobs"])
    # Person (flat user_details.json).
    _atomic_write_json(app_core.USER_DETAILS_FILE, state["person"])
    # AI settings.
    _atomic_write_json(AI_CONFIG_FILE, state["ai"])
    # CV: replace the userCV folder contents with the synced PDF.
    for path in find_cv_files():
        try:
            path.unlink()
        except OSError:
            pass
    if state["cv"] is not None:
        target = USER_CV_DIR / "cv.pdf"
        target.write_bytes(state["cv"])


# --------------------------------------------------------------------------
# Remote repo <-> store files
# --------------------------------------------------------------------------

def fetch_remote_files(client):
    """Read the managed store files from the repo.

    Returns ``{filename: bytes}``; missing files are absent.
    """
    files = {}
    for name in SYNC_STORE_FILES:
        result = client.get_file(name)
        if result is not None:
            _sha, data = result
            files[name] = data
    return files


def push_files(client, files):
    """Create/update/delete the managed store files to match ``files``.

    Files whose remote bytes already match are left untouched, so a
    sync with no changes makes no commits.
    """
    for name in SYNC_STORE_FILES:
        result = client.get_file(name)
        if name in files:
            data = files[name]
            if result is not None:
                if result[1] == data:
                    continue
                client.put_file(name, data, sha=result[0], message=f"Sync {name}")
            else:
                client.put_file(name, data, message=f"Sync {name}")
        elif result is not None:
            client.delete_file(name, result[0], message=f"Sync {name}")


# --------------------------------------------------------------------------
# The one-shot sync
# --------------------------------------------------------------------------

# Serialises syncs in this process: the startup/auto sync thread and the
# Sync dialog can both call sync_once(); concurrent runs would race on the
# base snapshot.
_SYNC_LOCK = threading.Lock()


def sync_once():
    """Pull, merge, push, and apply. Returns the merge report.

    The report has an extra ``applied`` flag telling whether the local
    data was rewritten (so callers only refresh their UI when needed).
    """
    with _SYNC_LOCK:
        return _sync_once()


def _sync_once():
    config = load_sync_config()
    if not config.get("token"):
        raise RuntimeError(
            "Sync is not configured.\n\n"
            f"Set it up in the Sync dialog (repo: {config.get('repo', DEFAULT_SYNC_CONFIG['repo'])})."
        )
    client = GitHubClient(config["repo"], config["token"])

    base = load_base(BASE_FILE)
    if base is None:
        base = empty_state()
    local = read_local_state()

    remote_files = fetch_remote_files(client)
    if remote_files:
        remote = store_files_to_state(remote_files)
    else:
        remote = empty_state()

    merged, report = merge_states(base, local, remote)
    files = state_to_store_files(merged)

    # Push the merged store files (only files whose bytes changed).
    push_files(client, files)

    # Apply the merged state only when it differs from what is on disk.
    applied = not states_equal(merged, local)
    if applied:
        apply_state_to_local(merged)

    # The merged state becomes the new base snapshot.
    if not states_equal(base, merged):
        save_base(BASE_FILE, merged)

    report["applied"] = applied
    return report
