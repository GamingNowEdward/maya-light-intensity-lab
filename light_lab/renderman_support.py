"""Small environment/thread helpers shared by RenderMan and generic runners."""

from __future__ import annotations

import datetime
import glob
import os
import re
import subprocess
import time

from . import renderman_runtime

MAX_RENDER_THREADS = 20


def renderer_plugin_config(renderer_cfg):
    plugin = renderer_cfg.get("plugin", {}) if isinstance(renderer_cfg, dict) else {}
    return plugin if isinstance(plugin, dict) else {}


def find_renderer_description_path(renderer_cfg):
    """Locate the third-party renderer description directory from install roots."""
    plugin = renderer_plugin_config(renderer_cfg)
    if not plugin.get("renderer_description_env"):
        return None
    roots = []
    rmantree = os.environ.get("RMANTREE")
    if rmantree:
        roots.append(rmantree)
    program_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
    roots.extend(sorted(glob.glob(os.path.join(program_files, "Pixar", "RenderManProServer-*"))))
    seen = set()
    for root in roots:
        root = os.path.abspath(root)
        if root in seen:
            continue
        seen.add(root)
        parent = os.path.dirname(root)
        candidates = []
        # Match the RenderManForMaya sibling of the installed server version first.
        base = os.path.basename(root)
        match = re.search(r"RenderManProServer-(.+)$", base)
        if match:
            candidates.append(os.path.join(parent, "RenderManForMaya-%s" % match.group(1)))
        candidates.extend(sorted(glob.glob(os.path.join(parent, "RenderManForMaya-*"))))
        for candidate in candidates:
            etc = os.path.join(candidate, "etc")
            if os.path.isfile(os.path.join(etc, "rendermanRenderer.xml")):
                return etc
    return None


def extend_path_list(existing, addition):
    parts = [part for part in (existing or "").split(os.pathsep) if part]
    normalized = {os.path.normcase(os.path.abspath(part)) for part in parts}
    key = os.path.normcase(os.path.abspath(addition))
    if key not in normalized:
        parts.append(addition)
    return os.pathsep.join(parts)


def renderer_process_environment(renderer_cfg, env):
    """Return a copy of env with renderer-declared environment variables added."""
    out = dict(env)
    plugin = renderer_plugin_config(renderer_cfg)
    env_name = plugin.get("renderer_description_env")
    if env_name:
        desc_path = find_renderer_description_path(renderer_cfg)
        if desc_path:
            out[env_name] = extend_path_list(out.get(env_name), desc_path)
    return out


def thread_guard_config(renderer_cfg):
    settings = renderer_cfg.get("renderer_settings", {}) if isinstance(renderer_cfg, dict) else {}
    limit = settings.get("thread_limit")
    if limit is None:
        return None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("renderer thread_limit must be a positive integer, got %r" % (limit,))
    if limit > MAX_RENDER_THREADS:
        raise ValueError(
            "renderer thread_limit %d exceeds the repository CPU render limit %d"
            % (limit, MAX_RENDER_THREADS))
    pattern = settings.get("thread_count_log_regex") or renderman_runtime.THREAD_COUNT_PATTERN
    return {"limit": limit, "regex": pattern}


def parse_thread_log_text(text, guard):
    """Validate thread evidence in a render log against a renderer guard."""
    if guard is None:
        return {"limit": None, "observed": [], "ok": True, "reason": None}
    limit = guard["limit"]
    counts = []
    if text:
        counts = [int(match.group(1)) for match in re.finditer(guard["regex"], text)]
    evidence = renderman_runtime.parse_thread_evidence(text, limit)
    ok = bool(counts) and all(count <= limit for count in counts)
    if counts:
        reason = None if ok else "observed render threads %r exceed limit %d" % (counts, limit)
    else:
        reason = "no render-thread line matching %r found in log" % guard["regex"]
    return {
        "limit": limit,
        "observed": counts,
        "ok": ok,
        "reason": reason,
        "marker": evidence.get("requested_num_threads_marker"),
        "installed": evidence.get("installed_limit_marker"),
    }


def validate_renderer_thread_log(log_path, guard):
    text = ""
    if log_path and os.path.isfile(log_path):
        with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    return parse_thread_log_text(text, guard)


def _kill_process_tree(pid):
    try:
        subprocess.run(
            ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
            capture_output=True, text=True, timeout=30)
    except Exception:
        try:
            os.kill(pid, 9)
        except Exception:
            pass


def run_process_guarded(cmd, cwd, env, log_path, timeout, guard):
    """Run a render process while monitoring the log for its CPU thread limit.

    A Monitor thread watches the growing log; if a render-thread line exceeds
    the configured limit, the process tree is terminated immediately.  After
    exit the full log is validated again and its evidence is returned.
    """
    if guard is None:
        raise ValueError("run_process_guarded requires a thread guard")
    limit = guard["limit"]
    pattern = re.compile(guard["regex"])
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    started_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    started = time.perf_counter()
    violation = None
    timed_out = False
    spawn_error = None
    returncode = None
    with open(log_path, "w", encoding="utf-8", errors="replace") as log_handle:
        log_handle.write("COMMAND: %r\nCWD: %s\nSTARTED_UTC: %s\n\n" % (cmd, cwd, started_utc))
        log_handle.flush()
        try:
            proc = subprocess.Popen(
                cmd, cwd=cwd, env=env, stdout=log_handle, stderr=subprocess.STDOUT)
        except Exception as exc:
            spawn_error = repr(exc)
            proc = None
        if proc is not None:
            while True:
                code = proc.poll()
                if code is not None:
                    returncode = code
                    break
                elapsed = time.perf_counter() - started
                if elapsed > timeout:
                    timed_out = True
                    _kill_process_tree(proc.pid)
                    try:
                        proc.wait(timeout=10)
                    except Exception:
                        pass
                    returncode = None
                    break
                try:
                    with open(log_path, "r", encoding="utf-8", errors="replace") as reader:
                        text = reader.read()
                    counts = [int(m.group(1)) for m in pattern.finditer(text)]
                    if counts and any(count > limit for count in counts):
                        violation = (
                            "RenderMan observed %r render threads, exceeding limit %d; "
                            "terminating render process" % (counts, limit))
                        _kill_process_tree(proc.pid)
                        try:
                            proc.wait(timeout=10)
                        except Exception:
                            pass
                        returncode = proc.poll()
                        break
                except OSError:
                    pass
                time.sleep(0.25)
    elapsed = time.perf_counter() - started
    finished_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(log_path, "a", encoding="utf-8", errors="replace") as log_handle:
        log_handle.write(
            "\n\nFINISHED_UTC: %s ELAPSED_SEC: %.3f RC: %r TIMED_OUT: %s SPAWN_ERROR: %r\n"
            % (finished_utc, elapsed, returncode, timed_out, spawn_error))
        if violation:
            log_handle.write("THREAD_LIMIT_VIOLATION: %s\n" % violation)
    evidence = validate_renderer_thread_log(log_path, guard)
    if violation:
        evidence["ok"] = False
        evidence["reason"] = violation
    return {
        "command": cmd, "cwd": cwd, "log_path": log_path, "returncode": returncode,
        "timed_out": timed_out, "spawn_error": spawn_error,
        "elapsed_sec": round(elapsed, 3), "thread_guard": evidence,
        "thread_limit_violation": violation,
    }
