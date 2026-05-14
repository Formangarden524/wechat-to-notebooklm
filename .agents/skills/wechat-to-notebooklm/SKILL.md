---
name: wechat-to-notebooklm
description: "一键下载微信公众号文章并导入 NotebookLM。触发词：微信文章下载、公众号文章导入notebooklm、wechat文章转notebooklm、批量下载公众号、公众号文章合集。当用户需要将微信公众号文章批量下载并导入 NotebookLM 分析时使用。支持微信扫码登录、公众号搜索、文章筛选（日期/关键词/手动选择）、多格式下载（Markdown/HTML/Text/JSON）、合并为带目录的合集文件、自动导入 NotebookLM 笔记本。"
---

# 微信公众号文章 → NotebookLM 自动化流水线

## 概述

通过 `wechat-article-exporter` Docker 服务批量下载公众号文章，合并为带目录的 Markdown 合集，自动导入指定 NotebookLM 笔记本。

## 前置依赖

- Docker & Docker Compose
- Python 3.8+
- `requests` 库 (`pip install requests`)
- `nlm` CLI (NotebookLM MCP 已配置)
- `docker-compose.yml` 需与脚本同目录（配置 `wechat-article-exporter` 服务）

## 脚本位置

`scripts/wechat_article_pipeline.py`

## 核心用法

### 首次使用：登录保存认证

```bash
python scripts/wechat_article_pipeline.py --login-only
```

- 自动打开二维码图片，使用微信扫码确认
- `auth-key` 保存到 `~/.wechat_article_authkey`，有效期约 4 天

### 交互式选择文章并导入 NotebookLM

```bash
python scripts/wechat_article_pipeline.py "公众号名称" --notebook <notebook_id>
```

- 搜索公众号 → 获取文章列表 → 交互式选择 → 下载合并 → 导入 NotebookLM

### 命令行参数速查

| 参数 | 说明 |
|------|------|
| `keyword` | 公众号名称/关键词 |
| `--notebook, -n` | NotebookLM 笔记本 ID |
| `--output, -o` | 保存到本地文件路径（不导入 NotebookLM） |
| `--max-articles, -m` | 最多下载的文章数量 |
| `--format, -f` | 下载格式：`markdown`/`html`/`text`/`json`（默认 markdown） |
| `--download-dir, -d` | 单独保存每篇文章的目录 |
| `--login-only` | 仅执行登录流程 |
| `--no-docker` | 跳过 Docker 检查 |
| `--all, -a` | 下载全部文章（跳过交互选择） |
| `--since` | 起始日期 `YYYY-MM-DD` |
| `--until` | 结束日期 `YYYY-MM-DD` |
| `--search-keyword, -k` | 文章标题关键词筛选 |

### 常用示例

```bash
# 下载全部文章到 NotebookLM
python scripts/wechat_article_pipeline.py "半佛仙人" --notebook abc123 --all

# 按日期范围+关键词筛选
python scripts/wechat_article_pipeline.py "半佛仙人" --notebook abc123 --since 2025-01-01 --search-keyword "养生"

# 下载最近50篇，仅保存本地
python scripts/wechat_article_pipeline.py "半佛仙人" --max-articles 50 --output ./articles.md

# 下载 HTML 格式并导入
python scripts/wechat_article_pipeline.py "罗辑思维" --notebook abc123 --format html
```

## 交互式选择流程

当未使用 `--all` 或过滤参数时，脚本提供交互式菜单：

1. **全部下载** — 下载当前列表所有文章
2. **按日期范围筛选** — 输入起止日期
3. **按关键词筛选** — 输入标题/摘要关键词
4. **手动选择** — 输入序号，支持范围如 `1,3,5-10`
5. **取消下载**

## 文章合并格式

下载的文章合并为带目录的 Markdown 文件：

- 顶部：公众号名称、导出时间、文章数量
- 目录：每篇文章带锚点链接
- 正文：每篇文章含标题、作者、发布时间、原文链接、正文内容
- 文章间用 `---` 分隔

## NotebookLM 导入

通过 `nlm source add` CLI 命令导入：

```bash
nlm source add <notebook_id> --text "<merged_content>" --title "<公众号名> - 文章合集 (YYYY-MM-DD)" --wait
```

## 故障排查

| 问题 | 解决方案 |
|------|---------|
| 服务未启动 | 脚本自动尝试 `docker compose up -d`，或手动运行 |
| auth-key 过期 | 重新执行 `--login-only` 扫码登录 |
| 二维码空白 | 访问 `http://localhost:3001` 在浏览器中扫码 |
| nlm CLI 未找到 | 确认 NotebookLM MCP 已正确配置 |
| 下载失败 | 检查文章链接是否有效，或降低下载频率 |

## 安全说明

- `auth-key` 文件权限设置为 `0o600`（仅所有者可读写）
- 微信扫码登录在本地完成，token 不通过网络传输
