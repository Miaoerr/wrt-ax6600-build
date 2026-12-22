#!/usr/bin/env python3
"""Decide whether/what to build for Miaoerr/wrt-ax6600-build.

Manual (workflow_dispatch): build the requested target(s) unconditionally.
Schedule: per target, compare upstream HEAD and ZqinKing builder to the last
successful release (markers upstream=<sha>, zq=<sha> in the release body).

Policy (AX6600 variants):
  - upstream changed AND (days since last successful build >= 2 OR critical path touched)
  - OR ZqinKing builder changed on build-relevant paths since builder.json pin
"""
import json
import os
import re
import subprocess
import sys
import datetime

DAYS_THRESHOLD = 2
CRITICAL_RE = re.compile(
    r"(^|/)("
    r"include/kernel|target/linux/qualcommax/|target/linux/generic/|package/kernel/|"
    r"package/base-files/|package/network/services/dnsmasq/|"
    r"package/network/config/firewall/|package/system/fstools/|"
    r"package/utils/fstools/|package/boot/uboot|feeds\.conf"
    r")"
)
BUILDER_PREFIXES = (
    "wrt_core/modules/",
    "wrt_core/patches/",
    "wrt_core/files/",
    "wrt_core/ci/",
    "wrt_core/assets/",
    "wrt_core/deconfig/common/",
)
BUILDER_FILES = ("build.sh", "wrt_core/update.sh", "wrt_core/build_container.sh")


def gh(*args):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {r.stderr.strip()[:400]}")
    return r.stdout.strip()


def gh_json(*args):
    out = gh(*args)
    return json.loads(out) if out else None


def latest_release_state(repo, target):
    releases = gh_json("api", f"repos/{repo}/releases?per_page=100") or []
    for rel in releases:
        if rel.get("draft"):
            continue
        tag = rel.get("tag_name", "")
        if not tag.startswith(f"ax6600-{target}-"):
            continue
        body = rel.get("body") or ""
        up = re.search(r"^upstream=([0-9a-f]{40})\s*$", body, re.M)
        zq = re.search(r"^zq=([0-9a-f]{40})\s*$", body, re.M)
        if up and zq:
            return {
                "tag": tag,
                "upstream": up.group(1),
                "zq": zq.group(1),
                "published_at": rel.get("published_at") or rel.get("created_at"),
            }
    return None


def parse_iso(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


def compare(repo, base, head):
    """Return (commits_count, files) or raise."""
    d = gh_json("api", f"repos/{repo}/compare/{base}...{head}")
    commits = d.get("commits", [])
    files = [f.get("filename", "") for f in d.get("files", [])]
    return len(commits), files


def builder_relevant(files):
    out = []
    for f in files:
        if f in BUILDER_FILES or f.startswith(BUILDER_PREFIXES):
            out.append(f)
    return out


def write_outputs(should, targets, upstreams, zq_commit):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
        fh.write(f"should={'true' if should else 'false'}\n")
        fh.write(f"matrix={json.dumps(targets)}\n")
        fh.write(f"upstreams={json.dumps(upstreams)}\n")
        fh.write(f"zq_commit={zq_commit}\n")


def main():
    cfg = json.load(open("builder.json", encoding="utf-8"))
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    zq_pin = cfg["zq_commit"]
    zq_repo = cfg["zq_repo"]
    all_targets = list(cfg["targets"].keys())

    summary = []
    upstreams = {}

    if event == "workflow_dispatch":
        want = (os.environ.get("INPUT_TARGET") or "both").strip()
        targets = all_targets if want in ("", "both") else [want]
        targets = [t for t in targets if t in cfg["targets"]]
        zq_commit = zq_pin
        for t in targets:
            m = cfg["targets"][t]
            upstreams[t] = gh("api", f"repos/{m['upstream_repo']}/commits/{m['upstream_branch']}", "--jq", ".sha")
        summary.append(f"### Manual build: {', '.join(targets)} (zq={zq_commit[:10]})")
        for t in targets:
            summary.append(f"- {t}: upstream={upstreams[t]}")
        print("\n".join(summary))
        write_outputs(bool(targets), targets, upstreams, zq_commit)
        return

    # ---- scheduled decision ----
    try:
        zq_main = gh("api", f"repos/{zq_repo}/commits/main", "--jq", ".sha")
    except Exception as e:
        zq_main = zq_pin
        summary.append(f"- WARN: cannot read {zq_repo} main: {e}")

    builder_changed = False
    builder_files = []
    builder_note = ""
    if zq_main != zq_pin:
        try:
            n, files = compare(zq_repo, zq_pin, zq_main)
            builder_files = builder_relevant(files)
            builder_changed = bool(builder_files)
            builder_note = f"builder {zq_pin[:10]}..{zq_main[:10]} changes={n} relevant={builder_files[:8]}"
        except Exception as e:
            builder_changed = True
            builder_note = f"builder compare failed ({e}); treat as changed"
    summary.append(f"### Scheduled check {datetime.datetime.now(datetime.timezone.utc).isoformat()}")
    summary.append(f"- builder pin={zq_pin} main={zq_main} changed={builder_changed} {builder_note}")

    zq_use = zq_main if builder_changed else zq_pin
    targets = []
    now = datetime.datetime.now(datetime.timezone.utc)

    for t in all_targets:
        m = cfg["targets"][t]
        try:
            head = gh("api", f"repos/{m['upstream_repo']}/commits/{m['upstream_branch']}", "--jq", ".sha")
        except Exception as e:
            summary.append(f"- {t}: upstream read failed: {e}; skip")
            continue
        st = None
        try:
            st = latest_release_state(repo, t)
        except Exception as e:
            summary.append(f"- {t}: release-state read failed: {e}; skip")
            continue
        reasons = []
        if st is None:
            reasons.append("no previous release state")
        else:
            if head != st["upstream"]:
                days = (now - parse_iso(st["published_at"])).total_seconds() / 86400.0
                try:
                    n, files = compare(m["upstream_repo"], st["upstream"], head)
                    crit = [f for f in files if CRITICAL_RE.search(f)]
                except Exception as e:
                    n, crit = -1, [f"compare failed: {e}"]
                summary.append(
                    f"- {t}: upstream {st['upstream'][:10]} -> {head[:10]} commits={n} "
                    f"days_since_release={days:.2f} critical={crit[:6]}"
                )
                if days >= DAYS_THRESHOLD:
                    reasons.append(f"upstream changed and {days:.1f}d >= {DAYS_THRESHOLD}d")
                if crit:
                    reasons.append("critical path changed: " + ",".join(crit[:4]))
            else:
                summary.append(f"- {t}: upstream unchanged ({head[:10]})")
            if zq_main != st["zq"] and builder_changed:
                reasons.append("builder updated")
        if reasons:
            targets.append(t)
            upstreams[t] = head
            summary.append(f"- {t}: BUILD ({'; '.join(reasons)})")
        else:
            summary.append(f"- {t}: skip")

    print("\n".join(summary))
    sp = os.environ.get("GITHUB_STEP_SUMMARY")
    if sp:
        with open(sp, "a", encoding="utf-8") as fh:
            fh.write("\n".join(summary) + "\n")
    write_outputs(bool(targets), targets, upstreams, zq_use)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"GATE ERROR: {e}", file=sys.stderr)
        sys.exit(1)
