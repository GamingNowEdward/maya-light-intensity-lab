"""Versioned Windows Maya/Arnold tool resolution and Maya version verification.

Tools are resolved strictly for the requested target year (2024 or 2027) from
standard Windows installation locations; explicit CLI overrides take
precedence and no cross-version fallback is attempted.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import tempfile

SUPPORTED_MAYA_VERSIONS = ("2024", "2027")
DEFAULT_MAYA_VERSION = "2024"
WINDOWS_PROGRAM_FILES = r"C:\Program Files"

_VERSION_YEAR_RE = re.compile(r"^\s*(\d{4})")
_MAYA_VERSION_OUTPUT_RE = re.compile(r"^LIGHT_LAB_MAYA_VERSION=(.+)$", re.M)
_MAYA_API_VERSION_OUTPUT_RE = re.compile(r"^LIGHT_LAB_MAYA_API_VERSION=(\d+)$", re.M)

_PROBE_SCRIPT = (
    "import maya.standalone\n"
    "maya.standalone.initialize(name='python')\n"
    "import maya.cmds as cmds\n"
    "print('LIGHT_LAB_MAYA_VERSION=%s' % cmds.about(version=True))\n"
    "print('LIGHT_LAB_MAYA_API_VERSION=%s' % cmds.about(apiVersion=True))\n"
    "maya.standalone.uninitialize()\n"
)

_TOOL_ARGS = {
    "mayapy": "--mayapy",
    "render_exe": "--render-exe",
    "maya_env": "--maya-env",
    "oiio": "--oiio",
}


class MayaToolError(RuntimeError):
    """Raised when Maya tooling is missing, cannot start, or mismatches the target."""


def validate_maya_version(version):
    value = str(version) if version is not None else ""
    if value not in SUPPORTED_MAYA_VERSIONS:
        raise ValueError(
            "unsupported Maya version %r (expected one of %s)"
            % (version, ", ".join(SUPPORTED_MAYA_VERSIONS)))
    return value


def default_mayapy_path(version=DEFAULT_MAYA_VERSION):
    version = validate_maya_version(version)
    return os.path.join(
        WINDOWS_PROGRAM_FILES, "Autodesk", "Maya%s" % version, "bin", "mayapy.exe")


def default_render_exe_path(version=DEFAULT_MAYA_VERSION):
    version = validate_maya_version(version)
    return os.path.join(
        WINDOWS_PROGRAM_FILES, "Autodesk", "Maya%s" % version, "bin", "Render.exe")


def default_maya_env_path(version=DEFAULT_MAYA_VERSION):
    version = validate_maya_version(version)
    return os.path.join(
        os.path.expanduser("~"), "Documents", "maya", version, "Maya.env")


def default_oiio_path(version=DEFAULT_MAYA_VERSION):
    version = validate_maya_version(version)
    return os.path.join(
        WINDOWS_PROGRAM_FILES, "Autodesk", "Arnold", "maya%s" % version, "bin", "oiiotool.exe")


def default_tool_paths(version=DEFAULT_MAYA_VERSION):
    version = validate_maya_version(version)
    return {
        "mayapy": default_mayapy_path(version),
        "render_exe": default_render_exe_path(version),
        "maya_env": default_maya_env_path(version),
        "oiio": default_oiio_path(version),
    }


def normalize_override(value, key):
    """Normalize an explicit tool-path override (None stays None)."""
    if value is None:
        return None
    if key not in _TOOL_ARGS:
        raise ValueError("unknown tool override: %r" % key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("%s override must not be empty" % _TOOL_ARGS[key])
    return os.path.abspath(os.path.expanduser(value.strip()))


def resolve_toolchain(maya_version=DEFAULT_MAYA_VERSION, mayapy=None, render_exe=None,
                      maya_env=None, oiio=None):
    """Resolve version-targeted tool paths with precedence for explicit overrides."""
    version = validate_maya_version(maya_version)
    defaults = default_tool_paths(version)
    overrides = {
        "mayapy": mayapy,
        "render_exe": render_exe,
        "maya_env": maya_env,
        "oiio": oiio,
    }
    toolchain = {
        "maya_version": version,
        "sources": {},
        "explicit_maya_env": False,
    }
    for key, value in overrides.items():
        if value is not None:
            toolchain[key] = normalize_override(value, key)
            toolchain["sources"][key] = "override"
            if key == "maya_env":
                toolchain["explicit_maya_env"] = True
        else:
            toolchain[key] = defaults[key]
            toolchain["sources"][key] = "version-default"
    return toolchain


def missing_tool_paths(toolchain, require_maya_env=False):
    """Return (label, path) pairs for required tools that do not exist."""
    checks = (
        ("mayapy", "mayapy"),
        ("Render.exe", "render_exe"),
        ("oiiotool", "oiio"),
    )
    missing = []
    for label, key in checks:
        path = toolchain.get(key)
        if not path or not os.path.isfile(path):
            missing.append((label, path))
    if require_maya_env:
        path = toolchain.get("maya_env")
        if not path or not os.path.isfile(path):
            missing.append(("Maya.env", path))
    return missing


def version_year(value):
    if value is None:
        return None
    match = _VERSION_YEAR_RE.match(str(value))
    return match.group(1) if match else None


def ensure_maya_version(target_version, actual_version, source=None):
    target = validate_maya_version(target_version)
    year = version_year(actual_version)
    if year != target:
        where = " (%s)" % source if source else ""
        raise MayaToolError(
            "Maya version mismatch: requested %s, actual %r%s"
            % (target, actual_version, where))
    return str(actual_version)


def probe_maya_version(mayapy, timeout=120.0):
    """Start mayapy in an isolated temporary profile and query its Maya version."""
    if not isinstance(mayapy, str) or not os.path.isfile(mayapy):
        raise MayaToolError("mayapy missing: %s" % mayapy)
    probe_dir = tempfile.mkdtemp(prefix="light-lab-maya-probe-")
    env = dict(os.environ)
    env["MAYA_APP_DIR"] = probe_dir
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = probe_dir
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        try:
            proc = subprocess.run(
                [mayapy, "-B", "-c", _PROBE_SCRIPT],
                cwd=probe_dir, env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise MayaToolError(
                "Maya version probe timed out for %s after %ss" % (mayapy, timeout)) from exc
        except OSError as exc:
            raise MayaToolError(
                "Maya version probe failed to start for %s: %s" % (mayapy, exc)) from exc
        text = (proc.stdout or "") + (proc.stderr or "")
        match = _MAYA_VERSION_OUTPUT_RE.search(text)
        if proc.returncode != 0 or not match:
            details = text.strip()[-800:]
            raise MayaToolError(
                "Maya version probe failed for %s (rc=%r): %s"
                % (mayapy, proc.returncode, details or "no version output"))
        api_match = _MAYA_API_VERSION_OUTPUT_RE.search(text)
        return {
            "version": match.group(1).strip(),
            "api_version": api_match.group(1) if api_match else None,
            "mayapy": mayapy,
            "returncode": proc.returncode,
        }
    finally:
        shutil.rmtree(probe_dir, ignore_errors=True)


def probe_verified_version(toolchain, timeout=120.0):
    match = probe_maya_version(toolchain["mayapy"], timeout=timeout)
    ensure_maya_version(
        toolchain["maya_version"], match.get("version"),
        source="probe of %s" % toolchain["mayapy"])
    return match


def verify_build_report_version(build_report, target_version, renderer=None):
    environment = build_report.get("environment") if isinstance(build_report, dict) else None
    actual = environment.get("maya_version") if isinstance(environment, dict) else None
    if actual is None:
        label = renderer or "scene"
        raise MayaToolError("build report missing Maya version for %s" % label)
    source = "build report" + (" of %s" % renderer if renderer else "")
    return ensure_maya_version(target_version, actual, source=source)


def prepare_profile_dir(app_dir, maya_version, maya_env=None):
    """Create the isolated <app_dir>/<maya_version> profile and copy Maya.env if present."""
    version = validate_maya_version(maya_version)
    version_dir = os.path.join(app_dir, version)
    os.makedirs(version_dir, exist_ok=True)
    target = os.path.join(version_dir, "Maya.env")
    info = {
        "app_dir": app_dir,
        "maya_version": version,
        "version_dir": version_dir,
        "maya_env_source": maya_env,
        "maya_env_target": target,
        "maya_env_copied": False,
    }
    if maya_env and os.path.isfile(maya_env):
        shutil.copyfile(maya_env, target)
        info["maya_env_copied"] = True
    return info


def manifest_environment(toolchain, probe_info):
    """Manifest fields recording requested/actual Maya versions and resolved tools."""
    return {
        "maya_version": toolchain["maya_version"],
        "maya_version_actual": probe_info.get("version"),
        "maya_api_version_actual": probe_info.get("api_version"),
        "tools": {
            "mayapy": toolchain["mayapy"],
            "render_exe": toolchain["render_exe"],
            "maya_env": toolchain["maya_env"],
            "oiio": toolchain["oiio"],
            "sources": dict(toolchain["sources"]),
        },
    }


class _MayaVersionAction(argparse.Action):
    """Store --maya-version and record that the user supplied it explicitly."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, self.dest + "_explicit", True)


def add_tool_arguments(parser):
    parser.add_argument(
        "--maya-version", choices=SUPPORTED_MAYA_VERSIONS, default=DEFAULT_MAYA_VERSION,
        action=_MayaVersionAction,
        help="Target Maya version (default: %(default)s); Windows tools are resolved for this version only")
    parser.add_argument(
        "--mayapy", default=None,
        help="Explicit mayapy.exe override (default: version-resolved Maya install)")
    parser.add_argument(
        "--render-exe", default=None,
        help="Explicit Render.exe override (default: version-resolved Maya install)")
    parser.add_argument(
        "--maya-env", default=None,
        help="Explicit Maya.env override (default: Documents/maya/<version>/Maya.env)")
    parser.add_argument(
        "--oiio", default=None,
        help="Explicit oiiotool.exe override (default: Arnold maya<version>/bin/oiiotool.exe)")
    parser.set_defaults(maya_version_explicit=False)
    return parser
