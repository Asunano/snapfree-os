#!/usr/bin/env python3
"""文档补丁：README 优化基线补「网络兜底」一行，RELEASES 补 Debian DHCP 客户端与首启自愈说明。"""
import pathlib
import sys


def die(m):
    print('FAIL:', m)
    sys.exit(1)


p = pathlib.Path('README.md')
t = p.read_text()
old = '| IPv6 |'
new = ('| 网络兜底 | Debian 预装 `isc-dhcp-client`；首启脚本在无默认路由时按 ifupdown（给实际网卡补 dhcp stanza）→ networkd/netplan → `dhclient`/`udhcpc` 逐级自愈，无 nameserver 时补双栈 DNS |\n'
       '| IPv6 |')
if '网络兜底' not in t:
    if old not in t:
        die('README 表格锚点')
    t = t.replace(old, new, 1)
    p.write_text(t)

p = pathlib.Path('distros/RELEASES.md')
t = p.read_text()
if 'isc-dhcp-client' not in t:
    old = '- 以上两项均为构建期断言，缺任一项构建直接失败。'
    if old not in t:
        die('RELEASES 锚点')
    new = (old + '\n'
           '- Debian 预装 `isc-dhcp-client`：reinstall 在 Debian 上会切回 ifupdown，缺 DHCP 客户端会出现 eth0 DOWN、无 IPv4。\n'
           '- 首启脚本自带网络自愈：无默认路由时依次尝试 ifupdown（给实际网卡补 dhcp stanza）→ networkd/netplan → `dhclient`/`udhcpc`；resolv.conf 无 nameserver 时补双栈 DNS。')
    p.write_text(t.replace(old, new, 1))

print('ALL OK')
