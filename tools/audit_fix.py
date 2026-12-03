#!/usr/bin/env python3
"""同族问题排查后的加固：
1. 兜底网络配置从 /etc/systemd/network 下移到 /usr/lib/systemd/network（最低优先级），
   避免它在 Ubuntu 上压过 netplan 生成配置（DHCP=yes / DNS= 覆盖静态 IP 与自定 DNS）。
2. 首启自愈成功后补持久化配置；网络仍未通时不写完成标记，下次启动继续重试。
3. Debian 预装 ifupdown（trans.sh 会装，但装失败时也能靠本地 ifup 起来）。
4. 文档/自检脚本同步路径。
"""
import pathlib
import sys

OLD = 'etc/systemd/network/99-fallback-dhcp.network'
NEW = 'usr/lib/systemd/network/90-sf-fallback.network'


def die(m):
    print('FAIL:', m)
    sys.exit(1)


# ---------- 1. 迁移兜底网络文件 ----------
for d in ('ubuntu', 'debian'):
    src = pathlib.Path(f'distros/{d}/files/{OLD}')
    dst = pathlib.Path(f'distros/{d}/files/{NEW}')
    if src.exists():
        t = src.read_text()
        t = t.replace(
            '# 网络兜底：systemd-networkd 直接 DHCP（v4 + v6），与 netplan 生成配置可共存',
            '# 网络兜底：systemd-networkd 直接 DHCP（v4 + v6）\n'
            '# 放在 /usr/lib/systemd/network（最低优先级目录）：\n'
            '#   - netplan 生成的是 /run/systemd/network/10-netplan-*.network，优先级更高，\n'
            '#     静态 IP / 自定义 DNS 不会被本文件覆盖；\n'
            '#   - 只有在没有任何别的配置接管这块网卡时，本文件才生效。')
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(t)
        src.unlink()
        print(f'{d}: 迁移 -> {NEW}')
    elif not dst.exists():
        die(f'{d} 兜底网络文件既不在旧路径也不在新路径')

# ---------- 2. hooks ----------
for d in ('ubuntu', 'debian'):
    p = pathlib.Path(f'distros/{d}/hooks/10-prepare.sh')
    t = p.read_text()

    t = t.replace(f'NC="$ROOT/{OLD}"', f'NC="$ROOT/{NEW}"')

    t = t.replace(
        '# 所以这里只放 systemd-networkd 的兜底配置，能与 netplan 共存。',
        '# 所以这里只放 systemd-networkd 的兜底配置，且放在 /usr/lib/systemd/network\n'
        '# （最低优先级），保证 netplan 生成的配置优先，只有它缺失时才由兜底接管。')

    t = t.replace(
        f'if [ ! -e "$ROOT/{OLD}" ]; then\n  printf \'[!] 缺兜底网络配置\\n\' >&2; exit 1\nfi',
        f'if [ ! -e "$ROOT/{NEW}" ]; then\n  printf \'[!] 缺兜底网络配置\\n\' >&2; exit 1\nfi\n'
        'if ls "$ROOT"/etc/systemd/network/*.network >/dev/null 2>&1; then\n'
        '  printf \'[!] /etc/systemd/network 下不应有 .network（优先级高于 netplan，会覆盖静态 IP / DNS）\\n\' >&2; exit 1\nfi')

    t = t.replace(
        f"if ! grep -qs '^IPv6AcceptRA=yes' \"$ROOT/{OLD}\"; then",
        f"if ! grep -qs '^IPv6AcceptRA=yes' \"$ROOT/{NEW}\"; then")

    t = t.replace('兜底网络（v4+v6）就位', '兜底网络（v4+v6，低优先级）就位')
    p.write_text(t)
    print(f'{d}/hook ok')

