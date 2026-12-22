#!/usr/bin/env python3
"""Verify built AX6600 firmware against assert lists, stage release files."""
import glob
import hashlib
import json
import os
import re
import shutil
import sys


def names_from_file(path):
    out = []
    for line in open(path, encoding="utf-8"):
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def manifest_pkgs(paths):
    pkgs = set()
    for p in paths:
        for line in open(p, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name = line.split(" - ", 1)[0].strip()
            if name:
                pkgs.add(name)
    return pkgs


def main():
    target = sys.argv[1]
    expected_image = sys.argv[2]
    zq_commit = os.environ["ZQ_COMMIT"]
    upstream_sha = os.environ["UPSTREAM_SHA"]
    ws = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
    builder = os.path.join(ws, "builder")
    dotconfig = os.path.join(builder, "action_build", ".config")
    fwdir = os.path.join(builder, "firmware")

    errors = []
    warnings = []
    required = names_from_file(os.path.join(ws, "assert", "required.txt"))
    forbidden = names_from_file(os.path.join(ws, "assert", "forbidden.txt"))

    if not os.path.isfile(dotconfig):
        errors.append(f".config not found: {dotconfig}")
        cfg = ""
    else:
        cfg = open(dotconfig, encoding="utf-8", errors="ignore").read()

    for pkg in required:
        if not re.search(rf"^CONFIG_PACKAGE_{re.escape(pkg)}=y$", cfg, re.M):
            errors.append(f".config missing required CONFIG_PACKAGE_{pkg}=y")
    for pkg in forbidden:
        if re.search(rf"^CONFIG_PACKAGE_{re.escape(pkg)}=[ym]$", cfg, re.M):
            errors.append(f".config still selects forbidden CONFIG_PACKAGE_{pkg}")

    manifests = sorted(glob.glob(os.path.join(fwdir, "*.manifest")))
    if not manifests:
        manifests = sorted(
            glob.glob(os.path.join(builder, "action_build", "bin", "targets", "**", "*.manifest"), recursive=True)
        )
    if not manifests:
        errors.append("no .manifest produced")
        pkgs = set()
    else:
        pkgs = manifest_pkgs(manifests)

    for pkg in required:
        if pkg not in pkgs:
            errors.append(f"manifest missing required package: {pkg}")
    for pkg in forbidden:
        if pkg in pkgs:
            errors.append(f"manifest contains forbidden package: {pkg}")
    if "dnsmasq" in pkgs and "dnsmasq-full" not in pkgs:
        errors.append("manifest has dnsmasq but not dnsmasq-full")
    if "dnsmasq" in pkgs:
        warnings.append("manifest also contains plain 'dnsmasq'")

    img_src = os.path.join(fwdir, expected_image)
    if not os.path.isfile(img_src):
        cand = glob.glob(os.path.join(fwdir, "*jdcloud_re-cs-02*squashfs-sysupgrade.bin"))
        errors.append(f"expected image not found: {expected_image}; candidates={cand}")
        img_src = None

    art = os.path.join(ws, "artifacts", target)
    os.makedirs(art, exist_ok=True)
    for old in glob.glob(os.path.join(art, "*")):
        try:
            os.remove(old)
        except OSError:
            pass

    sums = []
    if img_src:
        shutil.copy2(img_src, os.path.join(art, expected_image))
    for m in manifests:
        base = os.path.basename(m)
        if base == "Packages.manifest":
            continue
        shutil.copy2(m, os.path.join(art, base))
    for f in sorted(os.listdir(art)):
        fp = os.path.join(art, f)
        if not os.path.isfile(fp):
            continue
        h = hashlib.sha256(open(fp, "rb").read()).hexdigest()
        sums.append(f"{h}  {f}")
    if not sums:
        errors.append("no artifact files staged")
    else:
        with open(os.path.join(art, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(sums) + "\n")

    meta = f"target={target}\nupstream={upstream_sha}\nzq={zq_commit}\nimage={expected_image}\n"
    with open(os.path.join(art, "meta.env"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(meta)

    print(f"=== verify {target} ===")
    print(f".config: {dotconfig} ({len(cfg)} bytes)")
    print(f"manifests: {manifests}")
    print(f"manifest packages: {len(pkgs)}")
    print(f"image: {expected_image} exists={bool(img_src)}")
    for w in warnings:
        print("WARN:", w)
    if errors:
        for e in errors:
            print("ERROR:", e)
        sys.exit(1)
    print("ALL ASSERTIONS PASSED")
    print("required present:", ", ".join(required))
    print("forbidden absent:", ", ".join(forbidden))


if __name__ == "__main__":
    main()
