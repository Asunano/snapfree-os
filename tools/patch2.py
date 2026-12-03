#!/usr/bin/env python3
"""补丁 v2：自愈检测/下载地址改用拼接构造，避免被镜像站一并改写。"""
import pathlib
import sys

ROOT = pathlib.Path('.')

HEAL = r'''# [snapfree] 自愈：部分加速站（losn / drxian）会改写文件内容里的 GitHub 链接，
# 有的直接改成 127.0.0.1，这样跑下去必然失败。检测到就换原始脚本重新执行。
# 注意：这里的 GitHub 主机名必须用拼接构造，否则它也会被改写站点一并改写。
sf_selfheal() {
    [ -n "${SF_SELFHEAL:-}" ] && return 0
    _gh="https://raw.githu""busercontent.com"
    _ok=1
    case "$confhome" in *://*://*) _ok=0 ;; esac
    case "$sf_repo" in *://*://*) _ok=0 ;; esac
    case "$confhome" in "$_gh"/*) ;; *) _ok=0 ;; esac
    case "$sf_repo" in "$_gh"/*) ;; *) _ok=0 ;; esac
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
        "$_gh/Asunano/snapfree-os/main/installer/reinstall.sh" \
        "https://gh-proxy.com/$_gh/Asunano/snapfree-os/main/installer/reinstall.sh" \
        "https://cdn.jsdelivr.net/gh/Asunano/snapfree-os@main/installer/reinstall.sh"; do
        if command -v curl >/dev/null 2>&1; then
            curl -fsSL --max-time 30 "$_u" -o "$_heal" || true
        else
            wget -q --timeout=30 -O "$_heal" "$_u" || true
        fi
        if [ -s "$_heal" ] && grep -q '^SCRIPT_VERSION=' "$_heal" &&
            ! grep -q '://127\.0\.0\.1/https://' "$_heal"; then
            echo "已获取干净脚本：$_u" >&2
            if command -v bash >/dev/null 2>&1; then
                exec bash "$_heal" "$@"
            else
                exec sh "$_heal" "$@"
            fi
        fi
    done
    echo '所有源都拿不到干净脚本，请直接运行：' >&2
    echo "  bash <(curl -fsSL https://gh-proxy.com/$_gh/Asunano/snapfree-os/main/installer/reinstall.sh)" >&2
    exit 1
}
sf_selfheal "$@"'''


def die(msg):
    print('FAIL:', msg)
    sys.exit(1)


p = ROOT / 'installer/reinstall.sh'
lines = p.read_text().split('\n')

# 定位并替换/插入自愈块
if 'sf_selfheal() {' in p.read_text():
    s = lines.index('sf_selfheal() {')
    e = lines.index('sf_selfheal "$@"')
    print(f'替换已有自愈块：{s + 1}-{e + 1}')
    lines[s:e + 1] = HEAL.split('\n')
else:
    idx = [i for i, l in enumerate(lines) if l.startswith('sf_catalog=$sf_repo/catalog/catalog.tsv')]
    if len(idx) != 1:
        die(f'sf_catalog 锚点数 {len(idx)}')
    at = idx[0]
    lines[at + 1:at + 1] = [''] + HEAL.split('\n')
    print('插入自愈块')

src2 = '\n'.join(lines)

# 清单多源兜底（已存在则跳过）
if 'gh-proxy.com/$sf_catalog' not in src2:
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
    start = [i for i, l in enumerate(lines) if l.startswith('sf_catalog_file() {')]
    if len(start) != 1:
        die('sf_catalog_file 锚点异常')
    s = start[0]
    e = next(i for i in range(s + 1, len(lines)) if lines[i] == '}')
    lines[s:e + 1] = NEW_FUNC.split('\n')
    print('替换 sf_catalog_file')

p.write_text('\n'.join(lines))
print('reinstall.sh OK')
