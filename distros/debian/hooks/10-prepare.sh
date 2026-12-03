#!/usr/bin/env bash
# mmdebstrap customize hook：在装完包的 chroot 里做系统配置
# $1 = rootfs 目录
set -Eeuo pipefail

ROOT="${1:?需要 rootfs 路径}"
KIT_DIR="${KIT_DIR:?KIT_DIR 未导出}"
export DEBIAN_FRONTEND=noninteractive
SWAP_MODE="${SWAP_MODE:-auto}"
MIRROR_AUTO="${MIRROR_AUTO:-1}"
GUEST_MIRROR_CN="${GUEST_MIRROR_CN:-https://mirrors.aliyun.com/debian}"
GUEST_MIRROR_DEFAULT="${GUEST_MIRROR_DEFAULT:-http://deb.debian.org/debian}"

log(){ printf '  · %s\n' "$*"; }

# ---------- 伪文件系统（mmdebstrap 通常已挂，缺了再补） ----------
MOUNTED=()
on_exit(){ set +e; for d in "${MOUNTED[@]:-}"; do [ -n "$d" ] && mountpoint -q "$ROOT/$d" && umount -R "$ROOT/$d"; done; }
trap on_exit EXIT
ensure(){ [ -e "$ROOT/$1" ] || mkdir -p "$ROOT/$1"; if ! mountpoint -q "$ROOT/$1"; then mount --bind "/$1" "$ROOT/$1" && MOUNTED+=("$1"); fi; }
for d in dev dev/pts proc sys; do ensure "$d"; done

# ---------- 静态文件 ----------
cp -a "$KIT_DIR/files/." "$ROOT/"
chmod 0755 "$ROOT/usr/local/bin/apt-mirror" "$ROOT/usr/local/bin/sf-firstboot" "$ROOT/usr/local/bin/sf-mirror-auto"

# ---------- 镜像参数（首启脚本读它） ----------
mkdir -p "$ROOT/etc"
cat > "$ROOT/etc/sf-image.conf" <<EOF
# snapfree-os 镜像参数（首启一次性任务读取）
TIMEZONE=$TIMEZONE
SWAP_MODE=$SWAP_MODE
MIRROR_AUTO=$MIRROR_AUTO
MIRROR_CN=$GUEST_MIRROR_CN
MIRROR_DEFAULT=$GUEST_MIRROR_DEFAULT
EOF

# ---------- 主机名 / 时区 ----------
printf '%s\n' "$IMAGE_HOSTNAME" > "$ROOT/etc/hostname"
sed -i "s/__HOSTNAME__/$IMAGE_HOSTNAME/g" "$ROOT/etc/hosts"
ln -sf "/usr/share/zoneinfo/$TIMEZONE" "$ROOT/etc/localtime"
printf '%s\n' "$TIMEZONE" > "$ROOT/etc/timezone"
sed -i "s/__USER_NAME__/$USER_NAME/g; s|__TIMEZONE__|$TIMEZONE|g" "$ROOT/etc/cloud/cloud.cfg.d/99-image.cfg"
# GRUB 菜单标题：按发行版与版本生成，避免所有镜像都显示同一个版本号
if [ -n "${DISTRO_LABEL:-}" ]; then
  sed -i "s|__DISTRO_LABEL__|$DISTRO_LABEL|" "$ROOT/etc/default/grub"
  log "引导菜单标题：$DISTRO_LABEL"
fi

# ---------- 兜底网络（不写 netplan）----------
# reinstall 装机会生成 /etc/netplan/50-cloud-init.yaml；
# 镜像再放一份 netplan 会让同一网卡被定义两次，netplan 直接报错，
# 整份网络配置都不生效（表现为装完 ping 不通、SSH 连不上）。
# 所以这里只放 systemd-networkd 的兜底配置，且放在 /usr/lib/systemd/network
# （最低优先级），保证 netplan 生成的配置优先，只有它缺失时才由兜底接管。
NC="$ROOT/usr/lib/systemd/network/90-sf-fallback.network"
mkdir -p "$(dirname "$NC")"
if [ -n "${DNS_ADDRS:-}" ]; then
  sed -i "s|__DNS_ADDRS__|$DNS_ADDRS|" "$NC"
  log "兜底 DNS：$DNS_ADDRS"
