# wrt-ax6600-build

Personal, minimal build repo for **JDCloud RE-CS-02 (AX6600 雅典娜)** on the
`ZqinKing/wrt_release` builder (thin repo + pinned builder = "A2").

Everything under `config/` is layered on top of a pinned ZqinKing builder
checkout at build time; ZqinKing's own device/package config changes never
reach our firmware automatically. Upstream (LiBwrt / VIKINGYFY) is tracked by
the scheduled gate.

## Targets

| target | upstream (tracked) | fragments | artifact |
|---|---|---|---|
| `libwrt` | `LiBwrt/openwrt-6.x` `25.12-nss` | `nss,usb,emmc,docker_deps,ours` | `libwrt-qualcommax-ipq60xx-jdcloud_re-cs-02-squashfs-sysupgrade.bin` |
| `immwrt` | `VIKINGYFY/immortalwrt` `owrt` | `nssppe,usb,emmc,docker_deps,ours` | `immortalwrt-qualcommax-ipq60xx-jdcloud_re-cs-02-squashfs-sysupgrade.bin` |

Only the `jdcloud_re-cs-02` (AX6600) profile is built.

## What we change vs builder defaults

- `CONFIG_FRAGMENTS`: drop `proxy` (that file only selects `luci-app-passwall`), append `ours`.
- `ours.config`: add `luci-app-openclash` (+ its dependencies `dnsmasq-full`,
  `ruby`, `ruby-yaml`, `bash`, `curl`, `ip-full`, `unzip`, `luci-compat`,
  `luci-lua-runtime`, `kmod-tun`, `kmod-nft-tproxy`, `kmod-inet-diag`), and
  explicitly disable: passwall, adguardhome, mosdns, smartdns, lucky,
  easytier, vlmcsd, wireguard, cups/cupsd, cpufreq, and the passwall leftover
  dependencies `xray-core`, `chinadns-ng`, `dns2socks`, `ipt2socks`, `geo2txt`,
  `geoview`.
- Remove `luci-app-cupsd` from the RE-CS-02 device package list; drop other
  device profiles.
- `patches/keep-openclash-from-luci.patch`: ZqinKing's `feed_fixes.sh` removes
  `luci-app-openclash` from the luci feed; our patch stops that removal so the
  immutable-feed `luci-app-openclash` (0.48.002 in immortalwrt/luci) is kept.
- `assert/required.txt` / `assert/forbidden.txt`: CI hard checks of `.config`
  and the produced manifest — a missing OpenClash or a leftover forbidden
  package fails the build and blocks release.

- `patches/fix-libffi-installdev.patch`: libffi 3.4.7/3.8.3 no longer produces or installs
  `fficonfig.h` under `$(PKG_BUILD_DIR)/$(GNU_TARGET_NAME)*/`; the old OpenWrt Makefile's
  `Build/InstallDev` still tries to copy it, failing with `fficonfig.h: No such file or
  directory`. The builder hook removes that obsolete 3-line copy block (same fix
  openwrt/openwrt applied when moving libffi to the core repo). `$(PKG_INSTALL_DIR)/usr/include/fficonfig.h`
  does NOT exist either — do not redirect to it.

## Automation

- `workflow_dispatch`: `target=both|libwrt|immwrt` builds immediately.
- `schedule`: daily 19:00 UTC (03:00 CST). Gate (`scripts/gate.py`):
  - builds a target when upstream changed AND (days since last release >= 2 OR
    critical paths touched: kernel, qualcommax target, dnsmasq, firewall,
    fstools, base-files, uboot, feeds.conf);
  - or when `ZqinKing/wrt_release` changed on build-relevant paths
    (`wrt_core/modules|patches|files|ci|assets`, `wrt_core/deconfig/common`,
    `build.sh`, `wrt_core/update.sh`, `wrt_core/build_container.sh`) since
    `builder.json` pin → rebuilds with the new pin and bumps it on success.
  - state = markers `upstream=<sha>` / `zq=<sha>` in the latest release body
    for each target.
- Release tag: `ax6600-<target>-<UTC timestamp>`; assets: sysupgrade image,
  manifest, `SHA256SUMS.txt`, notes.

## Notes / limits

- `libwrt` (kernel 6.12.x) is the variant the device currently runs.
  `immwrt` (VIKINGYFY, kernel 6.18.x) is built for separate testing; do not
  keep-config switch between them blindly.
- `luci-app-openclash` installs the LuCI app/scripts; the core binary lives in
  `/etc/openclash/core` at runtime and is not part of the image.
- kmods archive from the builder is not yet republished here.
