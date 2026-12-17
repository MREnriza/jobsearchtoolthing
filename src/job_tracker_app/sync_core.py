"""Cross-device sync core (pure logic).

This module holds the platform-neutral parts of syncing the desktop and
Android versions: the canonical sync state, the 3-way merge used to
combine the local data with the remote data from the private GitHub
repo, and the conversions between that state and the store file set
(``jobs.csv``, ``person.json``, ``ai_settings.json``, ``cv.pdf``).

The Android app ports this module to ``android-app/www/sync_core.js``
(mirrored, with tests in both suites). The merge rules:

- Jobs are matched row-by-row by identity
  ``(fold_loose(role), fold_loose(company), date)``; rows added on one
  side only are kept; rows changed on both sides are merged field by
  field (one side changed -> that side's value; both changed the same
  field differently -> local wins and the conflict is recorded).
  A row deleted on one side while the other side kept it unchanged is
  deleted; a delete conflicting with a modification on the other side
  is recorded and the modified row is kept.
- The person blob and AI settings are merged key by key (a dict is
  not one value: two devices editing different fields must not lose
  each other's edits). Each key uses the same three-way "one side
  changed" rule. The AI ``api_key`` additionally never loses a
  non-empty value to an empty side unless that side explicitly
  cleared a key that existed in the base.
- The CV (PDF bytes) is merged with the simple three-way rule: if
  only one side differs from the base, that side wins; if both sides
  changed and differ, local wins and the conflict is recorded.

Everything in this module is pure (no I/O) except the base snapshot
load/save, which use ordinary JSON files.
"""

import base64
import json
import os
import pathlib
import tempfile

from .app_core import (
    applications_to_csv_bytes,
    fold_loose,
    read_applications_text,
)

# The files managed in the sync repo.
SYNC_STORE_FILES = ("jobs.csv", "person.json", "ai_settings.json", "cv.pdf")

# Canonical job row fields (same as the CSV columns / Android rows).
JOB_FIELDS = ("role", "company", "country", "status", "date")

BASE_VERSION = 1

# Canonical sync state:
#   jobs:  list of row dicts (role, company, country, status, date)
#   person: flat dict (user_details.json shape: details + intro keys)
#   ai:    dict (ai_settings.json shape: provider, base_url, model, api_key)
#   cv:    bytes of the CV PDF, or None


def empty_state():
    """The state used when nothing has been synced yet."""
    return {"jobs": [], "person": {}, "ai": {}, "cv": None}


# --------------------------------------------------------------------------
# Job rows
# --------------------------------------------------------------------------

def normalize_row(row):
    """Return a row dict with exactly the canonical fields (string values)."""
    if not isinstance(row, dict):
        raise ValueError("A job row must be an object.")
    return {key: str(row.get(key, "") or "") for key in JOB_FIELDS}


def row_identity(row):
    """Identity used to match rows across the base/local/remote states."""
    row = normalize_row(row)
    return (fold_loose(row["role"]), fold_loose(row["company"]), row["date"])


def index_rows(rows):
    """Map identity -> row (last row with the same identity wins)."""
    index = {}
    for row in rows:
        index[row_identity(row)] = normalize_row(row)
    return index


def merge_jobs(base, local, remote):
    """Three-way merge of job rows.

    Returns ``(merged_rows, conflicts)``. ``conflicts`` is a list of
    report dicts (see the module docstring).
    """
    base_index = index_rows(base)
    local_index = index_rows(local)
    remote_index = index_rows(remote)

    # Deterministic order: base order first, then local-only, then
    # remote-only ids (first occurrence wins).
    order = list(base_index)
    for ident in local_index:
        if ident not in base_index and ident not in order:
            order.append(ident)
    for ident in remote_index:
        if ident not in base_index and ident not in order:
            order.append(ident)

    merged = {}
    conflicts = []

    for ident in order:
        base_row = base_index.get(ident)
        local_row = local_index.get(ident)
        remote_row = remote_index.get(ident)

        if base_row is None:
            # Added on one or both sides.
            if local_row is not None and remote_row is not None:
                if local_row == remote_row:
                    merged[ident] = local_row
                else:
                    conflicts.append({
                        "type": "job_conflict",
                        "identity": list(ident),
                        "local": local_row,
                        "remote": remote_row,
                    })
                    merged[ident] = local_row
            elif local_row is not None:
                merged[ident] = local_row
            elif remote_row is not None:
                merged[ident] = remote_row
            continue

        # The row exists in the base.
        if local_row == base_row and remote_row == base_row:
            merged[ident] = base_row
        elif local_row == base_row:
            # Local unchanged: remote's version (or deletion) applies.
            if remote_row is not None:
                merged[ident] = remote_row
        elif remote_row == base_row:
            # Remote unchanged: local's version (or deletion) applies.
            if local_row is not None:
                merged[ident] = local_row
        else:
            # Both sides changed the row (or one deleted it).
            if local_row is None and remote_row is None:
                continue  # deleted on both sides
            if local_row is None or remote_row is None:
                # Delete on one side vs. modification on the other.
                conflicts.append({
                    "type": "job_conflict",
                    "identity": list(ident),
                    "local": local_row,
                    "remote": remote_row,
                })
                merged[ident] = local_row if local_row is not None else remote_row
                continue
            row = dict(base_row)
            for field in JOB_FIELDS:
                base_value = base_row[field]
                local_value = local_row[field]
                remote_value = remote_row[field]
                if local_value == base_value and remote_value != base_value:
                    row[field] = remote_value
                elif remote_value == base_value and local_value != base_value:
                    row[field] = local_value
                elif local_value == remote_value:
                    row[field] = local_value
                else:
                    conflicts.append({
                        "type": "job_field_conflict",
                        "identity": list(ident),
                        "field": field,
                        "base": base_value,
                        "local": local_value,
                        "remote": remote_value,
                    })
                    row[field] = local_value  # local wins; recorded
            merged[ident] = row

    rows = [merged[ident] for ident in order if ident in merged]
    return rows, conflicts