else
  sed -i "/^DNS=/d" "$NC"
  log "兜底 DNS 沿用 DHCP 下发"
fi

# ---------- apt：写入镜像源（首启会按地区自动切换） ----------
mkdir -p "$ROOT/etc/apt/sources.list.d" "$ROOT/etc/apt/preferences.d"
cat > "$ROOT/etc/apt/sources.list.d/debian.sources" <<EOF
Types: deb
URIs: $GUEST_MIRROR
Suites: $SUITE $SUITE-updates
Components: main contrib non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg

Types: deb
URIs: ${SECURITY_MIRROR:-$GUEST_MIRROR}
Suites: $SUITE-security
Components: main contrib non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
EOF
rm -f "$ROOT/etc/apt/sources.list"
log "镜像内默认源：$GUEST_MIRROR（首启按出口 IP 自动切：国内→$GUEST_MIRROR_CN）"

if [ ! -f "$ROOT/usr/share/keyrings/debian-archive-keyring.gpg" ]; then
  log "warn: 缺 debian-archive-keyring.gpg，镜像内 apt 可能报 NO_PUBKEY"
fi

# 构建期给 chroot 一个能用的 DNS
cp -L /etc/resolv.conf "$ROOT/etc/resolv.conf" 2>/dev/null || true

# ---------- systemd 单元 ----------
# 构建机（容器）里通常没有 systemd，所以进 chroot 用离线模式操作
syscfg(){ chroot "$ROOT" systemctl --root=/ "$@" >/dev/null 2>&1 || log "warn: systemctl $* 失败"; }
syscfg enable systemd-networkd.service systemd-timesyncd.service
syscfg enable ssh.socket ssh.service
syscfg enable sf-firstboot.service
syscfg enable fstrim.timer logrotate.timer
syscfg set-default multi-user.target

# 服务器不需要后台自动跑 apt / motd 广告
syscfg disable apt-daily.timer apt-daily-upgrade.timer motd-news.timer
rm -f "$ROOT/etc/update-motd.d/10-help-text" \
      "$ROOT/etc/update-motd.d/50-motd-news" \
      "$ROOT/etc/update-motd.d/50-cloud-init" \
      "$ROOT/etc/update-motd.d/60-cloudimg-settings"
if [ -f "$ROOT/etc/default/motd-news" ]; then
  sed -i 's/^ENABLED=.*/ENABLED=0/' "$ROOT/etc/default/motd-news"
fi
# 防止 systemd preset 在首次启动把上面禁用的定时器又打开
mkdir -p "$ROOT/etc/systemd/system"
for t in apt-daily.timer apt-daily-upgrade.timer motd-news.timer; do
  [ -e "$ROOT/usr/lib/systemd/system/$t" ] && ln -sf /dev/null "$ROOT/etc/systemd/system/$t"
done

RESOLVED_UNIT=""
for u in "$ROOT/lib/systemd/system/systemd-resolved.service" "$ROOT/usr/lib/systemd/system/systemd-resolved.service"; do
  if [ -e "$u" ]; then RESOLVED_UNIT="$u"; fi
done
if [ -n "$RESOLVED_UNIT" ]; then
  syscfg enable systemd-resolved.service
fi

if [ -e "$ROOT/lib/systemd/system/qemu-guest-agent.service" ] || \
   [ -e "$ROOT/usr/lib/systemd/system/qemu-guest-agent.service" ]; then
  syscfg enable qemu-guest-agent.service
fi

