"""Helpers for appending renderer-specific data to shared curated JSON files.

The shared files under ``data/`` contain the historical Arnold/Redshift/V-Ray
records.  Renderer-specific extensions (for example RenderMan) live in
namespaced sections so regenerating one renderer never overwrites another
renderer's data.  All helpers preserve every unrelated top-level key and every
existing value unless the caller explicitly targets that renderer namespace.
"""

from __future__ import annotations

import json
import os


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def read_json_or_none(path):
    if not os.path.isfile(path):
        return None
    return read_json(path)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
    os.replace(tmp, path)


def merge_namespace(path, container, name, payload, extra_top=None):
    """Store ``payload`` at ``doc[container][name]`` preserving all else.

    Missing parent file is created with an empty object.  If the parent file is
    a non-object (for example a case list), raise ValueError rather than
    clobbering it.
    """
    doc = read_json_or_none(path)
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise ValueError("cannot append namespace to non-object JSON: %s" % path)
    if container:
        section = doc.get(container)
        if section is None:
            section = {}
        if not isinstance(section, dict):
            raise ValueError("cannot append namespace to %r in %s" % (container, path))
        section[name] = payload
        doc[container] = section
    else:
        doc[name] = payload
    if extra_top:
        for key, value in extra_top.items():
            if key not in doc:
                doc[key] = value
    write_json(path, doc)
    return doc


def merge_case_list(path, generated_cases, managed_renderers=None):
    """Merge case lists by renderer, preserving other renderers' existing cases.

    ``managed_renderers`` identifies which renderer entries are being
    regenerated; all other renderer cases already in the file are kept in their
    original order after the generated entries.  This keeps legacy-only
    generators from deleting RenderMan cases and vice versa.
    """
    existing = read_json_or_none(path)
    if existing is None:
        existing = []
    if not isinstance(existing, list):
        raise ValueError("case file must contain a list: %s" % path)
    if managed_renderers is None:
        managed_renderers = {
            case.get("renderer") for case in generated_cases if isinstance(case, dict)
        }
    managed_renderers = set(managed_renderers)
    preserved = [
        case for case in existing
        if isinstance(case, dict) and case.get("renderer") not in managed_renderers
    ]
    write_json(path, preserved + list(generated_cases))
    return preserved + list(generated_cases)
