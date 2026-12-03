# 发布标签

镜像每次自动重建后，会同时发布到两类 Release：

| 标签 | 内容 | 是否 latest |
|---|---|---|
| `ubuntu-26.04` | 仅该镜像的 qcow2 + `.sha256` | 否 |
| `ubuntu-24.04` | 同上 | 否 |
| `debian-13` | 同上 | 否 |
| `debian-12` | 同上 | 否 |
| `image-latest` | 全部镜像汇总 | 是 |

标签名由 `image-build.yml` 的 matrix `id` 直接得出，新增发行版只需在 matrix 里加一条。

## 链接形式

单镜像（固定标签，适合固定版本引用）：

```text
https://github.com/Asunano/snapfree-os/releases/download/ubuntu-26.04/ubuntu-26.04-server-snapfree-amd64.qcow2
```

汇总（始终指向最近一次发布，`catalog/catalog.tsv` 用的就是这个）：

```text
https://github.com/Asunano/snapfree-os/releases/latest/download/debian-13-server-snapfree-amd64.qcow2
```

## 发布时机

- 定时：每日 01:00（UTC+8）后随机延迟 0–60 分钟触发
- 手动：Actions 里跑 `image-build`；或推入 commit 且 message 包含 `[publish]`

发布前必须先过四套冒烟启动（`needs: [build, smoke]`），冒烟失败则不发布。

## 引导标题与网络适配

- 引导菜单标题由 `GRUB_DISTRIBUTOR` 在构建期按发行版与版本写入，例如 `Ubuntu 24.04 LTS (no-snap)`、`Debian 12 (bookworm) no-snap`，四套镜像不再共用同一条文案。
- 网络侧同时支持 IPv4、IPv6 与双栈：兜底网络启用 `IPv6AcceptRA`（SLAAC）与 DHCPv6，DNS 默认给出 v4/v6 各一组；`sysctl` 在开启 IPv6 转发的同时保留 `accept_ra=2`，避免仅 IPv6 机器丢掉默认路由。
- 以上两项均为构建期断言，缺任一项构建直接失败。
- Debian 预装 `isc-dhcp-client` + `ifupdown`：reinstall 在 Debian 上会切回 ifupdown，缺 DHCP 客户端会出现 eth0 DOWN、无 IPv4。
- 兜底 networkd 配置放在 `/usr/lib/systemd/network`（最低优先级）：netplan 生成在 `/run/systemd/network` 的配置优先，静态 IP 与自定 DNS 不会被覆盖，只有无人接管网卡时才由兜底生效。
- 首启脚本自带网络自愈：无默认路由时依次尝试 ifupdown（给实际网卡补 dhcp stanza）→ networkd/netplan → `dhclient`/`udhcpc`；成功后补一份持久配置；仍未通则不写完成标记，下次启动继续重试。resolv.conf 无 nameserver 时补双栈 DNS。
