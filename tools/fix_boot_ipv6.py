#!/usr/bin/env python3
"""修复两件事：
1. 引导菜单标题（GRUB_DISTRIBUTOR）写死成 26.04 —— 改成构建期按发行版/版本生成
2. IPv6 适配 —— 兜底网络启用 RA、DNS 双栈、以及 accept_ra=2（开转发后 SLAAC 失效的问题）
"""
import pathlib
import re
import sys


def die(msg):
    print('FAIL:', msg)
    sys.exit(1)


# ---------- conf.sh ----------
p = pathlib.Path('distros/ubuntu/conf.sh')
t = p.read_text()
old = 'export IMAGE_HOSTNAME="${IMAGE_HOSTNAME:-ubuntu-server}"'
new = old + '''
# 引导菜单/GRUB_DISTRIBUTOR 用的发行版标签（构建期写进 /etc/default/grub）
case "$SUITE" in
  resolute | noble | jammy | focal) _LABEL_VER="${_VER} LTS" ;;
  *)                                _LABEL_VER="${_VER}" ;;
esac
export DISTRO_LABEL="${DISTRO_LABEL:-Ubuntu ${_LABEL_VER} (no-snap)}"'''
if old not in t:
    die('ubuntu conf 锚点')
p.write_text(t.replace(old, new, 1))

p = pathlib.Path('distros/debian/conf.sh')
t = p.read_text()
old = 'export IMAGE_HOSTNAME="${IMAGE_HOSTNAME:-debian-server}"'
new = old + '''
# 引导菜单/GRUB_DISTRIBUTOR 用的发行版标签（构建期写进 /etc/default/grub）
export DISTRO_LABEL="${DISTRO_LABEL:-Debian ${_VER} (${SUITE}) no-snap}"'''
if old not in t:
    die('debian conf 锚点')
p.write_text(t.replace(old, new, 1))

# DNS 默认值改双栈
for d in ('ubuntu', 'debian'):
    p = pathlib.Path(f'distros/{d}/conf.sh')
    t = p.read_text()
    t = t.replace(
        'export DNS_ADDRS="${DNS_ADDRS-223.5.5.5 119.29.29.29}"',
        'export DNS_ADDRS="${DNS_ADDRS-223.5.5.5 119.29.29.29 2400:3200::1 2402:4e00::}"')
    t = t.replace(
        '2402:4e00::}"   # 留空则沿用 DHCP 下发的 DNS',
        '2402:4e00::}"   # v4+v6 各一组，留空则沿用 DHCP/RA 下发')
    p.write_text(t)

# ---------- grub ----------
for d in ('ubuntu', 'debian'):
    p = pathlib.Path(f'distros/{d}/files/etc/default/grub')
    t = p.read_text()
    t2 = re.sub(r'^GRUB_DISTRIBUTOR=.*$', 'GRUB_DISTRIBUTOR="__DISTRO_LABEL__"', t, flags=re.M)
    if t2 == t:
        die(f'{d} grub')
    p.write_text(t2)

# ---------- 兜底网络 ----------
NET = '''# 网络兜底：systemd-networkd 直接 DHCP（v4 + v6），与 netplan 生成配置可共存
# IPv6 说明：DHCP=yes 同时启用 DHCPv4 与 DHCPv6；SLAAC 需要 IPv6AcceptRA=yes，
# 否则在仅 IPv6 / 双栈的机器上拿不到 IPv6 默认路由。
[Match]
Name=en* eth* e*

[Network]
DHCP=yes
IPv6AcceptRA=yes
LinkLocalAddressing=ipv6
DNS=__DNS_ADDRS__

[DHCPv4]
ClientIdentifier=mac

[DHCPv6]
UseDNS=yes

[IPv6AcceptRA]
UseDNS=yes
'''
for d in ('ubuntu', 'debian'):
    pathlib.Path(f'distros/{d}/files/etc/systemd/network/99-fallback-dhcp.network').write_text(NET)

# ---------- sysctl ----------
for d in ('ubuntu', 'debian'):
    p = pathlib.Path(f'distros/{d}/files/etc/sysctl.d/99-server.conf')
    t = p.read_text()
    old = ('# ---- 转发（Docker / 隧道 / 内网穿透需要）----\n'
           'net.ipv4.ip_forward = 1\n'
           'net.ipv6.conf.all.forwarding = 1')
    new = '''# ---- 转发（Docker / 隧道 / 内网穿透需要）----
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
# 开启 IPv6 转发后内核默认不再接受 RA（accept_ra 变 0），
# 仅 IPv6 / 双栈且用 SLAAC 的机器会因此丢掉 IPv6 默认路由、直接失联。
# 2 = 即使开了转发也接受 RA。
net.ipv6.conf.all.accept_ra = 2
net.ipv6.conf.default.accept_ra = 2'''
    if old not in t:
        die(f'{d} sysctl')
    p.write_text(t.replace(old, new, 1))

# ---------- ubuntu 也禁掉 cloud-init 改网络 ----------
src = pathlib.Path('distros/debian/files/etc/cloud/cloud.cfg.d/99-network.cfg').read_text()
pathlib.Path('distros/ubuntu/files/etc/cloud/cloud.cfg.d/99-network.cfg').write_text(src)

