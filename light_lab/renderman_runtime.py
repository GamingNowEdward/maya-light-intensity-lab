"""Runtime helpers executed inside isolated RenderMan/Maya render processes.

RenderMan for Maya's batch path does not forward its ``rfmRenderThreads``
preference to the renderer command, so the adapter installs this small hook
through the scene's pre-render MEL script.  The hook appends
``-numThreads <limit>`` to RenderMan ``render`` commands in the isolated
Render.exe process only; it never writes user preferences.
"""

from __future__ import annotations

import re

# Log lines emitted by RenderMan after the render command has started.
THREAD_COUNT_PATTERN = r"Rendering with [^\r\n]*?(\d+)\s+render threads"
COMMAND_MARKER_PREFIX = "LIGHT_LAB_RMAN_THREAD_LIMIT_COMMAND="
INSTALL_MARKER_PREFIX = "LIGHT_LAB_RMAN_THREAD_LIMIT_INSTALLED="


def validate_thread_limit(limit):
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("RenderMan thread limit must be a positive integer, got %r" % (limit,))
    return limit


def install_thread_limit(limit=20):
    """Limit RenderMan render commands in the current isolated process only.

    ``rfm2.render.rman_cmd`` executes MEL ``rman <command>`` for every render.
    Wrapping it once and appending ``-numThreads`` keeps the limit active for
    the whole isolated scene/process without touching user optionVars.
    """
    limit = validate_thread_limit(int(limit))
    try:
        import rfm2.render as rr
    except Exception as exc:  # pragma: no cover - Maya-only path
        raise RuntimeError("RenderMan for Maya runtime is unavailable: %s" % exc) from exc
    original = getattr(rr, "_light_lab_original_rman_cmd", None) or rr.rman_cmd
    if getattr(rr, "_light_lab_thread_limit", None) == limit and \
            rr.rman_cmd is getattr(rr, "_light_lab_patched_rman_cmd", None):
        return limit

    def _patched_rman_cmd(val, _original=original, _limit=limit):
        command = val
        if isinstance(command, str) and command.lstrip().startswith("render") \
                and "-numThreads" not in command and " -t" not in command:
            command = command + " -numThreads %d" % _limit
            print("%s%d %s" % (COMMAND_MARKER_PREFIX, _limit, command))
        return _original(command)

    rr._light_lab_original_rman_cmd = original
    rr._light_lab_patched_rman_cmd = _patched_rman_cmd
    rr._light_lab_thread_limit = limit
    rr.rman_cmd = _patched_rman_cmd
    print("%s%d" % (INSTALL_MARKER_PREFIX, limit))
    return limit


def parse_thread_evidence(text, limit):
    """Check RenderMan render-thread evidence from a captured render log."""
    validate_thread_limit(limit)
    counts = []
    if text:
        counts = [int(match.group(1)) for match in re.finditer(THREAD_COUNT_PATTERN, text)]
    marker = None
    marker_match = None
    if text:
        marker_match = re.search(
            r"%s(\d+)" % re.escape(COMMAND_MARKER_PREFIX), text)
        if marker_match:
            marker = int(marker_match.group(1))
    installed = None
    installed_match = None
    if text:
        installed_match = re.search(
            r"%s(\d+)" % re.escape(INSTALL_MARKER_PREFIX), text)
        if installed_match:
            installed = int(installed_match.group(1))
    ok = bool(counts) and all(count <= limit for count in counts)
    if marker is not None and marker > limit:
        ok = False
    if installed is not None and installed > limit:
        ok = False
    if not counts:
        reason = "no RenderMan render-thread line found in log"
    elif any(count > limit for count in counts):
        reason = "observed RenderMan render threads %r exceed limit %d" % (counts, limit)
    else:
        reason = None
    return {
        "limit": limit,
        "observed_render_threads": counts,
        "requested_num_threads_marker": marker,
        "installed_limit_marker": installed,
        "ok": ok,
        "reason": reason,
    }
