#!/usr/bin/env python3
"""
微信公众号文章 → NotebookLM 自动化流水线

功能：
    1. 管理 wechat-article-exporter Docker 服务
    2. 微信扫码登录获取认证（auth-key 有效期约4天）
    3. 搜索指定公众号
    4. 批量下载文章（Markdown/HTML/Text/JSON）
    5. 合并为带目录的 Markdown 文件
    6. 通过 nlm CLI 导入到指定 NotebookLM 笔记本

用法：
    # 首次使用：先登录保存认证
    python wechat_article_pipeline.py --login-only

    # 下载公众号文章并导入 NotebookLM
    python wechat_article_pipeline.py "公众号名称" --notebook <notebook_id>

    # 下载最近50篇
    python wechat_article_pipeline.py "公众号名称" --notebook <notebook_id> --max-articles 50

    # 只下载到本地文件，不导入 NotebookLM
    python wechat_article_pipeline.py "公众号名称" --output ./articles.md

    # 下载为 HTML 格式
    python wechat_article_pipeline.py "公众号名称" --notebook <notebook_id> --format html

依赖：
    - Docker & Docker Compose
    - Python 3.8+
    - requests (pip install requests)
    - nlm CLI (NotebookLM MCP 已配置)
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import requests

# ==================== 配置 ====================
BASE_URL = "http://localhost:3001"
AUTH_KEY_FILE = Path.home() / ".wechat_article_authkey"
DEFAULT_DOWNLOAD_DIR = Path("./downloads")
PAGE_SIZE = 20  # 微信接口每页最大数量

# ==================== 颜色输出 ====================
class Colors:
    OK = "\033[92m"
    WARN = "\033[93m"
    ERR = "\033[91m"
    INFO = "\033[94m"
    BOLD = "\033[1m"
    END = "\033[0m"


def ok(msg): print(f"{Colors.OK}✓{Colors.END} {msg}")
def warn(msg): print(f"{Colors.WARN}⚠{Colors.END} {msg}")
def err(msg): print(f"{Colors.ERR}✗{Colors.END} {msg}")
def info(msg): print(f"{Colors.INFO}ℹ{Colors.END} {msg}")
def bold(msg): print(f"{Colors.BOLD}{msg}{Colors.END}")


# ==================== Docker 管理 ====================
def ensure_docker_running():
    """确保 wechat-article-exporter 服务在运行"""
    info("检查 wechat-article-exporter 服务...")
    try:
        resp = requests.get(BASE_URL, timeout=5)
        if resp.status_code == 200:
            ok("服务已运行")
            return True
    except requests.exceptions.ConnectionError:
        pass

    info("服务未运行，尝试启动 Docker 容器...")
    compose_file = Path(__file__).parent / "docker-compose.yml"
    if not compose_file.exists():
        err(f"找不到 {compose_file}，请确保 docker-compose.yml 与脚本在同一目录")
        sys.exit(1)

    result = subprocess.run(
        ["docker", "compose", "-f", str(compose_file), "up", "-d"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        err("启动 Docker 容器失败")
        print(result.stderr)
        sys.exit(1)

    # 等待服务就绪
    for i in range(30):
        try:
            resp = requests.get(BASE_URL, timeout=2)
            if resp.status_code == 200:
                ok("服务已启动")
                time.sleep(2)  # 再稍等确保完全就绪
                return True
        except requests.exceptions.ConnectionError:
            pass
        time.sleep(1)

    err("服务启动超时，请检查 Docker 日志")
    sys.exit(1)


# ==================== 认证管理 ====================
class AuthManager:
    def __init__(self):
        self.session = requests.Session()
        self.auth_key = None

    def load_auth_key(self):
        """从本地文件加载 auth-key"""
        if AUTH_KEY_FILE.exists():
            try:
                data = json.loads(AUTH_KEY_FILE.read_text())
                self.auth_key = data.get("auth_key")
                return self.auth_key
            except (json.JSONDecodeError, KeyError):
                pass
        return None

    def save_auth_key(self, auth_key):
        """保存 auth-key 到本地文件"""
        AUTH_KEY_FILE.write_text(json.dumps({
            "auth_key": auth_key,
            "saved_at": datetime.now().isoformat()
        }))
        os.chmod(AUTH_KEY_FILE, 0o600)

    def verify_auth_key(self, auth_key=None):
        """验证 auth-key 是否有效"""
        key = auth_key or self.auth_key
        if not key:
            return False
        resp = self.session.get(
            f"{BASE_URL}/api/public/v1/authkey",
            headers={"X-Auth-Key": key},
            timeout=10
        )
        if resp.status_code == 200:
            data = resp.json()
            return data.get("code") == 0
        return False

    def login(self):
        """执行完整的微信扫码登录流程"""
        bold("\n" + "=" * 50)
        bold("微信扫码登录")
        bold("=" * 50)

        sid = str(uuid.uuid4())

        # 1. 开始登录会话
        info("启动登录会话...")
        resp = self.session.post(f"{BASE_URL}/api/web/login/session/{sid}", timeout=30)
        if resp.status_code != 200:
            err(f"启动登录失败: {resp.status_code}")
            return False

        # 2. 获取二维码
        info("获取登录二维码...")
        resp = self.session.get(f"{BASE_URL}/api/web/login/getqrcode", timeout=30)
        if resp.status_code != 200:
            err(f"获取二维码失败: {resp.status_code}")
            return False

        # 保存并打开二维码
        qr_path = Path("/tmp/wechat_login_qr.png")
        qr_path.write_bytes(resp.content)

        # 在 macOS 上自动打开图片
        if sys.platform == "darwin":
            subprocess.run(["open", str(qr_path)])
            info("二维码图片已打开，请使用微信扫码")
        else:
            info(f"二维码已保存到: {qr_path}")
            info("请使用微信扫描该二维码")

        bold("\n📱 请使用微信扫描打开的二维码，并在手机上确认登录...")
        info("提示：如果二维码图片是空白的，请直接访问 http://localhost:3001 在浏览器中扫码")

        # 3. 轮询扫码状态（同时尝试 bizlogin）
        info("等待扫码确认...")
        for i in range(180):  # 最多轮询 3 分钟
            # 轮询 scan 状态
            try:
                resp = self.session.get(f"{BASE_URL}/api/web/login/scan", timeout=30)
                if resp.status_code == 200:
                    data = resp.json()
                    status = data.get("status")
                    if status == 1 and i % 10 == 0:
                        info("已扫码，等待手机上确认...")
            except Exception:
                pass

            # 尝试 bizlogin（扫码确认后 bizlogin 才会成功）
            try:
                resp = self.session.post(f"{BASE_URL}/api/web/login/bizlogin", timeout=30)
                if resp.status_code == 200:
                    data = resp.json()
                    # bizlogin 成功时返回 {nickname, avatar, expires}
                    if "nickname" in data or "err" not in data:
                        ok("扫码确认成功")
                        break
                    # 如果还在等待，err 可能是"登录失败，请稍后重试"
            except Exception:
                pass

            if i % 10 == 0 and i > 0:
                info(f"仍在等待... ({i//2}s)")
            time.sleep(2)
        else:
            err("扫码超时，请重新运行脚本")
            return False

        # 4. 提取 auth-key
        auth_key = self.session.cookies.get("auth-key")
        if not auth_key:
            # 尝试从响应 headers 的 set-cookie 中提取
            for header, value in resp.headers.items():
                if header.lower() == "set-cookie" and "auth-key" in value:
                    match = re.search(r"auth-key=([^;]+)", value)
                    if match:
                        auth_key = match.group(1)
                        break

        if not auth_key:
            err("无法获取 auth-key")
            return False

        self.auth_key = auth_key
        self.save_auth_key(auth_key)
        ok(f"登录成功，auth-key 已保存到 {AUTH_KEY_FILE}")
        ok("auth-key 有效期约4天，过期后需重新登录")
        return True

    def ensure_authenticated(self):
        """确保已认证，如未认证则执行登录流程"""
        # 先尝试加载已有的 auth-key
        if self.load_auth_key():
            info("发现已保存的 auth-key，验证中...")
            if self.verify_auth_key():
                ok("auth-key 有效")
                return True
            warn("auth-key 已过期或无效")

        # 需要重新登录
        return self.login()

    def api_get(self, path, params=None, use_auth=True):
        """发送 GET 请求（自动携带 auth-key）"""
        headers = {}
        if use_auth and self.auth_key:
            headers["X-Auth-Key"] = self.auth_key
        return self.session.get(f"{BASE_URL}{path}", params=params, headers=headers, timeout=30)


# ==================== 公众号与文章操作 ====================
CHOICE_EXIT_CODE = 2  # 需要用户选择时的退出码

def search_account(auth, keyword, auto_select=False, choice=None):
    """搜索公众号"""
    info(f'搜索公众号: \"{keyword}\"...')
    resp = auth.api_get("/api/public/v1/account", params={"keyword": keyword, "size": 5})
    if resp.status_code != 200:
        err(f"搜索失败: {resp.status_code}")
        return None

    data = resp.json()
    if data.get("base_resp", {}).get("ret") != 0:
        err(f"搜索失败: {data.get('base_resp', {}).get('err_msg')}")
        return None

    accounts = data.get("list", [])
    if not accounts:
        warn(f'未找到匹配 "{keyword}" 的公众号')
        return None

    # 显示搜索结果
    bold("\n搜索结果:")
    for i, acc in enumerate(accounts, 1):
        nickname = acc.get("nickname", "未知")
        alias = acc.get("alias", "")
        signature = acc.get("signature", "")[:40]
        print(f"  {i}. {nickname} (@{alias})")
        if signature:
            print(f"     简介: {signature}...")

    # 如果只有一个结果，直接使用
    if len(accounts) == 1:
        acc = accounts[0]
        ok(f"选择公众号: {acc['nickname']}")
        return acc

    # 如果指定了 choice，直接使用
    if choice is not None:
        if 1 <= choice <= len(accounts):
            acc = accounts[choice - 1]
            ok(f"使用预设选择公众号: {acc['nickname']}")
            return acc
        else:
            err(f"预设选择 {choice} 超出范围 (1-{len(accounts)})")
            return None

    # 自动选择模式（非交互式）
    if auto_select:
        acc = accounts[0]
        ok(f"自动选择第一个匹配公众号: {acc['nickname']}")
        return acc

    # 检测是否处于非交互式环境
    if not sys.stdin.isatty():
        bold("\n⚠️  检测到非交互式环境，无法进行选择")
        info("请使用 --choice <序号> 参数指定选择，或添加 --auto-select 自动选择第一个")
        # 以特殊退出码退出，让外部程序捕获选项列表
        sys.exit(CHOICE_EXIT_CODE)

    # 多个结果，让用户选择
    while True:
        try:
            choice = input("\n请选择要下载的公众号 (1-{}, 0=取消): ".format(len(accounts)))
            idx = int(choice)
            if idx == 0:
                return None
            if 1 <= idx <= len(accounts):
                acc = accounts[idx - 1]
                ok(f"选择公众号: {acc['nickname']}")
                return acc
        except ValueError:
            pass
        warn("无效输入，请重新选择")


def fetch_articles(auth, fakeid, keyword=None, max_articles=None):
    """分页获取文章列表"""
    info("获取文章列表...")
    articles = []
    begin = 0

    while True:
        params = {
            "fakeid": fakeid,
            "begin": begin,
            "size": PAGE_SIZE,
        }
        if keyword:
            params["keyword"] = keyword

        resp = auth.api_get("/api/public/v1/article", params=params)
        if resp.status_code != 200:
            err(f"获取文章列表失败: {resp.status_code}")
            break

        data = resp.json()
        if data.get("base_resp", {}).get("ret") != 0:
            err(f"获取文章列表失败: {data.get('base_resp', {}).get('err_msg')}")
            break

        batch = data.get("articles", [])
        if not batch:
            break

        articles.extend(batch)
        begin += len(batch)
        print(f"  已获取 {len(articles)} 篇文章...", end="\r")

        if max_articles and len(articles) >= max_articles:
            articles = articles[:max_articles]
            break

        # 如果这一页没满，说明已经到末尾了
        if len(batch) < PAGE_SIZE:
            break

        time.sleep(0.5)  # 避免请求过快

    print()  # 换行
    ok(f"共获取 {len(articles)} 篇文章")
    return articles


def download_article(auth, article_url, fmt="markdown"):
    """下载单篇文章内容"""
    params = {
        "url": article_url,
        "format": fmt,
    }
    resp = auth.api_get("/api/public/v1/download", params=params)
    if resp.status_code != 200:
        return None
    return resp.text


def format_article_line(index, article, max_title_len=50):
    """格式化单行文章信息"""
    title = article.get("title", "无标题")
    create_time = article.get("create_time", 0)
    date_str = ""
    if create_time:
        date_str = datetime.fromtimestamp(create_time).strftime("%Y-%m-%d")
    return f"  {index:>3}. [{date_str}] {title[:max_title_len]}{'...' if len(title) > max_title_len else ''}"


def preview_articles(articles, limit=10):
    """预览文章列表"""
    total = len(articles)
    bold(f"\n📋 文章列表预览（共 {total} 篇）:")
    for i, art in enumerate(articles[:limit], 1):
        print(format_article_line(i, art))
    if total > limit:
        print(f"  ... 还有 {total - limit} 篇")


def filter_by_date(articles, since=None, until=None):
    """按日期范围过滤文章"""
    since_ts = datetime.strptime(since, "%Y-%m-%d").timestamp() if since else 0
    until_ts = datetime.strptime(until, "%Y-%m-%d").timestamp() + 86400 if until else float("inf")
    return [a for a in articles if since_ts <= a.get("create_time", 0) <= until_ts]


def filter_by_keyword(articles, keyword):
    """按关键词过滤文章（标题+摘要）"""
    kw = keyword.lower()
    return [a for a in articles if kw in a.get("title", "").lower() or kw in a.get("digest", "").lower()]


def parse_selection(input_str, total):
    """解析用户输入的选择，如 '1,3,5-10,15'"""
    selected = set()
    parts = input_str.replace("，", ",").split(",")
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            try:
                start, end = part.split("-", 1)
                start, end = int(start.strip()), int(end.strip())
                for i in range(start, end + 1):
                    if 1 <= i <= total:
                        selected.add(i)
            except ValueError:
                continue
        else:
            try:
                idx = int(part)
                if 1 <= idx <= total:
                    selected.add(idx)
            except ValueError:
                continue
    return sorted(selected)


def select_articles_interactive(articles):
    """交互式选择要下载的文章"""
    total = len(articles)
    preview_articles(articles)

    while True:
        bold("\n📥 请选择下载方式:")
        print(f"  1. 全部下载 ({total} 篇)")
        print("  2. 按日期范围筛选")
        print("  3. 按关键词筛选")
        print("  4. 手动选择（输入序号，如 1,3,5-10）")
        print("  5. 取消下载")

        choice = input("\n> 请输入选项 (1-5): ").strip()

        if choice == "1":
            return articles

        elif choice == "2":
            since = input("  起始日期 (YYYY-MM-DD, 回车=不限制): ").strip() or None
            until = input("  结束日期 (YYYY-MM-DD, 回车=不限制): ").strip() or None
            filtered = filter_by_date(articles, since, until)
            if not filtered:
                warn("筛选结果为空，请调整日期范围")
                continue
            print(f"\n  筛选出 {len(filtered)} 篇文章:")
            for i, art in enumerate(filtered[:5], 1):
                print(format_article_line(i, art))
            if len(filtered) > 5:
                print(f"  ... 还有 {len(filtered) - 5} 篇")
            confirm = input(f"\n  确认下载这 {len(filtered)} 篇? (y/n): ").strip().lower()
            if confirm in ("y", "yes", "是"):
                return filtered
            continue

        elif choice == "3":
            keyword = input("  请输入关键词: ").strip()
            if not keyword:
                warn("关键词不能为空")
                continue
            filtered = filter_by_keyword(articles, keyword)
            if not filtered:
                warn("筛选结果为空，请尝试其他关键词")
                continue
            print(f"\n  筛选出 {len(filtered)} 篇文章:")
            for i, art in enumerate(filtered[:5], 1):
                print(format_article_line(i, art))
            if len(filtered) > 5:
                print(f"  ... 还有 {len(filtered) - 5} 篇")
            confirm = input(f"\n  确认下载这 {len(filtered)} 篇? (y/n): ").strip().lower()
            if confirm in ("y", "yes", "是"):
                return filtered
            continue

        elif choice == "4":
            sel_str = input(f"  请输入要下载的序号 (1-{total}, 如 1,3,5-10): ").strip()
            indices = parse_selection(sel_str, total)
            if not indices:
                warn("没有选择任何文章")
                continue
            filtered = [articles[i - 1] for i in indices]
            print(f"\n  选择了 {len(filtered)} 篇文章:")
            for i, art in enumerate(filtered, 1):
                print(format_article_line(i, art))
            confirm = input(f"\n  确认下载这 {len(filtered)} 篇? (y/n): ").strip().lower()
            if confirm in ("y", "yes", "是"):
                return filtered
            continue

        elif choice == "5":
            info("已取消下载")
            return []

        else:
            warn("无效选项，请重新输入")


def download_articles(auth, articles, fmt="markdown", download_dir=None):
    """批量下载文章"""
    if download_dir:
        download_dir = Path(download_dir)
        download_dir.mkdir(parents=True, exist_ok=True)

    results = []
    total = len(articles)

    for i, article in enumerate(articles, 1):
        title = article.get("title", f"文章_{i}")
        link = article.get("link", "")
        if not link:
            warn(f"[{i}/{total}] 文章无链接，跳过: {title}")
            continue

        print(f"  下载 [{i}/{total}] {title[:40]}...", end="\r")

        content = download_article(auth, link, fmt)
        if content is None:
            warn(f"[{i}/{total}] 下载失败: {title}")
            continue

        data = {
            "title": title,
            "author": article.get("author_name", ""),
            "create_time": article.get("create_time", 0),
            "link": link,
            "content": content,
        }
        results.append(data)

        # 保存到本地文件（如果指定了目录）
        if download_dir:
            safe_title = re.sub(r'[\\/:*?"<>|]', "_", title)[:80]
            ext = {"html": "html", "markdown": "md", "text": "txt", "json": "json"}.get(fmt, "md")
            filepath = download_dir / f"{i:03d}_{safe_title}.{ext}"
            filepath.write_text(content, encoding="utf-8")

        time.sleep(0.3)  # 控制下载频率

    print()  # 换行
    ok(f"成功下载 {len(results)}/{total} 篇文章")
    return results


# ==================== 合并与格式化 ====================
def merge_articles(articles_data, account_info, fmt="markdown"):
    """将多篇文章合并为带目录的 Markdown 文件"""
    if not articles_data:
        return ""

    account_name = account_info.get("nickname", "未知公众号")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    lines = []

    # 标题
    lines.append(f"# {account_name} - 文章合集")
    lines.append("")

    # 元信息
    lines.append("> **导出时间**: {}".format(now))
    lines.append("> **文章来源**: {}".format(account_name))
    lines.append("> **文章数量**: {} 篇".format(len(articles_data)))
    lines.append("")

    # 目录
    lines.append("## 目录")
    lines.append("")
    for i, art in enumerate(articles_data, 1):
        title = art.get("title", f"文章_{i}")
        anchor = re.sub(r'[^\w\u4e00-\u9fff\s-]', "", title).strip().replace(" ", "-")[:30]
        lines.append(f"{i}. [{title}](#{anchor})")
    lines.append("")
    lines.append("---")
    lines.append("")

    # 文章内容
    for i, art in enumerate(articles_data, 1):
        title = art.get("title", f"文章_{i}")
        author = art.get("author", "")
        create_time = art.get("create_time", 0)
        link = art.get("link", "")
        content = art.get("content", "")

        # 文章标题（作为锚点）
        anchor = re.sub(r'[^\w\u4e00-\u9fff\s-]', "", title).strip().replace(" ", "-")[:30]
        lines.append(f'<a id="{anchor}"></a>')
        lines.append(f"## {title}")
        lines.append("")

        # 文章元信息
        meta_parts = []
        if author:
            meta_parts.append(f"作者: {author}")
        if create_time:
            dt = datetime.fromtimestamp(create_time).strftime("%Y-%m-%d")
            meta_parts.append(f"发布时间: {dt}")
        if link:
            meta_parts.append(f"[原文链接]({link})")

        if meta_parts:
            lines.append("> " + " | ".join(meta_parts))
            lines.append("")

        # 文章内容
        lines.append(content)
        lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines)


# ==================== NotebookLM 导入 ====================
def import_to_notebooklm(notebook_id, title, content):
    """通过 nlm CLI 导入到 NotebookLM"""
    info(f'导入到 NotebookLM 笔记本 "{notebook_id}"...')

    # 检查 nlm 是否可用
    result = subprocess.run(["nlm", "--version"], capture_output=True, text=True)
    if result.returncode != 0:
        err("nlm CLI 未安装或未配置")
        return False

    # 构建命令
    cmd = [
        "nlm", "source", "add", notebook_id,
        "--text", content,
        "--title", title,
        "--wait",
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        err("导入 NotebookLM 失败")
        print(result.stderr)
        return False

    ok("导入成功")
    print(result.stdout)
    return True


# ==================== 主流程 ====================
def main():
    parser = argparse.ArgumentParser(
        description="微信公众号文章 → NotebookLM 自动化流水线",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 首次使用，先登录保存认证
  python wechat_article_pipeline.py --login-only

  # 交互式选择文章下载并导入 NotebookLM
  python wechat_article_pipeline.py "半佛仙人" --notebook abc123

  # 下载全部文章
  python wechat_article_pipeline.py "半佛仙人" --notebook abc123 --all

  # 按日期范围下载
  python wechat_article_pipeline.py "半佛仙人" --notebook abc123 --since 2025-01-01 --until 2025-06-30

  # 按关键词筛选下载
  python wechat_article_pipeline.py "半佛仙人" --notebook abc123 --search-keyword "养生"

  # 下载最近50篇，保存到本地
  python wechat_article_pipeline.py "半佛仙人" --max-articles 50 --output ./articles.md

  # 下载 HTML 格式并导入
  python wechat_article_pipeline.py "罗辑思维" --notebook abc123 --format html
        """
    )
    parser.add_argument("keyword", nargs="?", help="公众号名称/关键词")
    parser.add_argument("--notebook", "-n", help="NotebookLM 笔记本 ID")
    parser.add_argument("--output", "-o", help="保存到本地文件路径（不导入 NotebookLM）")
    parser.add_argument("--max-articles", "-m", type=int, help="最多下载的文章数量")
    parser.add_argument("--format", "-f", default="markdown",
                        choices=["html", "markdown", "text", "json"],
                        help="下载格式 (默认: markdown)")
    parser.add_argument("--download-dir", "-d", help="单独保存每篇文章的目录")
    parser.add_argument("--login-only", action="store_true",
                        help="仅执行登录流程，保存 auth-key")
    parser.add_argument("--no-docker", action="store_true",
                        help="跳过 Docker 检查（假设服务已在其他地方运行）")
    parser.add_argument("--all", "-a", action="store_true",
                        help="下载全部文章（跳过交互选择）")
    parser.add_argument("--since", help="起始日期 (YYYY-MM-DD)")
    parser.add_argument("--until", help="结束日期 (YYYY-MM-DD)")
    parser.add_argument("--search-keyword", "-k", help="文章标题关键词筛选")
    parser.add_argument("--auto-select", action="store_true",
                        help="搜索到多个公众号时自动选择第一个（非交互式）")
    parser.add_argument("--choice", type=int,
                        help="搜索到多个公众号时，直接选择第 N 个（1开始）")

    args = parser.parse_args()

    # 仅登录模式
    if args.login_only:
        auth = AuthManager()
        if auth.ensure_authenticated():
            ok("登录完成，可以开始下载文章了")
            sys.exit(0)
        else:
            sys.exit(1)

    # 检查必要参数
    if not args.keyword:
        err("请提供公众号名称/关键词，或使用 --login-only 仅登录")
        parser.print_help()
        sys.exit(1)

    if not args.notebook and not args.output:
        err("请指定 --notebook 或 --output，否则下载的文章无处保存")
        parser.print_help()
        sys.exit(1)

    # 1. 确保 Docker 服务运行
    if not args.no_docker:
        ensure_docker_running()

    # 2. 认证
    auth = AuthManager()
    if not auth.ensure_authenticated():
        sys.exit(1)

    # 3. 搜索公众号
    account = search_account(auth, args.keyword, auto_select=args.auto_select, choice=args.choice)
    if not account:
        sys.exit(1)

    # 4. 获取文章列表
    articles = fetch_articles(auth, account["fakeid"], max_articles=args.max_articles)
    if not articles:
        warn("没有找到文章")
        sys.exit(0)

    # 5. 选择要下载的文章
    if args.all or (args.since or args.until or args.search_keyword):
        # 命令行指定了过滤条件，直接应用
        filtered = articles
        if args.since or args.until:
            filtered = filter_by_date(filtered, args.since, args.until)
        if args.search_keyword:
            filtered = filter_by_keyword(filtered, args.search_keyword)
        if not filtered:
            warn("过滤后没有匹配的文章")
            sys.exit(0)
        ok(f"筛选出 {len(filtered)} 篇文章")
        articles = filtered
    elif args.max_articles:
        # 指定了数量限制，直接下载前 N 篇
        pass
    else:
        # 交互式选择
        articles = select_articles_interactive(articles)
        if not articles:
            sys.exit(0)

    # 6. 下载文章
    downloaded = download_articles(
        auth, articles,
        fmt=args.format,
        download_dir=args.download_dir
    )
    if not downloaded:
        err("没有成功下载任何文章")
        sys.exit(1)

    # 6. 合并
    bold("\n合并文章...")
    merged = merge_articles(downloaded, account, fmt=args.format)

    # 7. 保存到本地
    if args.output:
        output_path = Path(args.output)
        output_path.write_text(merged, encoding="utf-8")
        ok(f"合并文件已保存: {output_path.absolute()}")

    # 8. 导入 NotebookLM
    if args.notebook:
        title = f"{account['nickname']} - 文章合集 ({datetime.now().strftime('%Y-%m-%d')})"
        success = import_to_notebooklm(args.notebook, title, merged)
        if not success:
            # 如果导入失败，尝试保存到临时文件
            fallback = Path(f"./{account['nickname']}_fallback.md")
            fallback.write_text(merged, encoding="utf-8")
            info(f"内容已保存到临时文件: {fallback.absolute()}")
            sys.exit(1)

    bold("\n🎉 全部完成！")


if __name__ == "__main__":
    main()