# ---------- Docker CE（官方源，不走 snap） ----------
if [ "$WITH_DOCKER" = "1" ]; then
  log "安装 Docker CE（download.docker.com / $SUITE）"
  chroot "$ROOT" bash -ec '
    set -e
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL --retry 3 https://download.docker.com/linux/debian/gpg -o /tmp/docker.asc
    gpg --batch --yes --dearmor -o /etc/apt/keyrings/docker.gpg /tmp/docker.asc
    printf "deb [arch=%s signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian %s stable\n" \
      "$ARCH" "$SUITE" > /etc/apt/sources.list.d/docker.list
    apt-get update -qq
    apt-get install -y --no-install-recommends \
      docker-ce docker-ce-cli containerd.io docker-compose-plugin
    rm -f /tmp/docker.asc
  '
  syscfg enable docker.service containerd.service
fi

# ---------- 清掉误入的业务软件 / 桌面软件 ----------
if [ -s "$KIT_DIR/packages.remove" ]; then
  PURGE=""
  while read -r p; do
    case "$p" in ''|'#'*) continue ;; esac
    if chroot "$ROOT" dpkg-query -W -f='${db:Status-Status}' "$p" 2>/dev/null | grep -q installed; then
      PURGE="$PURGE $p"
    fi
  done < "$KIT_DIR/packages.remove"
  if [ -n "$PURGE" ]; then
    log "purge 黑名单命中：$PURGE"
    chroot "$ROOT" apt-get purge -y --auto-remove $PURGE >/dev/null
  else
    log "黑名单零命中（nginx/apache/php/db 本来就没进来）"
  fi
fi

# ---------- 用户 ----------
chroot "$ROOT" getent group sudo >/dev/null 2>&1 || chroot "$ROOT" groupadd --system sudo || true
if chroot "$ROOT" id -u "$USER_NAME" >/dev/null 2>&1; then
  log "用户 $USER_NAME 已存在，跳过创建"
else
  chroot "$ROOT" useradd -m -s /bin/bash -G sudo "$USER_NAME"
fi

if [ -n "$USER_PASSWORD" ]; then
  chroot "$ROOT" bash -ec "printf '%s:%s\\n' \"\$0\" \"\$1\" | chpasswd" "$USER_NAME" "$USER_PASSWORD"
  log "已设置 $USER_NAME 密码"
fi

# 默认用户是 root 时，确保 /root 与 .ssh 权限正确
if [ "$USER_NAME" = root ]; then
  chmod 700 "$ROOT/root"
  mkdir -p "$ROOT/root/.ssh"
  chmod 700 "$ROOT/root/.ssh"
  if [ -f "$ROOT/root/.ssh/authorized_keys" ]; then
    chmod 600 "$ROOT/root/.ssh/authorized_keys"
  fi
  log "默认用户为 root（PermitRootLogin yes）"
fi

# SSH：默认允许密码登录；没设密码时给出提示
if ! grep -qi '^PasswordAuthentication yes' "$ROOT/etc/ssh/sshd_config.d/10-image.conf"; then
  printf 'PasswordAuthentication yes\n' >> "$ROOT/etc/ssh/sshd_config.d/10-image.conf"
fi
if [ -z "$USER_PASSWORD" ]; then
  log "warn: 未设 USER_PASSWORD，$USER_NAME 没密码，密码登录不可用（密钥不限）"
fi

# ---------- 收尾：DNS ----------
if [ -n "$RESOLVED_UNIT" ]; then
  ln -sf ../run/systemd/resolve/stub-resolv.conf "$ROOT/etc/resolv.conf"
elif [ -n "${DNS_ADDRS:-}" ]; then
  : > "$ROOT/etc/resolv.conf"
  for ns in $DNS_ADDRS; do printf 'nameserver %s\n' "$ns" >> "$ROOT/etc/resolv.conf"; done
  log "未发现 systemd-resolved，已写入静态 DNS：$DNS_ADDRS"