# ---------- hooks ----------
for d in ('ubuntu', 'debian'):
    p = pathlib.Path(f'distros/{d}/hooks/10-prepare.sh')
    t = p.read_text()

    old = 'sed -i "s/__USER_NAME__/$USER_NAME/g; s|__TIMEZONE__|$TIMEZONE|g" "$ROOT/etc/cloud/cloud.cfg.d/99-image.cfg"'
    new = old + '''
# GRUB 菜单标题：按发行版与版本生成，避免所有镜像都显示同一个版本号
if [ -n "${DISTRO_LABEL:-}" ]; then
  sed -i "s|__DISTRO_LABEL__|$DISTRO_LABEL|" "$ROOT/etc/default/grub"
  log "引导菜单标题：$DISTRO_LABEL"
fi'''
    if old not in t:
        die(f'{d} hook grub 锚点')
    t = t.replace(old, new, 1)

    old = '''if [ -n "$RESOLVED_UNIT" ]; then
  ln -sf ../run/systemd/resolve/stub-resolv.conf "$ROOT/etc/resolv.conf"
else
  printf 'nameserver %s\\n' "${DNS_ADDRS%% *}" > "$ROOT/etc/resolv.conf"
  log "未发现 systemd-resolved，已写入静态 DNS"
fi'''
    new = '''if [ -n "$RESOLVED_UNIT" ]; then
  ln -sf ../run/systemd/resolve/stub-resolv.conf "$ROOT/etc/resolv.conf"
elif [ -n "${DNS_ADDRS:-}" ]; then
  : > "$ROOT/etc/resolv.conf"
  for ns in $DNS_ADDRS; do printf 'nameserver %s\\n' "$ns" >> "$ROOT/etc/resolv.conf"; done
  log "未发现 systemd-resolved，已写入静态 DNS：$DNS_ADDRS"
fi'''
    if old not in t:
        die(f'{d} hook resolv 锚点')
    t = t.replace(old, new, 1)

    old = '''if ! grep -qs 'tcp_congestion_control = bbr' "$ROOT/etc/sysctl.d/99-server.conf"; then
  printf '[!] 缺少 BBR 配置\\n' >&2; exit 1
fi'''
    new = old + '''
if grep -qs '__DISTRO_LABEL__' "$ROOT/etc/default/grub"; then
  printf '[!] GRUB_DISTRIBUTOR 占位符未替换（引导菜单会显示 __DISTRO_LABEL__）\\n' >&2; exit 1
fi
if ! grep -qs '^GRUB_DISTRIBUTOR="[A-Za-z]' "$ROOT/etc/default/grub"; then
  printf '[!] GRUB_DISTRIBUTOR 未写入\\n' >&2; exit 1
fi
if ! grep -qs '^IPv6AcceptRA=yes' "$ROOT/etc/systemd/network/99-fallback-dhcp.network"; then
  printf '[!] 兜底网络未启用 IPv6AcceptRA（仅 IPv6 / 双栈机器会拿不到默认路由）\\n' >&2; exit 1
fi
if ! grep -qs '^net.ipv6.conf.all.accept_ra = 2' "$ROOT/etc/sysctl.d/99-server.conf"; then
  printf '[!] 缺少 accept_ra=2（开了 IPv6 转发后 SLAAC 会失效）\\n' >&2; exit 1
fi'''
    if old not in t:
        die(f'{d} hook 断言锚点')
    t = t.replace(old, new, 1)

    old = 'log "校验通过：无 snapd，无 /snap，netplan 无重复定义，兜底网络就位，timesyncd 已装，首启修正与自动换源就位，BBR 配置在位"'
    new = 'log "校验通过：无 snapd，无 /snap，netplan 无重复定义，兜底网络（v4+v6）就位，引导标题已按发行版版本生成，timesyncd 已装，首启修正与自动换源就位，BBR 配置在位"'
    if old not in t:
        die(f'{d} hook 收尾日志锚点')
    p.write_text(t.replace(old, new, 1))

# ---------- README ----------
p = pathlib.Path('README.md')
t = p.read_text()
old = '| 后台任务 | `apt-daily`、`apt-daily-upgrade`、`motd-news` 定时器禁用并 mask |'
new = old + '''
| IPv6 | 兜底网络 `DHCP=yes` + `IPv6AcceptRA=yes`（SLAAC/DHCPv6），`accept_ra=2` 保证开转发后仍接受 RA；DNS 默认 v4+v6 各一组 |
| 引导标题 | `GRUB_DISTRIBUTOR` 按发行版与版本生成（如 `Ubuntu 24.04 LTS (no-snap)`、`Debian 13 (trixie) no-snap`） |'''
if old not in t:
    die('README 基线表锚点')
t = t.replace(old, new, 1)

old = '构建期断言（任一不满足即中断构建）：无 snapd 与 `/snap`；`ubuntu.sources` / `debian.sources` 存在且含 `URIs:`；`sf-firstboot.service` 与 `99-limits.conf` 存在；首启脚本可执行；`tcp_congestion_control = bbr`。'
new = '构建期断言（任一不满足即中断构建）：无 snapd 与 `/snap`；`ubuntu.sources` / `debian.sources` 存在且含 `URIs:`；`sf-firstboot.service` 与 `99-limits.conf` 存在；首启脚本可执行；`tcp_congestion_control = bbr`；`GRUB_DISTRIBUTOR` 已按发行版生成且无占位符残留；兜底网络含 `IPv6AcceptRA=yes`；sysctl 含 `accept_ra = 2`。'
if old not in t:
    die('README 断言段锚点')
p.write_text(t.replace(old, new, 1))

print('ALL OK')
