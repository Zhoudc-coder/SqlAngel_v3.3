"""维护人员在打包前离线更新一个验证值。密码只从交互终端读取。"""

from __future__ import annotations
import argparse
import getpass
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import credentials


def rotate(scope):
    if scope not in ("login", "project"):
        raise ValueError("密码类别错误")
    records = credentials.read_records()
    if not credentials.check_password(getpass.getpass("当前密码："), records[scope]):
        raise ValueError("当前密码错误，未更改。")
    password = getpass.getpass("新密码：")
    if not password.strip() or len(password.encode("utf-16-le")) > 512:
        raise ValueError("新密码不能为空或超出 256 个 UTF-16 单元。")
    if password != getpass.getpass("再次输入新密码："):
        raise ValueError("两次密码不一致，未更改。")
    other = "login" if scope == "project" else "project"
    if credentials.check_password(password, records[other]):
        raise ValueError("登录与项目配置须使用不同密码。")
    records[scope] = credentials.encode(password)
    dest = credentials.RECORDS_PATH
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        path.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
        os.replace(path, dest)
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scope", choices=("login", "project"))
    args = p.parse_args()
    if not sys.stdin.isatty():
        sys.exit("请在交互终端中运行。")
    try:
        rotate(args.scope)
    except (ValueError, OSError, EOFError, KeyError, TypeError) as exc:
        sys.exit(f"无法更改密码。{exc}")
    print("验证值已更新。打包版请重新构建并分发。")
