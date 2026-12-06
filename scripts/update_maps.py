#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hypixel 地图轮换数据源生成器

从 Hypixel 官方论坛的两个地图轮换日志帖子抓取数据：
  - Bed Wars : https://hypixel.net/threads/bed-wars-map-rotation-log.4441812/
  - SkyWars  : https://hypixel.net/threads/skywars-map-rotation-log.4441814/

判定规则：
  - 「当前可用」= 出现在置顶主帖「Current Rotation」表格中的地图
  - 「当前不可用」= 曾出现在「Map Rotation」变更日志（Entering / Leaving）中，
    但不在当前轮换表里的地图

输出：api/maps.json —— 格式化 JSON API
  - 可用地图排在上方（available=true 优先，再按名称排序）
  - 顶层 games 顺序为 bedwars、skywars，便于页面分区展示

安全性：
  - 只有当两个游戏都成功解析、且当前轮换表非空时才会覆盖已有数据，
    避免某次抓取失败导致 API 被清空。
  - 本脚本不包含任何 token / 密钥；CI 使用 GitHub 内置 GITHUB_TOKEN。
"""

import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #

SOURCES = {
    "bedwars": {
        "name": "Bed Wars",
        "url": "https://hypixel.net/threads/bed-wars-map-rotation-log.4441812/",
    },
    "skywars": {
        "name": "SkyWars",
        "url": "https://hypixel.net/threads/skywars-map-rotation-log.4441814/",
    },
}

# 尝试匹配 hypixel 论坛对脚本UA的拦截：使用真实浏览器 UA
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Connection": "keep-alive",
}

REQUEST_TIMEOUT = 40      # 单次请求超时（秒）
RETRIES = 6               # 失败重试次数（GitHub Actions 出口 IP 偶发被 403，加大重试）
PAGE_SLEEP = 0.35         # 翻页间隔（秒），对论坛友好
MAX_PAGES_LIMIT = 60      # 页数上限保护

# 地图标记图片后缀 -> 标签
TAG_LABELS = {
    "NONE": "普通",
    "NEW": "新地图",
    "EASTER": "复活节",
    "SUMMER": "夏季",
    "HALLOWEEN": "万圣节",
    "CHRISTMAS": "圣诞",
    "LUNAR_NEW_YEAR": "春节",
}

ZERO_WIDTH = "\u200b"

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_FILE = ROOT / "api" / "maps.json"
# 论坛原始内容备份目录（位于 docs/ 之外，不会被部署到 GitHub Pages）
LEGACY_DIR = ROOT / "legacy"
# 北京时间（UTC+8），用于备份文件夹命名
BEIJING_TZ = timezone(timedelta(hours=8))

# 本地/特殊环境可通过 SSL_VERIFY=0 关闭证书校验；CI 默认开启校验。
SSL_VERIFY = os.environ.get("SSL_VERIFY", "1") != "0"


# --------------------------------------------------------------------------- #
# 抓取
# --------------------------------------------------------------------------- #

def fetch_html(session: requests.Session, url: str) -> str:
    """抓取单个页面，失败时重试（含 403/Cloudflare 拦截）。返回 HTML 文本。"""
    last_error = None
    for attempt in range(1, RETRIES + 1):
        try:
            resp = session.get(
                url, headers=HEADERS, timeout=REQUEST_TIMEOUT, verify=SSL_VERIFY
            )
            if resp.status_code == 200:
                text = resp.text
                # Cloudflare 拦截页特征
                if "Cloudflare" in text[:2000] or "Attention Required" in text[:2000]:
                    raise RuntimeError("被 Cloudflare 拦截")
                return text
            # 403/429 多为 Cloudflare 对出口 IP 的临时拦截，退避后重试
            if resp.status_code in (403, 429):
                last_error = RuntimeError(f"HTTP {resp.status_code}（可能被限流/拦截）")
            else:
                last_error = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:  # noqa: BLE001 - 需要捕获所有网络异常以重试
            last_error = exc
        if attempt < RETRIES:
            # 指数退避 + 抖动，给 Cloudflare 解除拦截的时间
            backoff = min(2 ** attempt, 20) + (attempt * 0.5)
            print(
                f"[WARN] 第 {attempt}/{RETRIES} 次抓取失败: {last_error}; "
                f"{backoff:.1f}s 后重试",
                file=sys.stderr,
            )
            time.sleep(backoff)
    raise RuntimeError(f"抓取失败 {url}: {last_error}")


def detect_max_pages(first_html: str) -> int:
    """从页面中的分页链接推断总页数。"""
    numbers = [
        int(n)
        for n in re.findall(r"/page-(\d+)", first_html)
        if n.isdigit()
    ]
    return max([1] + numbers)


# --------------------------------------------------------------------------- #
# 解析
# --------------------------------------------------------------------------- #

def clean_text(text: str) -> str:
    """清理单元格文本：去零宽空格、压缩空白。"""
    text = text.replace(ZERO_WIDTH, "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def cell_info(cell) -> tuple:
    """从一个地图单元格中提取 (地图名, 标记tag)。"""
    # 移除脚本/样式节点，避免其文本内容混入地图名
    for node in cell.select("script, style"):
        node.decompose()
    name = clean_text(cell.get_text(" ", strip=True))

    tag = "NONE"
    for img in cell.select("img.bbImage, div.bbImageWrapper"):
        src = img.get("data-src") or img.get("src") or img.get("title") or ""
        match = re.search(r"\.([A-Z_]+)\.png", src)
        if match:
            tag = match.group(1)
            break
    return name, tag


def parse_current_table(post_soup) -> list:
    """解析置顶主帖的 Current Rotation 表格。

    返回 [(mode_name, [(map_name, tag), ...]), ...]，按表格列展开。
    """
    result = []
    for table in post_soup.select("table"):
        rows = table.select("tr")
        if not rows:
            continue
        headers = [clean_text(c.get_text(" ", strip=True)) for c in rows[0].select("td, th")]
        if not headers or "Rotation" in " ".join(headers):
            # 跳过变更日志表（Entering/Leaving Rotation）
            continue
        for idx, header in enumerate(headers):
            maps = []
            for row in rows[1:]:
                cells = row.select("td")
                if idx >= len(cells):
                    continue
                name, tag = cell_info(cells[idx])
                if name:
                    maps.append((name, tag))
            if maps:
                result.append((header, maps))
        # 当前轮换表通常只有一张，取第一张有效表即可
        if result:
            break
    return result


def parse_change_log(post_soup) -> tuple:
    """解析变更日志表格，返回 (entering列表, leaving列表)。"""
    entering, leaving = [], []
    for table in post_soup.select("table"):
        rows = table.select("tr")
        if not rows:
            continue
        header = clean_text(rows[0].get_text(" ", strip=True))
        if "Entering Rotation" not in header:
            continue
        for row in rows[1:]:
            cells = [clean_text(c.get_text(" ", strip=True)) for c in row.select("td")]
            if len(cells) >= 1 and cells[0]:
                entering.append(cells[0])
            if len(cells) >= 2 and cells[1]:
                leaving.append(cells[1])
    return entering, leaving


def parse_game(game_id: str, cfg: dict, session: requests.Session) -> tuple[dict, list[str]]:
    """抓取并解析单个游戏的全部数据。

    返回 (game_dict, pages_html)：pages_html 为各页的原始 HTML，用于完整备份。
    """
    base_url = cfg["url"]
    first_html = fetch_html(session, base_url)
    max_pages = detect_max_pages(first_html)
    max_pages = min(max_pages, MAX_PAGES_LIMIT)

    pages_html = [first_html]
    for page in range(2, max_pages + 1):
        pages_html.append(fetch_html(session, f"{base_url}page-{page}/"))
        time.sleep(PAGE_SLEEP)

    soup_pages = [BeautifulSoup(html, "html.parser") for html in pages_html]

    # 置顶主帖 = 第一个 message-body，解析当前轮换表
    first_soup = soup_pages[0]
    bodies = first_soup.select("article .message-body")
    if not bodies:
        raise RuntimeError(f"[{game_id}] 未找到主帖内容")
    current_groups = parse_current_table(bodies[0])
    if not current_groups:
        raise RuntimeError(f"[{game_id}] 未能解析当前轮换表")

    # 当前可用地图: name -> {mode, tag}
    current = {}
    for mode, maps in current_groups:
        for name, tag in maps:
            current[name] = {"mode": mode, "tag": tag}

    # 变更日志：遍历所有页、所有回复
    all_entering, all_leaving = [], []
    for soup in soup_pages:
        for body in soup.select("article .message-body"):
            ent, lea = parse_change_log(body)
            all_entering.extend(ent)
            all_leaving.extend(lea)

    # 历史地图 = 进入 ∪ 离开，去重
    historic = set(all_entering) | set(all_leaving)

    # 组装地图列表
    maps = []
    for name, info in current.items():
        maps.append({
            "name": name,
            "available": True,
            "mode": info["mode"],
            "tag": info["tag"],
            "tag_label": TAG_LABELS.get(info["tag"], info["tag"]),
        })
    for name in historic:
        if name in current:
            continue
        maps.append({
            "name": name,
            "available": False,
            "mode": None,
            "tag": None,
            "tag_label": None,
        })

    # 可用优先，再按名称排序（忽略大小写）
    maps.sort(key=lambda m: (not m["available"], m["name"].lower()))

    game = {
        "id": game_id,
        "name": cfg["name"],
        "source": base_url,
        "total": len(maps),
        "available_count": len(current),
        "maps": maps,
    }
    return game, pages_html


# --------------------------------------------------------------------------- #
# 论坛原始内容备份（legacy）
# --------------------------------------------------------------------------- #

def backup_legacy(raw_pages: dict, backup_time: datetime) -> list[str]:
    """把抓取到的论坛原始 HTML 完整备份到 legacy/ 目录。

    目录命名：legacy/YYYY-MM-DD_HHMMSS_<游戏类别>/，时间使用北京时间（UTC+8）。
    每个游戏目录内保存该帖每一页的原始 HTML（page-01.html ...）及一份清单。
    """
    def _rel(path: Path) -> str:
        """尽量返回相对 ROOT 的路径；不在 ROOT 下时回退到绝对路径。"""
        try:
            return str(path.relative_to(ROOT))
        except ValueError:
            return str(path)

    stamp = backup_time.strftime("%Y-%m-%d_%H%M%S")
    written = []
    for game_id, (cfg, pages_html) in raw_pages.items():
        folder = LEGACY_DIR / f"{stamp}_{game_id}"
        folder.mkdir(parents=True, exist_ok=True)
        for idx, html in enumerate(pages_html, start=1):
            path = folder / f"page-{idx:02d}.html"
            path.write_text(html, encoding="utf-8")
            written.append(_rel(path))
        manifest = {
            "game": game_id,
            "game_name": cfg["name"],
            "source": cfg["url"],
            "captured_at_beijing": backup_time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "timezone": "Asia/Shanghai (UTC+8)",
            "page_count": len(pages_html),
            "files": [f"page-{idx:02d}.html" for idx in range(1, len(pages_html) + 1)],
        }
        manifest_path = folder / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        written.append(_rel(manifest_path))
        print(f"[OK] 已备份 {cfg['name']} 原始内容 -> {_rel(folder)}", file=sys.stderr)
    return written


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #

def _load_previous_generated_at() -> str | None:
    """读取现有 API 文件的 generated_at，用于数据无变化时保持文件稳定。"""
    try:
        with OUTPUT_FILE.open("r", encoding="utf-8") as f:
            old = json.load(f)
        return old.get("meta", {}).get("generated_at")
    except (OSError, ValueError, AttributeError):
        return None


def build_payload(previous_generated_at: str | None = None) -> tuple[dict, bool, dict]:
    """构建数据载荷。

    返回 (payload, data_changed, raw_pages)：
      - data_changed 表示 games 数据相较现有文件是否发生实质变化。
      - 数据无变化时沿用旧的 generated_at，保证输出文件字节稳定，
        从而让 git diff 为空，避免每小时产生无意义的提交与 Pages 部署。
      - raw_pages 为 {game_id: (cfg, [每页原始 HTML])}，用于完整备份论坛内容。
    """
    session = requests.Session()
    games = []
    raw_pages = {}
    for game_id, cfg in SOURCES.items():
        print(f"[INFO] 正在抓取 {cfg['name']} ...", file=sys.stderr)
        game, pages_html = parse_game(game_id, cfg, session)
        games.append(game)
        raw_pages[game_id] = (cfg, pages_html)

    # 与现有文件比对 games 部分，判断数据是否实质变化
    data_changed = True
    if previous_generated_at is not None:
        try:
            with OUTPUT_FILE.open("r", encoding="utf-8") as f:
                old_payload = json.load(f)
            if old_payload.get("games") == games:
                data_changed = False
        except (OSError, ValueError, AttributeError):
            pass

    generated_at = (
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if data_changed or previous_generated_at is None
        else previous_generated_at
    )

    payload = {
        "meta": {
            "generated_at": generated_at,
            "description": "Hypixel Bed Wars / SkyWars 地图轮换状态数据源",
            "sources": {gid: cfg["url"] for gid, cfg in SOURCES.items()},
            "legend": {
                "available": "地图位于官方置顶帖 Current Rotation 表格中，当前可用",
                "unavailable": "地图曾出现在轮换变更日志中，当前不在轮换里",
                "tag": "地图标记（新地图 / 季节限定等）",
            },
        },
        "games": games,
    }
    return payload, data_changed, raw_pages


def main() -> int:
    try:
        payload, data_changed, raw_pages = build_payload(_load_previous_generated_at())
    except Exception as exc:  # noqa: BLE001
        # 抓取失败（如 Cloudflare 对 GitHub Actions 出口 IP 临时返回 403）时，
        # 保留已有数据并正常退出，避免每小时定时任务因外部限流而报警失败。
        # 数据文件不改写，git diff 为空，后续提交与部署步骤会自动跳过。
        print(
            f"[WARN] 本次抓取失败，保留已有数据不做更新: {exc}\n"
            f"[INFO] data_changed=false (抓取失败，跳过本次更新)",
            file=sys.stderr,
        )
        return 0

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_FILE.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")

    for game in payload["games"]:
        print(
            f"[OK] {game['name']}: {game['available_count']} 可用 / "
            f"{game['total']} 总计",
            file=sys.stderr,
        )
    print(f"[OK] 已写入 {OUTPUT_FILE}", file=sys.stderr)

    # 抓到新数据时，把论坛原始内容完整备份到 legacy/（北京时间命名）
    if data_changed:
        generated_dt = datetime.strptime(
            payload["meta"]["generated_at"], "%Y-%m-%dT%H:%M:%SZ"
        ).replace(tzinfo=timezone.utc)
        beijing_dt = generated_dt.astimezone(BEIJING_TZ)
        try:
            backup_legacy(raw_pages, beijing_dt)
        except Exception as exc:  # noqa: BLE001 - 备份失败不应影响主数据产出
            print(f"[WARN] 论坛内容备份失败（不影响数据更新）: {exc}", file=sys.stderr)
    else:
        print("[INFO] 数据无变化，跳过论坛内容备份。", file=sys.stderr)

    print(f"[INFO] data_changed={str(data_changed).lower()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