# --------------------------------------------------------------------------
# Scalar (JSON) / binary values: person, ai, cv
# --------------------------------------------------------------------------

def merge_value(base, local, remote):
    """Three-way merge of a scalar value (dict, bytes, or None).

    Returns ``(value, conflict)`` where ``conflict`` is None or a
    report dict.
    """
    if local == base:
        return remote, None
    if remote == base:
        return local, None
    if local == remote:
        return local, None
    return local, {
        "type": "conflict",
        "base": base,
        "local": local,
        "remote": remote,
    }


def merge_dict_fields(base, local, remote, kind, secret_fields=()):
    """Three-way merge of a flat dict, one key at a time.

    Returns ``(merged_dict, conflicts)``. ``kind`` names the source
    (``"person"``/``"ai"``) in the conflict report. ``secret_fields``
    (e.g. ``api_key``) never lose a non-empty value to an empty side
    unless that side explicitly cleared a key present in the base.
    """
    base = base if isinstance(base, dict) else {}
    local = local if isinstance(local, dict) else {}
    remote = remote if isinstance(remote, dict) else {}
    keys = list(dict.fromkeys([*base, *local, *remote]))
    merged = {}
    conflicts = []
    for key in keys:
        base_value = base.get(key, "")
        # A key missing on one side is "unchanged" there, not deleted:
        # person/AI settings have a fixed schema and a partial remote
        # file must not wipe the other fields.
        local_value = local[key] if key in local else base_value
        remote_value = remote[key] if key in remote else base_value
        value, conflict = merge_value(base_value, local_value, remote_value)
        if key in secret_fields and isinstance(value, str) and not value:
            # A saved secret is never deleted by an empty side: the other
            # side may simply not have it. Clear it on both devices (or in
            # both files) to remove it.
            kept = local_value or remote_value
            if kept:
                value = kept
                if conflict is None:
                    conflict = {
                        "type": "conflict",
                        "base": base_value,
                        "local": local_value,
                        "remote": remote_value,
                    }
        if conflict is not None:
            conflicts.append({**conflict, "type": f"{kind}_field_conflict", "field": key})
        merged[key] = value
    return merged, conflicts


def merge_states(base, local, remote):
    """Merge two local/remote states against a common base state.

    Returns ``(merged_state, report)``.
    """
    jobs, job_conflicts = merge_jobs(base["jobs"], local["jobs"], remote["jobs"])
    person, person_conflicts = merge_dict_fields(
        base["person"], local["person"], remote["person"], "person")
    ai, ai_conflicts = merge_dict_fields(
        base["ai"], local["ai"], remote["ai"], "ai", secret_fields=("api_key",))
    cv, cv_conflict = merge_value(base["cv"], local["cv"], remote["cv"])
    state = {"jobs": jobs, "person": person, "ai": ai, "cv": cv}
    report = {
        "job_conflicts": job_conflicts,
        "person_conflict": bool(person_conflicts),
        "ai_conflict": bool(ai_conflicts),
        "cv_conflict": bool(cv_conflict),
    }
    return state, report


# --------------------------------------------------------------------------
# State <-> store file conversions
# --------------------------------------------------------------------------

def _json_bytes(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def state_to_store_files(state):
    """Convert a sync state into {store filename: bytes}.

    ``cv.pdf`` is only present when the state has a CV.
    """
    files = {}
    files["jobs.csv"] = applications_to_csv_bytes(state["jobs"])
    files["person.json"] = _json_bytes(state["person"])
    files["ai_settings.json"] = _json_bytes(state["ai"])
    if state["cv"] is not None:
        files["cv.pdf"] = state["cv"]
    return files


def store_files_to_state(files):
    """Convert {store filename: bytes} into a sync state."""
    state = {"jobs": [], "person": {}, "ai": {}, "cv": None}
    if "jobs.csv" in files:
        rows, _ = read_applications_text(files["jobs.csv"].decode("utf-8-sig"), "")
        state["jobs"] = rows
    if "person.json" in files:
        state["person"] = json.loads(files["person.json"].decode("utf-8"))
    if "ai_settings.json" in files:
        state["ai"] = json.loads(files["ai_settings.json"].decode("utf-8"))
    if "cv.pdf" in files:
        state["cv"] = files["cv.pdf"]
    return state


# --------------------------------------------------------------------------
# Base snapshot (last synced state, kept on the device)
# --------------------------------------------------------------------------

def states_equal(a, b):
    """True when two sync states carry the same data."""
    if a is None or b is None:
        return a is b
    return (a.get("jobs") == b.get("jobs") and a.get("person") == b.get("person")
            and a.get("ai") == b.get("ai") and a.get("cv") == b.get("cv"))

def save_base(path, state):
    """Write the base snapshot (JSON; the CV is base64)."""
    data = {
        "version": BASE_VERSION,
        "jobs": state["jobs"],
        "person": state["person"],
        "ai": state["ai"],
        "cv": base64.b64encode(state["cv"]).decode("ascii") if state["cv"] is not None else None,
    }
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.stem + "_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_base(path):
    """Load the base snapshot; returns None when missing or invalid."""
    path = pathlib.Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict) or data.get("version") != BASE_VERSION:
        return None
    state = {
        "jobs": data.get("jobs") or [],
        "person": data.get("person") or {},
        "ai": data.get("ai") or {},
        "cv": None,
    }
    cv_b64 = data.get("cv")
    if cv_b64:
        try:
            state["cv"] = base64.b64decode(cv_b64)
        except Exception:
            return None
    return state