fi

# ---------- 断言 ----------
if chroot "$ROOT" dpkg-query -W -f='${db:Status-Status}\n' snapd >/dev/null 2>&1; then
  printf '[!] snapd 被意外安装进来了\n' >&2; exit 1
fi
if [ -e "$ROOT/snap" ]; then
  printf '[!] rootfs 里出现了 /snap\n' >&2; exit 1
fi
if [ -e "$ROOT/etc/netplan/10-image.yaml" ]; then
  printf '[!] 镜像里不应再有 netplan 兜底文件（会与安装器生成的 50-cloud-init.yaml 冲突）\n' >&2; exit 1
fi
if [ ! -e "$ROOT/usr/lib/systemd/network/90-sf-fallback.network" ]; then
  printf '[!] 缺兜底网络配置\n' >&2; exit 1
fi
if ls "$ROOT"/etc/systemd/network/*.network >/dev/null 2>&1; then
  printf '[!] /etc/systemd/network 下不应有 .network（优先级高于 netplan，会覆盖静态 IP / DNS）\n' >&2; exit 1
fi
if ! chroot "$ROOT" dpkg-query -W -f='${db:Status-Status}' systemd-timesyncd 2>/dev/null | grep -q installed; then
  printf '[!] systemd-timesyncd 未安装（时间同步会缺失）\n' >&2; exit 1
fi
if [ ! -e "$ROOT/etc/systemd/system/sf-firstboot.service" ]; then
  printf '[!] sf-firstboot 单元缺失（时区/swap 不会被修正）\n' >&2; exit 1
fi
if [ ! -e "$ROOT/etc/systemd/system.conf.d/99-limits.conf" ]; then
  printf '[!] 缺 systemd 默认 ulimit 配置\n' >&2; exit 1
fi
if [ ! -x "$ROOT/usr/local/bin/sf-mirror-auto" ] || [ ! -x "$ROOT/usr/local/bin/sf-firstboot" ]; then
  printf '[!] 首启脚本缺失或不可执行（时区/换源/swap 不会生效）\n' >&2; exit 1
fi
if ! grep -qs '^URIs:' "$ROOT/etc/apt/sources.list.d/debian.sources"; then
  printf '[!] 镜像内 apt 源未写入\n' >&2; exit 1
fi
if ! grep -qs 'tcp_congestion_control = bbr' "$ROOT/etc/sysctl.d/99-server.conf"; then
  printf '[!] 缺少 BBR 配置\n' >&2; exit 1
fi
if grep -qs '__DISTRO_LABEL__' "$ROOT/etc/default/grub"; then
  printf '[!] GRUB_DISTRIBUTOR 占位符未替换（引导菜单会显示 __DISTRO_LABEL__）\n' >&2; exit 1
fi
if ! grep -qs '^GRUB_DISTRIBUTOR="[A-Za-z]' "$ROOT/etc/default/grub"; then
  printf '[!] GRUB_DISTRIBUTOR 未写入\n' >&2; exit 1
fi
if ! grep -qs '^IPv6AcceptRA=yes' "$ROOT/usr/lib/systemd/network/90-sf-fallback.network"; then
  printf '[!] 兜底网络未启用 IPv6AcceptRA（仅 IPv6 / 双栈机器会拿不到默认路由）\n' >&2; exit 1
fi
if ! grep -qs '^net.ipv6.conf.all.accept_ra = 2' "$ROOT/etc/sysctl.d/99-server.conf"; then
  printf '[!] 缺少 accept_ra=2（开了 IPv6 转发后 SLAAC 会失效）\n' >&2; exit 1
fi
log "校验通过：无 snapd，无 /snap，netplan 无重复定义，兜底网络（v4+v6，低优先级）就位，引导标题已按发行版版本生成，timesyncd 已装，首启修正与自动换源就位，BBR 配置在位"
