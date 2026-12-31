# -*- coding: utf-8 -*-
"""为单个项目编译表、码型、转换位置及分Bin查询计划。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # PyInstaller 打包后，--add-data "data:data" 会把数据放到 sys._MEIPASS/data
    _DATA_DIR = Path(getattr(sys, "_MEIPASS", ".")) / "data"
else:
    _DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# 时间范围查询时默认保留的“有用公共字段”（其余公共字段多为冗余/技术字段）
DEFAULT_COMMON_FIELDS = ["SN", "TestTime", "Result"]

# 任何情况下都不导出的字段：TestData/JsonData 是整条记录的 JSON 快照，内容极大，拖慢查询。
EXCLUDED_FIELDS = {"TestData", "JsonData"}


# 清单顺序就是关键模式的导出顺序。P630 在其他表也有同名列，必须同时限定表和字段。
KEY_BIN_GROUPS = (
    (
        "Table_Base触摸屏",
        (
            "CS+Arm_Base_Mid-C",
            "CS+Arm_Base_Mid-D",
            "CS+Arm_Base-A",
            "CS+Arm_Base-B",
            "CS+Arm_Base-E",
            "CS+Arm_Base-F",
        ),
    ),
    (
        "Table_CS模组绑码",
        (
            "Swing_Arm_Mirror_C2177P615-1_A_弧轨厚度",
            "Swing_Arm_C2177P614-1_B_弧轨厚度",
            "Swing_Arm_C2177P614-2_E_弧轨厚度",
            "Swing_Arm_Mirror_C2177P615-2_F_弧轨厚度",
        ),
    ),
    (
        "Table_Base模组绑码",
        (
            "Swing_Arm_Mid_C2177P630-1_C_弧轨厚度",
            "Swing_Arm_Mid_C2177P630-2_D_弧轨厚度",
        ),
    ),
)


def _load(name: str) -> dict:
    p = _DATA_DIR / name
    if not p.exists():
        raise FileNotFoundError(f"缺少数据资产文件：{p}")
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


class Registry:
    def __init__(self, project=None):
        from .codes import CodeRules, presets
        from .mapping import builtin_mapping, compile_mapping
        from .multi_code import CATEGORY_LABELS, CLEAR_LABEL

        self.builtin = project is None or project["mapping"] == "builtin"
        self.m2590 = bool(project and project["mapping"] == "m2590")
        self.codes = CodeRules(project["rules"] if project else presets("p1"))
        self.mapping = (
            builtin_mapping(_load("tables.json"), _load("bin_mapping.json")["steps"])
            if self.builtin
            else _load("m2590.json")
            if self.m2590
            else project["mapping"]
        )
        self.tables, self.links, steps, self.columns, self.inputs, self.anchors = compile_mapping(
            self.mapping
        )
        self.bin_mapping = {"steps": steps}
        self._table_by_name = {t["name"]: t for t in self.tables}
        self.titles = dict(CATEGORY_LABELS)
        self.titles.update({k: k for k in self.codes.order if k not in self.titles})
        self.titles["SN48"] = (
            "明码"
            if self.m2590 or isinstance(self.codes.rules["SN48"]["length"], str)
            else str(self.codes.rules["SN48"]["length"]) + "位SN"
        )
        self.labels = [
            (k, CLEAR_LABEL if k == "SN48" else self.titles[k])
            for k in self.codes.order
            if k in self.inputs and self.codes.rules[k]["length"]
        ]
        self.default_keys = (
            _load("m2590_keys.json")
            if self.m2590
            else (
                [dict(table=t, field=f, anchor="cs") for t, fields in KEY_BIN_GROUPS for f in fields]
                if self.builtin
                else []
            )
        )
        self.key_fields = project.get("key_fields") if project else None
        if self.m2590 and self.key_fields is None:
            self.key_fields = self.default_keys
        self.provisional = self.m2590 and self.key_fields == self.default_keys
        self.guard_codes = (
            self.codes
            if self.m2590
            or (project and project.get("id") == "p2" and self.links.get("master") == "Table_Bracket绑码")
            else None
        )
        self.order = None
        if self.key_fields is not None:
            self.key_plan = self._compile_keys()
        if self.builtin and self.codes.rules["SN48"]["length"]:
            self.columns[0] = (self.titles["SN48"], *self.columns[0][1:])

    def import_aliases(self, aliases):
        result = {k: list(values) for k, values in (aliases or {}).items()}
        from .multi_code import CA_ARM, CA_POSITIONS

        if CA_ARM in dict(self.labels):
            result.setdefault(CA_ARM, []).extend([CA_ARM, *(CA_ARM + "_" + pos for pos in CA_POSITIONS)])
        if self.m2590:
            for kind, (table, fields) in self.inputs.items():
                if kind != CA_ARM and kind in dict(self.labels):
                    result.setdefault(kind, []).extend([kind, *(f for f in fields if f != "SN")])
            result.setdefault("SN48", []).extend(["40位SN", "40位明码", "48位明码"])
        return result

    def key_selection(self):
        if self.key_fields is not None:
            return self.key_fields
        return self.default_keys

    def _compile_keys(self):
        from .mapping import require, unique

        if not self.links or len(self.key_fields) != 12:
            raise ValueError("请配置主关联及完整的 12 项关键字段")
        index = {t["name"]: t["fields"] for t in self.tables}
        groups = {(self.links["master"], "bracket"): []}
        unique(["查询码", *(f["field"] for f in self.key_fields)])
        for i, field in enumerate(self.key_fields):
            t, f, a = (field[k] for k in ("table", "field", "anchor"))
            require(index, t, f)
            if (
                a not in ("bracket", "cs")
                or self.anchors.get(t, a) != a
                or any(s["table"] == t and s["key_type"] == "M" for s in self.bin_mapping["steps"])
            ):
                raise ValueError(f"第 {i + 1} 项 {t} 的关联角色不符，仅支持直接按 Bracket 或 CS 查找")
            groups.setdefault((t, a), []).append((i, dict(db=f, name=f)))
        if len({k[0] for k in groups}) != len(groups):
            raise ValueError("同一张表的关联角色必须一致")
        positions = [i for items in groups.values() for i, _ in items]
        self.order = [positions.index(i) for i in range(12)]
        return [
            dict(
                table=t,
                key_type="D" if a == "bracket" else "7",
                sn_field="SN",
                outputs=[o for _, o in values],
            )
            for (t, a), values in groups.items()
        ]

    def table_names(self) -> list[str]:
        return [t["name"] for t in self.tables]

    def get_table(self, name: str) -> dict | None:
        return self._table_by_name.get(name)

    def useful_fields(self, table: dict, include_all: bool = False) -> list[str]:
        """返回时间范围查询要导出的字段。

        include_all=False：["SN","TestTime","Result"] + 业务字段（推荐，排除冗余）。
        include_all=True ：全部字段。
        """
        if include_all:
            return [f for f in table["fields"] if f not in EXCLUDED_FIELDS]
        fields = [f for f in DEFAULT_COMMON_FIELDS if f in table["fields"]]
        fields += [f for f in table["business_fields"] if f not in fields]
        return [f for f in fields if f not in EXCLUDED_FIELDS]

    # ---- 分Bin 映射的便捷读取 ----

    def bin_steps(self, key_only: bool = False) -> list[dict]:
        """从完整映射生成独立的关键查询计划，不改共享注册表。"""
        steps = self.bin_mapping["steps"]
        if not key_only:
            if not steps:
                raise ValueError("尚未配置完整分Bin映射")
            return steps
        if self.key_fields is not None:
            return self.key_plan
        if not self.builtin:
            raise ValueError("尚未配置关键分Bin字段")
        if not steps or steps[0]["table"] != "Table_Bracket绑码":
            raise ValueError("关键分Bin查询缺少 Bracket 关联映射")
        # 首步只由 resolve_master 读取支架、CS 和时间，不输出任何业务列。
        plan = [dict(steps[0], outputs=[])]
        for table, fields in KEY_BIN_GROUPS:
            matches = [s for s in steps if s["table"] == table]
            if len(matches) != 1 or matches[0]["key_type"] != "7" or matches[0]["sn_field"] != "SN":
                raise ValueError(f"关键分Bin关联映射异常，无法按 CS 查询 {table}")
            source = matches[0]
            registered = (self.get_table(table) or {}).get("fields", [])
            mapped = [o["db"] for o in source["outputs"]]
            outputs = []
            for field in fields:
                if mapped.count(field) != 1 or registered.count(field) != 1:
                    raise ValueError(f"关键分Bin字段缺失或重复，已停止查询 {table}.{field}")
                outputs.append({"db": field, "name": field})
            plan.append(dict(source, outputs=outputs))
        return plan

    def bin_headers(self, include_query_code: bool = True, key_only: bool = False) -> list[str]:
        headers = ["查询码"] if include_query_code else []
        if key_only and self.order is not None:
            return headers + [f["field"] for f in self.key_fields]
        headers.extend(o["name"] for step in self.bin_steps(key_only) for o in step["outputs"])
        return headers


_registry: Registry | None = None


def get_registry() -> Registry:
    global _registry
    if _registry is None:
        _registry = Registry()
    return _registry
