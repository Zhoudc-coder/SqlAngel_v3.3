"""本地项目配置。只有当前项目向旧版工作区提供 connection 引用。"""

from copy import deepcopy
from uuid import uuid4
from .defaults import build_default_config
from core.multi_code import CA_ARM
from core.codes import presets, CodeRules, CODE_ORDER, M2590_ORDER


def new_project(name, pid=None):
    pid = pid or uuid4().hex
    connection = build_default_config()["connection"]
    connection.update(server="", database="", username="", password="")
    if pid == "p2":
        connection["database"] = "M2590"
    return dict(
        id=pid,
        name=name,
        connection=connection,
        rules=presets(pid),
        mapping={"p1": "builtin", "p2": "m2590"}.get(pid),
        key_fields=None,
    )


def active(cfg):
    return next(p for p in cfg["projects"] if p["id"] == cfg["active_project"])


def _upgrade_arm_rule(p):
    # 3.1 / 3.2 的 M2590 配置仅增补一项。保留原有设置和用户自定义映射。
    if p["id"] == "p2" and set(p["rules"]) == set(M2590_ORDER) - {CA_ARM}:
        previous = p["rules"]
        CodeRules({**previous, CA_ARM: dict(length=0, suffix="")})
        p["rules"] = {**previous, CA_ARM: presets("p2")[CA_ARM]}
        try:
            CodeRules(p["rules"])
        except ValueError:
            # 旧规则已占用 5 尾，不能更改原来的码型归属。
            p["rules"][CA_ARM] = dict(length=0, suffix="")


def _upgrade_second(p):
    # v3.0 未设置结构的项目二才自动启用新模板，绝不覆盖导入过的结构。
    if p["id"] != "p2" or p["mapping"] is not None or p.get("key_fields") is not None:
        return
    if p["connection"].get("database", "").strip().casefold() not in ("", "m2590"):
        return
    if p["rules"] == presets("legacy_p2"):
        rules = presets("p2")
    elif set(p["rules"]) == set(CODE_ORDER):
        # 已手改过的码型（包括主动停用）按原岗位迁移，新增两类保持停用。
        rules = {k: dict(length=0, suffix="") for k in M2590_ORDER if k != CA_ARM}
        old_order = [k for k in M2590_ORDER if k != CA_ARM]
        for old, new in zip(CODE_ORDER, old_order[:10] + ["Sink_Floor_SN"], strict=True):
            rules[new] = p["rules"][old]
    else:
        return
    p["mapping"] = "m2590"
    p["rules"] = rules
    if not p["connection"]["database"].strip():
        p["connection"]["database"] = "M2590"


def normalize(cfg):
    cfg = deepcopy(cfg)
    if "projects" not in cfg:
        if cfg.get("schema_version", 1) != 1 or "active_project" in cfg:
            raise ValueError("缺少项目清单，已停止加载")
        first = new_project("项目一", "p1")
        first["connection"] = cfg["connection"]
        cfg.update(schema_version=2, projects=[first, new_project("项目二", "p2")], active_project="p1")
    if cfg.get("schema_version") != 2:
        raise ValueError("不支持的项目配置版本")
    ids = set()
    names = set()
    for p in cfg["projects"]:
        pid = p["id"]
        name = p["name"].strip()
        if (
            not isinstance(pid, str)
            or not pid
            or pid in ids
            or not name
            or len(name) > 48
            or any(ord(x) < 32 for x in name)
            or name.casefold() in names
        ):
            raise ValueError("项目名称或标识为空、重复或无效（名称最多 48 字）")
        ids.add(pid)
        names.add(name.casefold())
        p["name"] = name
        if not isinstance(p["connection"], dict) or not {"server", "database"} <= p["connection"].keys():
            raise ValueError(f"{name} 缺少独立连接配置")
        _upgrade_second(p)
        _upgrade_arm_rule(p)
        if pid != "p2" and p["mapping"] == "m2590":
            raise ValueError("M2590 预设仅适用于项目二")
        if pid != "p1" and p["mapping"] == "builtin":
            raise ValueError("其他项目需显式导入自己的表结构")
    if cfg["active_project"] not in ids:
        raise ValueError("当前项目不存在，已停止加载。请检查 active_project")
    cfg["connection"] = active(cfg)["connection"]
    return cfg
