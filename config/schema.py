# -*- coding: utf-8 -*-
"""config.json 的加载 / 保存 / 校验。

config.json 与程序同目录；不存在时由 app.py 用默认值生成。
旧版配置作为项目一读取，保存时原子升级。
"""

from __future__ import annotations

import copy
import tempfile
import os
from .projects import normalize
import json
from pathlib import Path

from .defaults import build_default_config


def _deep_merge(defaults: dict, loaded: dict) -> dict:
    """用 loaded 覆盖 defaults，缺失的键沿用默认值（递归到 dict）。"""
    out = copy.deepcopy(defaults)
    for k, v in loaded.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _coerce(cfg: dict) -> dict:
    """类型兜底，防止手改 config.json 写错类型导致运行时报错。"""
    conn = cfg.setdefault("connection", {})
    app = cfg.setdefault("app", {})

    def as_int(d, key, default):
        try:
            d[key] = int(d.get(key, default))
        except (TypeError, ValueError):
            d[key] = default

    def as_bool(d, key, default):
        raw = d.get(key, default)
        if isinstance(raw, str):
            d[key] = raw.strip().lower() in ("1", "true", "yes", "on", "是")
        else:
            d[key] = bool(raw)

    def as_str(d, key, default):
        if d.get(key) is None:
            d[key] = default
        else:
            d[key] = str(d[key])

    as_str(conn, "driver", "ODBC Driver 18 for SQL Server")
    as_str(conn, "server", "127.0.0.1")
    as_str(conn, "database", "")
    as_str(conn, "username", "")
    as_str(conn, "password", "")
    as_int(conn, "port", 1433)
    as_int(conn, "connect_timeout", 15)
    as_bool(conn, "trusted_connection", False)
    as_bool(conn, "encrypt", False)
    as_bool(conn, "trust_server_certificate", True)

    as_str(app, "output_dir", "")
    as_int(app, "max_rows", 0)
    as_str(app, "time_save_dir", "")
    as_int(app, "query_timeout", 600)
    as_bool(app, "include_query_code", True)
    as_bool(app, "time_query_include_all", False)
    as_str(app, "date_epoch", "1900-01-01")
    return cfg


def load_config(path: Path) -> dict:
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            loaded = json.load(f)
    else:
        loaded = {}
    cfg = normalize(_deep_merge(build_default_config(), loaded))
    for p in cfg["projects"]:
        c = p["connection"]
        if not isinstance(c["server"], str) or not isinstance(c["database"], str):
            raise ValueError("服务器和数据库名称必须是字符串")
        _coerce({"connection": c, "app": cfg["app"]})
    return cfg


def save_config(cfg: dict, path: Path) -> None:
    data = normalize(cfg)
    data.pop("connection")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
