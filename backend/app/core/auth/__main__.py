"""Local administration. Never accept passwords on the command line or from HTTP setup."""
import argparse
import getpass
import json
import sqlite3
import sys
import warnings
from collections.abc import Sequence
from pathlib import Path

from .storage import Accounts, workspace_database


def _password() -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("新密码（至少 12 个字符）: ")
        if password != getpass.getpass("再次输入密码: "):
            raise ValueError("两次输入的密码不一致。")
        return password


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="管理本机 NovelOS 工作区账号与只读授权")
    parser.add_argument("--database", type=Path, default=workspace_database(), help="与服务一致的业务库路径")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("projects", help="列出可授权的作品 ID 和标题")
    for name, help_text in (
        ("init", "首次启用保护并创建唯一所有者"),
        ("add-reader", "创建只读账号"),
        ("access", "替换读者的全部授权并注销已有会话"),
        ("passwd", "重设密码并注销该账号的全部会话"),
        ("remove-reader", "删除只读账号并撤销其会话和授权"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("username", help="区分大小写的本地账号")
        if name in ("add-reader", "access"):
            grants = command.add_mutually_exclusive_group(required=True)
            grants.add_argument("--novel", action="append", help="作品 ID，可重复指定")
            grants.add_argument("--clear", action="store_true", help="不授权任何作品")
    args = parser.parse_args(argv)
    try:
        store = Accounts(args.database)
        if args.command == "init":
            if store.enabled():
                raise FileExistsError
            store.initialize(args.username, _password())
            print("已启用工作区保护。请刷新 NovelOS 并用所有者账号登录。")
            return 0
        if not store.enabled():
            raise ValueError("当前工作区尚未初始化。")
        if args.command == "projects":
            for novel_id, title in store.projects():
                print(novel_id, json.dumps(title, ensure_ascii=False))
            return 0
        if args.command == "passwd":
            store.change_password(args.username, _password())
        elif args.command == "remove-reader":
            store.remove_reader(args.username)
        else:
            store.set_reader(args.username, args.novel or [],
                             new_password=_password() if args.command == "add-reader" else None)
        print("账号设置已更新。")
        return 0
    except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
        print("已取消。请在支持隐藏输入的本机终端运行。", file=sys.stderr)
    except FileExistsError:
        print("认证目录已存在，不能重复初始化。", file=sys.stderr)
    except sqlite3.IntegrityError:
        print("账号已存在或授权无效。", file=sys.stderr)
    except ValueError as error:
        print(str(error), file=sys.stderr)
    except (OSError, sqlite3.Error):
        print("无法访问工作区或认证存储，请检查路径、版本和文件权限。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
