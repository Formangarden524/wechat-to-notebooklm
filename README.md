# wechat-to-notebooklm

一键下载微信公众号文章并导入 NotebookLM 的 Kimi Skill / Python 自动化流水线。
> 萤火虫书友会@秋哥开发

> 本项目解决的核心痛点：微信公众号文章无法直接批量导出，手动复制粘贴效率极低。通过 Docker 化的微信文章导出服务 + Python 自动化脚本，实现从"搜索公众号 → 筛选文章 → 批量下载 → 合并整理 → 导入 NotebookLM"的全流程自动化。

---

## 📦 功能特性

| 功能 | 说明 |
|------|------|
| 🔐 **微信扫码登录** | 自动打开二维码，微信扫码获取 auth-key（有效期约4天） |
| 🔍 **公众号搜索** | 按名称搜索公众号，支持多结果选择和自动匹配 |
| 📄 **文章列表获取** | 分页拉取公众号全部历史文章 |
| 🎯 **智能筛选** | 支持日期范围、关键词、手动序号选择、全部下载四种模式 |
| 💾 **多格式下载** | Markdown / HTML / Text / JSON 四种格式可选 |
| 📑 **合并整理** | 多篇文章自动合并为带目录的 Markdown 合集文件 |
| 🤖 **NotebookLM 导入** | 通过 `nlm` CLI 自动导入指定笔记本，支持等待处理完成 |
| 🐳 **Docker 管理** | 自动检测并启动 `wechat-article-exporter` 服务 |

---

## 🏗️ 技术架构

```
┌─────────────────────────────────────────────────────────────┐
│                     用户层 (User Layer)                      │
│  Kimi Skill 触发 / 命令行参数 / 交互式菜单                    │
└──────────────────────┬──────────────────────────────────────┘
                       │
┌──────────────────────▼──────────────────────────────────────┐
│                  应用层 (Application)                        │
│  wechat_article_pipeline.py                                  │
│  ├── AuthManager          认证管理 (登录/验票/保存)          │
│  ├── search_account()     公众号搜索                         │
│  ├── fetch_articles()     文章列表分页获取                   │
│  ├── download_articles()  批量下载                          │
│  ├── merge_articles()     合并为带目录 Markdown              │
│  └── import_to_notebooklm() nlm CLI 导入                    │
└──────────────────────┬──────────────────────────────────────┘
                       │ HTTP API
┌──────────────────────▼──────────────────────────────────────┐
│                  服务层 (Service Layer)                      │
│  wechat-article-exporter (Docker)                            │
│  ├── 微信扫码认证接口                                        │
│  ├── 公众号搜索接口                                          │
│  ├── 文章列表接口                                            │
│  └── 文章下载接口 (格式转换)                                 │
└─────────────────────────────────────────────────────────────┘
```

### 核心技术栈