# ---------- 3. 首启脚本：持久化 + 失败不写标记 ----------
PERSIST = '''  # 自愈成功但可能只是一次性 lease，补一份持久配置，保证重启后还在
  if net_has_route; then
    PERSISTED=0
    if command -v ifup >/dev/null 2>&1 && grep -qs '^iface .* inet dhcp' /etc/network/interfaces 2>/dev/null; then
      systemctl enable networking >/dev/null 2>&1 || true
      PERSISTED=1
    fi
    if [ "$PERSISTED" = "0" ] && [ -e /lib/systemd/system/systemd-networkd.service ]; then
      mkdir -p /etc/systemd/network
      for i in $(net_ifaces); do
        if ! ip -4 -o addr show dev "$i" scope global 2>/dev/null | grep -q .; then continue; fi
        if [ ! -e "/etc/systemd/network/10-sf-rescue-$i.network" ]; then
          printf '[Match]\\nName=%s\\n\\n[Network]\\nDHCP=yes\\nIPv6AcceptRA=yes\\n' "$i" \\
            > "/etc/systemd/network/10-sf-rescue-$i.network"
          logger -t sf-firstboot "wrote persistent networkd config for $i"
        fi
      done
      systemctl enable --now systemd-networkd >/dev/null 2>&1 || true
    fi
  fi
fi
'''

for d in ('ubuntu', 'debian'):
    p = pathlib.Path(f'distros/{d}/files/usr/local/bin/sf-firstboot')
    t = p.read_text()
    old = '''  else
    logger -t sf-firstboot "network still down; original config kept at /etc/network/interfaces.sf-bak"
  fi
fi
'''
    if old not in t:
        die(f'{d} firstboot 网络块锚点')
    t = t.replace(old, '''  else
    logger -t sf-firstboot "network still down; original config kept at /etc/network/interfaces.sf-bak"
  fi
''' + PERSIST, 1)

    old = '''mkdir -p /var/lib
: > "$MARK"
systemctl disable sf-firstboot.service >/dev/null 2>&1 || true
exit 0'''
    new = '''# 网络仍未通时保留服务，下次启动继续自愈（否则标记一写就再也不重试）
if ! net_has_route; then
  logger -t sf-firstboot "still no default route; keep sf-firstboot enabled for retry"
  exit 0
fi

mkdir -p /var/lib
: > "$MARK"
systemctl disable sf-firstboot.service >/dev/null 2>&1 || true
exit 0'''
    if old not in t:
        die(f'{d} firstboot 收尾锚点')
    p.write_text(t.replace(old, new, 1))
    print(f'{d}/sf-firstboot ok')

# ---------- 4. Debian 预装 ifupdown ----------
p = pathlib.Path('distros/debian/packages.list')
t = p.read_text()
if 'ifupdown' not in t:
    old = 'isc-dhcp-client\n'
    new = ('isc-dhcp-client\n'
           '# 装完后 trans.sh 会把网络切回 ifupdown；预装一份，装失败时也有 ifup 可用\n'
           'ifupdown\n')
    if old not in t:
        die('packages.list 锚点')
    p.write_text(t.replace(old, new, 1))
    print('debian packages.list ok')

# ---------- 5. 文档 / 自检脚本 ----------
p = pathlib.Path('docs/BUILD.md')
t = p.read_text()
if OLD in t:
    t = t.replace(
        f'| `{OLD}` | networkd 兜底 DHCP（与 netplan 共存，不重复定义网卡） |',
        f'| `{NEW}` | networkd 兜底 DHCP（放在最低优先级目录，netplan 生成配置优先） |')
    p.write_text(t)
    print('docs/BUILD.md ok')

p = pathlib.Path('tools/snapfree-check.sh')
t = p.read_text()
if OLD in t:
    t = t.replace('[ -f /etc/systemd/network/99-fallback-dhcp.network ]',
                  f'[ -f /etc/{NEW} ]')
    p.write_text(t)
    print('tools/snapfree-check.sh ok')

p = pathlib.Path('README.md')
t = p.read_text()
old = '| 网络兜底 | Debian 预装 `isc-dhcp-client`；首启脚本在无默认路由时按 ifupdown（给实际网卡补 dhcp stanza）→ networkd/netplan → `dhclient`/`udhcpc` 逐级自愈，无 nameserver 时补双栈 DNS |'
new = ('| 网络兜底 | Debian 预装 `isc-dhcp-client` + `ifupdown`；兜底 networkd 配置放在 `/usr/lib/systemd/network`（最低优先级，netplan 优先）；首启脚本在无默认路由时按 ifupdown（给实际网卡补 dhcp stanza）→ networkd/netplan → `dhclient`/`udhcpc` 逐级自愈，成功后补持久配置，仍未通则下次启动继续重试 |')
if old in t:
    p.write_text(t.replace(old, new, 1))
    print('README ok')

print('ALL OK')
