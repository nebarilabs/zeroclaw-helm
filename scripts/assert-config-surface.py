#!/usr/bin/env python3
"""scripts/assert-config-surface.py - grade what this chart emits into config.toml.

Why this exists: ZeroClaw loads keys it does not know. An unknown table is salvaged to
defaults and an unknown leaf is dropped, so a template can ship a dead key while the
HelmRelease reconciles Healthy and every other stage stays green - kustomize renders the
TOML as an opaque string, kubeconform validates the HelmRelease AROUND it, and Helm never
parses the document at all. Nothing in the pipeline looks inside the ConfigMap, which is
how a chart accumulates levers the binary has never had.

The oracle is the binary, not the docs: the running build publishes its whole-config JSON
Schema (OPTIONS /api/config on the gateway) and answers OPTIONS /api/config/prop?path= with
200 for a declared path and 404 for one it does not have. The facts asserted below were read
off that oracle at stimulus01 on 2026-12-25 (build zeroclaw 0.9.0, commit 6c78ba5, schema
ETag 55466f20fbbcd352), not recalled from upstream prose.

exit: 0 surface as expected | 1 a retired spelling is still emitted, or a declared successor
is missing | 2 could not read the rendered document
"""
import sys
import tomllib


def refuse(msg):
    print("REFUSE " + msg)
    raise SystemExit(2)


def extract_toml(raw):
    """Pull the ConfigMap's config.toml block out of a rendered Helm bundle."""
    lines = raw.split("\n")
    start = None
    for i, line in enumerate(lines):
        if line.strip() == "config.toml: |":
            start = i
            break
    if start is None:
        refuse("the rendered bundle carries no config.toml block - the ConfigMap template "
               "did not render, so the surface below would be graded against nothing")
    indent = len(lines[start]) - len(lines[start].lstrip())
    body = []
    for line in lines[start + 1:]:
        if line.strip() == "":
            body.append("")
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line[indent + 2:])
    return "\n".join(body)


def leaves(node, prefix=""):
    out = set()
    for key, val in node.items():
        path = key if not prefix else prefix + "." + key
        if isinstance(val, dict):
            out.add(path)
            out |= leaves(val, path)
        else:
            out.add(path)
    return out


# Retired spellings: each was measured absent from the running build's schema, and each was
# loaded silently, so keeping any of them is a lever that does nothing behind a Healthy HR.
# At the 0.9.x line several of these stop being silent: the loader refuses some shapes at
# load (an unknown [web_search] search_provider fails validation, upstream #13137;
# runtime_profiles.<p>.eval.enabled = true is refused, #13113; the gemini_cli provider
# prevents startup, #12676), so a retired spelling here is a crash loop, not a no-op -
# which is why this assertion runs BEFORE the networked stages and before an image hop.
RETIRED = [
    "default_provider",
    "default_temperature",
    "identity",
    "observability.runtime_trace_mode",
    "observability.runtime_trace_path",
    "observability.runtime_trace_max_entries",
]

# Declared successors that must be reachable in the default render. Only keys the template
# emits unconditionally are listed; gated ones (guild_ids, max_tokens, native_tools) are
# asserted where their fixture enables them.
REQUIRED = [
    "schema_version",
    "observability.log_persistence",
]


def main(label, raw):
    doc = tomllib.loads(extract_toml(raw))
    got = leaves(doc)
    bad = sorted(k for k in RETIRED if any(g == k or g.startswith(k + ".") for g in got))
    miss = sorted(k for k in REQUIRED if not any(g == k or g.startswith(k + ".") for g in got))
    print("%s: %d leaf paths graded" % (label, len(got)))
    rc = 0
    if bad:
        print("FAIL %s still emits a retired spelling: %s" % (label, ", ".join(bad)))
        rc = 1
    if miss:
        print("FAIL %s lost a declared successor: %s" % (label, ", ".join(miss)))
        rc = 1
    return rc


if __name__ == "__main__":
    if len(sys.argv) != 2:
        refuse("expected exactly one label argument - the fixture being graded has to be named, "
               "or a silent pass cannot be told from an ungraded run")
    try:
        raise SystemExit(main(sys.argv[1], sys.stdin.read()))
    except tomllib.TOMLDecodeError as exc:
        refuse("the emitted config.toml does not parse (%s) - a malformed document is worse than "
               "a dead key and must not read green" % exc)
