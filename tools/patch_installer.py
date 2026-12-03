#!/usr/bin/env python3
"""一次性补丁：给 reinstall.sh 加自愈、清单多源兜底，并修正 README 的拉取命令。"""
import pathlib
import sys

ROOT = pathlib.Path('.')

HEAL = r'''# [snapfree] 自愈：部分加速站（losn / drxian）会改写文件内容里的 GitHub 链接，
# 有的直接改成 127.0.0.1，这样跑下去必然失败。检测到就换原始脚本重新执行。
sf_selfheal() {
    [ -n "${SF_SELFHEAL:-}" ] && return 0
    _ok=1
    case "$confhome" in https://raw.githubusercontent.com/*) ;; *) _ok=0 ;; esac
    case "$sf_repo" in https://raw.githubusercontent.com/*) ;; *) _ok=0 ;; esac
    if [ "$_ok" = 1 ]; then
        return 0
    fi
    SF_SELFHEAL=1
    export SF_SELFHEAL
    echo '***** 提示 *****' >&2
    echo '当前脚本里的 GitHub 链接被加速站改写了（例如变成 https://127.0.0.1/…），' >&2
    echo '直接用必然失败，正在改用原始脚本重新执行…' >&2
    if mkdir -p /reinstall-tmp 2>/dev/null; then
        _heal=/reinstall-tmp/reinstall.clean.sh
    else
        _heal=/tmp/reinstall.clean.sh
    fi
    for _u in \
        https://raw.githubusercontent.com/Asunano/snapfree-os/main/installer/reinstall.sh \
        https://gh-proxy.com/https://raw.githubusercontent.com/Asunano/snapfree-os/main/installer/reinstall.sh \
        https://cdn.jsdelivr.net/gh/Asunano/snapfree-os@main/installer/reinstall.sh; do
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL --max-time 30 "$_u" -o "$_heal" || true
        else
            wget -q --timeout=30 -O "$_heal" "$_u" || true
        fi
        if [ -s "$_heal" ] && grep -q '^SCRIPT_VERSION=' "$_heal" &&
            ! grep -q '://127\.0\.0\.1/https://\|://localhost/https://' "$_heal"; then
            echo "已获取干净脚本：$_u" >&2
            if command -v bash >/dev/null 2>&1; then
                exec bash "$_heal" "$@"
            else
                exec sh "$_heal" "$@"
            fi
        fi
    done
    echo '所有源都拿不到干净脚本，请直接运行：' >&2
    echo '  bash <(curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/Asunano/snapfree-os/main/installer/reinstall.sh)' >&2
    exit 1
}
sf_selfheal "$@"'''

NEW_FUNC = r'''sf_catalog_file() {
    local f=$tmp/catalog.tsv _u
    if [ -s "$f" ]; then
        echo "$f"
        return 0
    fi
    mkdir -p "$tmp"
    # 依次尝试：GitHub 直连 / gh-proxy 前缀 / jsDelivr 镜像
    for _u in \
        "$sf_catalog" \
        "https://gh-proxy.com/$sf_catalog" \
        "https://cdn.jsdelivr.net/gh/Asunano/snapfree-os@main/catalog/catalog.tsv"; do
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL --max-time 20 "$_u" -o "$f" || true
        elif command -v wget >/dev/null 2>&1; then
            wget -q --timeout=20 -O "$f" "$_u" || true
        fi
        # 只有带表头且含字段分隔符才当作真清单，避免把错误页当清单
        if [ -s "$f" ] && grep -q '^# 镜像清单' "$f" && grep -q '|' "$f"; then
            echo "$f"
            return 0
        fi
        rm -f "$f"
    done
    return 1
}'''

README_WARN = '''> [!WARNING]
> 不要用会**改写文件内容**的加速站拉安装器。`mirror-one.losn.cc`、`mirror.drxian.qzz.io` 会把脚本里的 GitHub 链接改写成自己的地址（实测变成 `https://127.0.0.1/…`），跑起来只会报 `Failed to connect to 127.0.0.1`。拉 `.sh` 只用 GitHub 直连或 `gh-proxy.com`，这两个站只用于下载 qcow2 这类二进制产物。
>
> 已经这么跑过一次也不用手动抢救：安装器会自检发现链接被改写，自动改用原始脚本重新执行。'''

MIRRORS_NOTE = '''> [!CAUTION]
> `mirror-one.losn.cc` 与 `mirror.drxian.qzz.io` 会**改写文本文件内容**：把 `.sh` 里的 GitHub 链接替换成自己的地址（实测为 `https://127.0.0.1/…`）。所以只把它们用于下载 qcow2 等二进制产物；拉取 `.sh` 必须用 GitHub 直连或 `gh-proxy.com`（原样透传）。'''

def die(msg):
    print('FAIL:', msg)
    sys.exit(1)

# ---------- reinstall.sh ----------
p = ROOT / 'installer/reinstall.sh'
src = p.read_text()
lines = src.split('\n')

if 'sf_selfheal()' in src:
    die('selfheal 已存在')

idx = [i for i, l in enumerate(lines) if l.startswith('sf_catalog=$sf_repo/catalog/catalog.tsv')]
if len(idx) != 1:
    die(f'sf_catalog 锚点数 {len(idx)}')
at = idx[0]
lines[at + 1:at + 1] = [''] + HEAL.split('\n')

start = [i for i, l in enumerate(lines) if l.startswith('sf_catalog_file() {')]
if len(start) != 1:
    die(f'sf_catalog_file 锚点数 {len(start)}')
s = start[0]
e = next((i for i in range(s + 1, len(lines)) if lines[i] == '}'), None)
if e is None:
    die('sf_catalog_file 未找到结束括号')
lines[s:e + 1] = NEW_FUNC.split('\n')

p.write_text('\n'.join(lines))
print('reinstall.sh 已打补丁')

# ---------- README.md ----------
r = ROOT / 'README.md'
t = r.read_text()
old_cmd = 'bash <(curl -fsSL https://mirror-one.losn.cc/https://raw.githubusercontent.com/Asunano/snapfree-os/main/installer/reinstall.sh)'
new_cmd = 'bash <(curl -fsSL https://gh-proxy.com/https://raw.githubusercontent.com/Asunano/snapfree-os/main/installer/reinstall.sh)'
if old_cmd not in t:
    die('README 国内命令未命中')
t = t.replace(old_cmd, new_cmd, 1)

anchor = new_cmd + '\n```\n'
if anchor not in t:
    die('README 代码块锚点未命中')
t = t.replace(anchor, anchor + '\n' + README_WARN + '\n', 1)

hit = '候选站（顺序仅决定测速先后）：`mirror-one.losn.cc`、`mirror.drxian.qzz.io`、`v4.gh-proxy.org`、`axisnow.gh-proxy.org`。'
if hit not in t:
    die('README 加速段锚点未命中')
t = t.replace(hit, hit + '\n\n' + MIRRORS_NOTE, 1)
r.write_text(t)
print('README 已更新')

# ---------- installer/MIRRORS.md ----------
m = ROOT / 'installer/MIRRORS.md'
mt = m.read_text()
mhit = '顺序只决定探测先后，最终按实际速度选，谁快用谁。'
if mhit in mt:
    mt = mt.replace(mhit, mhit + '\n\n' + MIRRORS_NOTE, 1)
    m.write_text(mt)
    print('MIRRORS.md 已更新')
else:
    print('MIRRORS.md 锚点未命中，跳过')

print('OK')
