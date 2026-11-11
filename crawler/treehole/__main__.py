"""运行：uv run python -m crawler.treehole login。"""

import argparse
import getpass
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from .client import Client, LoginError, load_session, save_session, session_path
from .threads import comments, post, search_threads, thread


def main():
    parser = argparse.ArgumentParser(description="树洞本地认证（不连接 AllinOne 网页登录）")
    parser.add_argument("command", choices=[
        "login", "whoami", "logout", "search", "post", "comments", "thread", "collect",
    ])
    parser.add_argument("keyword", nargs="?", help="search 的关键词")
    parser.add_argument("--page", type=int, default=1)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--max-comments", type=int, default=40)
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    try:
        path = session_path()
        if args.command == "logout":
            path.unlink(missing_ok=True)
            print("已清除本地会话（不会撤销服务端会话）。")
            return 0
        client = Client()
        if args.command not in ("login", "logout"):
            client.token = load_session(path)
            if not client.token:
                raise LoginError("尚无本地会话，请先运行 login。")
            if client.status().get("success") is not True:
                raise LoginError("会话已失效或仍需验证，请运行 login。")
            if args.command in ("search", "collect"):
                if not args.keyword:
                    raise LoginError("请提供搜索关键词。")
                if args.command == "search":
                    result = client.search(args.keyword, page=args.page, limit=args.limit)
                else:
                    result = search_threads(client, args.keyword, args.limit, args.max_comments)
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command in ("post", "comments", "thread"):
                try:
                    pid = int(args.keyword or "")
                except ValueError:
                    raise LoginError("请提供有效帖子 ID。") from None
                if args.command == "post":
                    result = post(client, pid)
                elif args.command == "comments":
                    result = comments(client, pid, args.max_comments)
                else:
                    result = thread(client, pid, args.max_comments)
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print("登录态有效。")
            return 0
        username = os.getenv("TREEHOLE_USERNAME") or input("学号：").strip()
        password = getpass.getpass("密码（不显示）：")
        if not username or not password:
            raise LoginError("学号和密码不能为空。")
        token = client.login(username, password)
        save_session(path, token)
        print("登录成功，会话已保存。请运行 whoami 验证。")
        return 0
    except (LoginError, KeyError, ValueError, OSError):
        import sys
        error = sys.exc_info()[1]
        print(str(error) if isinstance(error, LoginError)
              else "配置或会话文件无效，请按 README 检查 .env 与本地会话。")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\n已取消。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