- **wechat-article-exporter**：基于微信网页版的 Docker 化文章导出服务（[jooooock/wechat-article-exporter](https://github.com/jooooock/wechat-article-exporter)）
- **Python 3.8+**：主流程脚本
- **requests**：HTTP 客户端调用 wechat-article-exporter API
- **nlm CLI**：NotebookLM MCP 提供的命令行工具
- **Docker & Docker Compose**：服务容器化管理

---

## 📋 前置依赖

- [Docker](https://docs.docker.com/get-docker/) & Docker Compose
- [Python 3.8+](https://www.python.org/downloads/)
- `requests` 库：`pip install requests`
- `nlm` CLI（NotebookLM MCP 已配置时自动可用）
- `docker-compose.yml`（配置 `wechat-article-exporter` 服务，需与脚本同目录）

### docker-compose.yml 示例

```yaml
services:
  wechat-article-exporter:
    image: jooooock/wechat-article-exporter:latest
    ports:
      - "3001:3001"
    volumes:
      - ./downloads:/app/downloads
    restart: unless-stopped
```

---

## 🚀 快速开始

### 步骤 1：首次登录（保存认证）

```bash
python scripts/wechat_article_pipeline.py --login-only
```

- 脚本自动打开二维码图片
- 使用**微信扫码**并在手机上确认登录
- `auth-key` 自动保存到 `~/.wechat_article_authkey`（有效期约 4 天）

### 步骤 2：下载文章并导入 NotebookLM

```bash
# 交互式选择文章（推荐首次使用）
python scripts/wechat_article_pipeline.py "公众号名称" --notebook <notebook_id>

# 下载全部文章
python scripts/wechat_article_pipeline.py "半佛仙人" --notebook abc123 --all

# 按日期范围 + 关键词筛选
python scripts/wechat_article_pipeline.py "半佛仙人" --notebook abc123 \
  --since 2025-01-01 --search-keyword "养生"

# 仅下载到本地，不导入 NotebookLM
python scripts/wechat_article_pipeline.py "半佛仙人" \
  --max-articles 50 --output ./articles.md

# 下载 HTML 格式
python scripts/wechat_article_pipeline.py "罗辑思维" --notebook abc123 --format html
```

---

## 📖 完整命令参数

| 参数 | 简写 | 说明 |
|------|------|------|
| `keyword` | - | 公众号名称/关键词（必填，--login-only 除外） |
| `--notebook` | `-n` | NotebookLM 笔记本 ID |
| `--output` | `-o` | 保存到本地文件路径（不导入 NotebookLM） |
| `--max-articles` | `-m` | 最多下载的文章数量 |
| `--format` | `-f` | 下载格式：`markdown`/`html`/`text`/`json`（默认 markdown） |
| `--download-dir` | `-d` | 单独保存每篇文章的目录 |
| `--login-only` | - | 仅执行登录流程，保存 auth-key |
| `--no-docker` | - | 跳过 Docker 检查（假设服务已在其他地方运行） |
| `--all` | `-a` | 下载全部文章（跳过交互选择） |
| `--since` | - | 起始日期 `YYYY-MM-DD` |
| `--until` | - | 结束日期 `YYYY-MM-DD` |
| `--search-keyword` | `-k` | 文章标题关键词筛选 |

---

## 🔄 交互式选择流程

当未使用 `--all` 或过滤参数时，脚本提供交互式菜单：

```
📥 请选择下载方式:
  1. 全部下载 (N 篇)
  2. 按日期范围筛选
  3. 按关键词筛选
  4. 手动选择（输入序号，如 1,3,5-10）
  5. 取消下载
```

---

## 📄 文章合并格式

下载的文章合并为带目录的 Markdown 文件：

```markdown
# 公众号名称 - 文章合集

> **导出时间**: 2026-05-15 10:00:00
> **文章来源**: 公众号名称
> **文章数量**: 10 篇

## 目录
1. [文章标题一](#文章标题一)
2. [文章标题二](#文章标题二)
...

---

<a id="文章标题一"></a>
## 文章标题一

> 作者: XXX | 发布时间: 2026-01-01 | [原文链接](https://mp.weixin.qq.com/...)

（正文内容）

---
```

---

## 🔒 安全说明

- `auth-key` 文件权限设置为 `0o600`（仅所有者可读写）
- 微信扫码登录在本地完成，token 不通过网络传输
- 所有 API 调用均通过本地 `localhost:3001` 进行

---

## 🛠️ 故障排查

| 问题 | 解决方案 |
|------|---------|
| 服务未启动 | 脚本自动尝试 `docker compose up -d`，或手动运行 |
| auth-key 过期 | 重新执行 `--login-only` 扫码登录 |
| 二维码空白 | 访问 `http://localhost:3001` 在浏览器中扫码 |
| nlm CLI 未找到 | 确认 NotebookLM MCP 已正确配置 |
| 下载失败 | 检查文章链接是否有效，或降低下载频率 |

---

## 🧩 作为 Kimi Skill 使用

将本仓库内容放置到项目目录的 `.agents/skills/wechat-to-notebooklm/` 下：

```
your-project/
└── .agents/skills/wechat-to-notebooklm/
    ├── SKILL.md
    └── scripts/
        └── wechat_article_pipeline.py
```

**触发词**：
- "微信文章下载"
- "公众号文章导入 notebooklm"
- "批量下载公众号文章"
- "wechat 文章转 notebooklm"

Kimi 会自动加载 `SKILL.md` 中的工作流指导并执行脚本。

---

## 📜 许可证

MIT License

---

**Made with ❤️ by [Formangarden524](https://github.com/Formangarden524)**
