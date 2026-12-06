# Hypixel Map Tracker

一个自动更新的 **Hypixel Bed Wars / SkyWars 地图轮换数据源**。它从 Hypixel 官方论坛的两个地图轮换日志帖子抓取数据，生成格式化的 JSON API，并通过 GitHub Actions 每小时自动更新，同时部署一个可视化的 GitHub Pages 页面。

## 功能特性

- ✅ **数据源**：基于两个官方帖子，标记每张地图**当前是否可用**
  - [Bed Wars Map Rotation Log](https://hypixel.net/threads/bed-wars-map-rotation-log.4441812/)
  - [SkyWars Map Rotation Log](https://hypixel.net/threads/skywars-map-rotation-log.4441814/)
- ✅ **格式化 API**：`api/maps.json`，可用地图排在上方，按游戏分区（Bed Wars / SkyWars）
- ✅ **论坛内容备份**：每次抓到新数据时，把两个帖子的完整原始 HTML 备份到 `legacy/日期_时间_游戏类别/`（北京时间命名），只入库、不部署到 Pages
- ✅ **每小时自动更新**：GitHub Actions `schedule` 定时触发，无需人工干预
- ✅ **GitHub Pages 页面**：可视化展示，支持游戏标签切换、地图搜索、**明/暗主题切换**（偏好自动保存）
- ✅ **仓库保活**：独立工作流每 45~50 天提交一次，防止因 60 天无活动导致定时任务被 GitHub 禁用
- ✅ **健壮性**：抓取失败时不会覆盖已有数据；使用最新版本的 Actions，无过时版本提示

## 在线访问

| 资源 | 地址 |
| --- | --- |
| 展示页面 | https://xiaowangdeqilin.github.io/Hypixel-map-tracker/ |
| 格式化 API (JSON) | https://xiaowangdeqilin.github.io/Hypixel-map-tracker/maps.json |
| API 源文件（仓库内） | [`api/maps.json`](api/maps.json) |

> 若页面尚未显示，请按下方「启用 GitHub Pages」步骤确认 Pages 构建来源已设置为 **GitHub Actions**。

## 数据判定规则

| 状态 | 判定依据 |
| --- | --- |
| `available: true`（当前可用） | 地图出现在官方置顶帖的 **Current Rotation** 表格中 |
| `available: false`（当前不可用） | 地图曾出现在 **Map Rotation** 变更日志（Entering / Leaving Rotation）中，但不在当前轮换表里 |

排序规则：**可用地图优先显示在上方**，其次按地图名称字母序排列。

## API 格式

`api/maps.json` 结构如下：

```json
{
  "meta": {
    "generated_at": "2026-12-02T00:43:09Z",
    "description": "Hypixel Bed Wars / SkyWars 地图轮换状态数据源",
    "sources": {
      "bedwars": "https://hypixel.net/threads/bed-wars-map-rotation-log.4441812/",
      "skywars": "https://hypixel.net/threads/skywars-map-rotation-log.4441814/"
    },
    "legend": { "...": "字段说明" }
  },
  "games": [
    {
      "id": "bedwars",
      "name": "Bed Wars",
      "source": "https://hypixel.net/threads/...4441812/",
      "total": 225,
      "available_count": 56,
      "maps": [
        {
          "name": "Aetius",
          "available": true,
          "mode": "8 Teams (Long & Tactical)",
          "tag": "NONE",
          "tag_label": "普通"
        }
      ]
    }
  ]
}
```

字段说明：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `meta.generated_at` | string | 数据生成时间（UTC，ISO 8601） |
| `games[].id` | string | 游戏标识：`bedwars` / `skywars` |
| `games[].name` | string | 游戏显示名称 |
| `games[].total` | number | 收录地图总数（含历史） |
| `games[].available_count` | number | 当前可用地图数量 |
| `games[].maps[].name` | string | 地图名称 |
| `games[].maps[].available` | boolean | 当前是否可用（置顶轮换表中） |
| `games[].maps[].mode` | string / null | 地图模式分类（如 `4 Teams (Long & Tactical)`）。当前轮换地图均有值；历史地图为 `null`，原因见下方说明 |

> **关于历史地图的 `mode: null`**：官方轮换日志的变更记录表格只有 **Entering Rotation / Leaving Rotation** 两列，只记录地图名称，从不记录地图所属的模式。因此只有出现在置顶帖「Current Rotation」表格中的当前地图才有模式信息；一旦地图离开轮换进入历史，其模式便无从获取（社区 Wiki 数据陈旧不全、Hypixel 公开 API 也不提供地图模式）。页面对此类地图标注为「模式未知 · 历史地图」，而非留空。当前可用地图的模式信息是 100% 完整的。
| `games[].maps[].tag` | string / null | 地图标记原值（`NEW` / `EASTER` / `SUMMER` / `HALLOWEEN` / `CHRISTMAS` / `LUNAR_NEW_YEAR` / `NONE`） |
| `games[].maps[].tag_label` | string / null | 标记的中文说明 |

## 工作原理

```
Hypixel 官方论坛（Bed Wars / SkyWars 轮换日志，各 13 页）
        │  每小时抓取
        ▼
scripts/update_maps.py
        │  解析 Current Rotation + Entering/Leaving 变更日志
        ▼
api/maps.json  ──同步──▶  docs/maps.json
        │                       │
        │ 自动提交              │ 页面读取
        ▼                       ▼
  GitHub 仓库              GitHub Pages 页面
```

1. `scripts/update_maps.py` 抓取两个帖子的全部页面（自动识别页数，带重试与浏览器 UA）。
2. 解析置顶主帖的当前轮换表格，标记 `available: true`；解析全部变更日志补充历史地图，标记 `available: false`。
3. 生成 `api/maps.json`，并同步一份到 `docs/maps.json` 供页面加载。
4. GitHub Actions 提交数据变更并部署 `docs/` 目录到 GitHub Pages。

## 自动更新

工作流文件：[`.github/workflows/update.yml`](.github/workflows/update.yml)

- **触发方式**
  - 定时任务：每小时整点（UTC）自动运行一次（`cron: '0 * * * *'`）
  - 手动触发：在仓库 **Actions** 页面点击 **Run workflow**
  - 推送相关文件到 `main` 分支时触发
- **权限**：`contents: write`（提交数据）、`pages: write` + `id-token: write`（部署页面）
- **Actions 版本**：全部使用当前最新正式版，避免出现「版本过旧 / Node 版本弃用」提示

| Action | 版本 |
| --- | --- |
| `actions/checkout` | v7.0.1 |
| `actions/setup-python` | v7.1.0 |
| `actions/configure-pages` | v6.0.0 |
| `actions/upload-pages-artifact` | v5.0.0 |
| `actions/deploy-pages` | v5.0.1 |

- **按需部署**：只有当地图数据真正发生变化（或手动触发）时才重新部署 Pages，避免每小时重复部署触发 GitHub Pages 的 `Deployment failed, try again later.` 瞬态故障
- **失败兜底**：`deploy-pages` 失败时会自动等待并重试一次；抓取阶段若遇到论坛返回 `403`（Cloudflare 对 Actions 出口 IP 的临时拦截），脚本会保留已有数据并正常退出，不产生无意义提交，也不会让工作流报警失败

> 说明：GitHub 的定时任务在平台高负载时可能延迟数分钟，属正常现象。若仓库连续 60 天无提交活动，GitHub 会暂停所有定时任务——本项目已通过下方「仓库保活」机制自动规避此问题。

## 论坛内容备份（legacy）

每当抓取到新数据（地图轮换发生变化）时，脚本会把两个帖子的**完整原始 HTML** 归档到 `legacy/` 目录，便于追溯论坛内容的历史快照。

- **目录命名**：`legacy/YYYY-MM-DD_HHMMSS_<游戏类别>/`，例如 `legacy/2026-12-06_160723_bedwars/`
- **时间标准**：**北京时间（UTC+8，Asia/Shanghai）**，文件夹名中的时间即北京时间
- **游戏类别**：`bedwars`（Bed Wars）、`skywars`（SkyWars）
- **目录内容**：
  - `page-01.html`、`page-02.html` …… 该帖每一页的完整原始 HTML
  - `manifest.json`：来源链接、抓取时间、页数、文件清单
- **不部署到页面**：`legacy/` 位于 `docs/` 之外，只保存在仓库中，不会出现在 GitHub Pages 展示页面上
- **备份时机**：仅在数据发生变化时创建备份；数据无变化时不会重复归档（与按需提交机制一致）

> 注意：原始 HTML 单份约 12 MB（两个游戏各 13 页）。备份会随每次数据变化累积并存入仓库，属于设计预期。

## 仓库保活

工作流文件：[`.github/workflows/keep-alive.yml`](.github/workflows/keep-alive.yml)

GitHub 会在仓库连续 **60 天没有任何提交**时自动停用所有定时任务（scheduled workflows）。由于 `update.yml` 仅在地图数据发生变化时才提交，长期无轮换变化时仓库可能缺少提交活动。保活工作流用于规避此风险：

- **触发方式**：每 5 天检查一次（UTC 03:00，每月 1/6/11/16/21/26 号），也支持手动触发
- **判断逻辑**：仅当距上一次提交 **≥ 45 天**时才向 [`ACTIVITY_LOG.md`](ACTIVITY_LOG.md) 追加一条时间戳记录并提交；不足 45 天则跳过，不产生无意义提交
- **实际间隔**：因为每 5 天检查一次，实际提交间隔稳定在 **45~50 天**，远低于 60 天限制
- **不会连锁触发**：使用 `GITHUB_TOKEN` 产生的提交不会再次触发 `update.yml` 或其他工作流，因此不会造成重复运行或无限循环
- **权限**：仅需 `contents: write`

| Action | 版本 |
| --- | --- |
| `actions/checkout` | v7.0.1 |

> 阈值与检查频率可在工作流文件的 `env.THRESHOLD_DAYS` 和 `on.schedule.cron` 中调整。

## 启用 GitHub Pages

工作流中的 `actions/configure-pages` 已配置 `enablement: true`，**首次运行时会自动以 GitHub Actions 为来源创建并启用 Pages 站点**，无需手动设置。

- 等待首次工作流运行成功后，即可通过 https://xiaowangdeqilin.github.io/Hypixel-map-tracker/ 访问。
- 如需手动确认，可在仓库 **Settings → Pages** 中查看 **Build and deployment → Source** 是否为 **GitHub Actions**。
- 也可随时在 **Actions** 页面点击 **Run workflow** 手动触发一次更新与部署。

## 本地运行

```bash
# 安装依赖
pip install -r requirements.txt

# 生成数据（写入 api/maps.json）
python scripts/update_maps.py

# 本地查看页面：在 docs/ 目录启动一个静态服务器
cd docs && python -m http.server 8000
# 浏览器打开 http://localhost:8000/
```

> 本地沙箱环境若遇到 SSL 证书校验问题，可使用 `SSL_VERIFY=0 python scripts/update_maps.py` 临时关闭校验。CI 环境默认开启校验。

## 目录结构

```
.
├── .github/workflows/
│   ├── update.yml                 # 每小时自动更新 + 部署工作流
│   └── keep-alive.yml             # 仓库活跃度保活工作流（45~50 天提交一次）
├── scripts/update_maps.py         # 抓取与解析脚本
├── api/maps.json                  # 格式化 API 数据源
├── legacy/                        # 论坛原始 HTML 备份（北京时间命名，不部署到 Pages）
│   └── YYYY-MM-DD_HHMMSS_<game>/  # 每次数据变化时按游戏归档
│       ├── page-01.html ...       # 该帖每一页的完整 HTML
│       └── manifest.json          # 来源、抓取时间、文件清单
├── docs/
│   ├── index.html                 # GitHub Pages 展示页面
│   └── maps.json                  # 页面使用的 API 副本（自动同步）
├── ACTIVITY_LOG.md                # 保活提交记录
├── requirements.txt               # Python 依赖
└── README.md
```
