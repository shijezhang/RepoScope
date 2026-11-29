"""Validated server-managed test execution profiles.

Profile identity and profile validity are separate concerns: authorization
scopes may bind an unregistered profile, while execution requires the full
validated profile.
"""

import json
import re
from pathlib import Path, PurePosixPath

from reposcope.config import RepoScopeError

PROFILE_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
ALLOWED_FIELDS = {
    "image",
    "python",
    "timeout",
    "memory",
    "cpus",
    "pids_limit",
    "test_paths",
    "pytest_plugins",
    "max_checkout_file_bytes",
}


def profile_path(settings, repo, *, strict):
    identifier = repo.get("profile_id")
    if not identifier or not isinstance(identifier, str):
        raise RepoScopeError("invalid_profile", "Invalid execution profile")
    # Authorization binds one safe server filename; execution additionally requires the protocol id shape.
    valid = bool(PROFILE_ID.fullmatch(identifier)) if strict else Path(identifier).name == identifier
    if not valid:
        raise RepoScopeError("invalid_profile", "Invalid execution profile")
    return settings.home / "profiles" / (identifier + ".json")


def read_profile(settings, repo, *, required, strict):
    """Return server JSON unchanged; None only when an optional profile is absent."""
    try:
        path = profile_path(settings, repo, strict=strict)
    except RepoScopeError:
        if required:
            raise RepoScopeError(
                "test_environment_unavailable", "Repository has no valid server-managed test profile"
            ) from None
        raise
    if not path.exists():
        if required:
            raise RepoScopeError("test_environment_unavailable", "Repository has no valid server-managed test profile")
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise RepoScopeError("test_environment_unavailable", "Test profile is unavailable") from exc


def validate_profile(profile, settings):
    allowed = ALLOWED_FIELDS
    if set(profile) - allowed or not re.fullmatch(r"(?:[^\s]+@)?sha256:[a-f0-9]{64}", profile.get("image", "")):
        raise RepoScopeError(
            "test_environment_unavailable", "Profile requires immutable image digest and supported fields"
        )
    if profile.get("python", "python") not in {"python", "python3", "/usr/local/bin/python"}:
        raise RepoScopeError("test_environment_unavailable", "Unsupported interpreter")
    plugins = profile.get("pytest_plugins", [])
    if (
        not isinstance(plugins, list)
        or len(plugins) > 16
        or any(
            not isinstance(plugin, str)
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", plugin)
            or plugin == "reposcope_pytest"
            for plugin in plugins
        )
    ):
        raise RepoScopeError(
            "test_environment_unavailable", "Plugins must be explicit Python module names in the server profile"
        )
    paths = profile.get("test_paths", ["tests"])
    if (
        not isinstance(paths, list)
        or not paths
        or any(
            not isinstance(p, str)
            or p.startswith("-")
            or PurePosixPath(p).is_absolute()
            or ".." in PurePosixPath(p).parts
            for p in paths
        )
    ):
        raise RepoScopeError("test_environment_unavailable", "Invalid test paths")
    try:
        if (
            not 0 < float(profile.get("timeout", 120)) <= 3600
            or not 0 < float(profile.get("cpus", 1)) <= 16
            or not 16 <= int(profile.get("pids_limit", 128)) <= 4096
            or not 1_000 <= int(profile.get("max_checkout_file_bytes", settings.max_file_bytes)) <= 20_000_000
        ):
            raise ValueError()
        if not re.fullmatch(r"[1-9][0-9]*[mg]", profile.get("memory", "512m")):
            raise ValueError()
    except (ValueError, TypeError):
        raise RepoScopeError("test_environment_unavailable", "Invalid resource limits") from None
    return profile


def load_profile(settings, repo):
    """Load the validated profile required to execute tests."""
    profile = read_profile(settings, repo, required=True, strict=True)
    return validate_profile(profile, settings)


def profile_binding(settings, repo):
    """Profile identity used in authorization scopes; absent profile is allowed."""
    return read_profile(settings, repo, required=False, strict=False)
