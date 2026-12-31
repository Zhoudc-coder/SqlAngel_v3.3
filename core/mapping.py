"""本地表结构包。仅声明 dbo 表、字段和关联角色，不接受 SQL 或连接配置。"""

from copy import deepcopy
from . import multi_code as mc

from .binding import DEFAULT_LINKS
from .codes import M2590_ORDER


def builtin_mapping(tables, steps):
    return deepcopy(
        dict(
            tables=tables,
            links=DEFAULT_LINKS,
            bin_steps=steps,
            conversion=[
                dict(title=title, kind=kind, table=table, field=field, anchor=mc.TABLE_ANCHOR[table])
                for title, kind, table, field in (mc.SN48_COLUMN, *mc.OUTPUT_COLUMNS)
                if table
            ],
        )
    )


def identifier(value):
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > 128
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError(f"无效表名或字段名 {value!r}")
    return value


def unique(values):
    seen = set()
    for v in values:
        key = identifier(v).casefold()
        if key in seen:
            raise ValueError(f"名称重复 {v}")
        seen.add(key)


def require(index, table, field):
    if field not in index.get(table, ()) or field in {"JsonData", "TestData"}:
        raise ValueError(f"未注册或不允许读取的列 {table}.{field}")


def compile_mapping(mapping):
    if mapping is None:
        return [], {}, [], [], {}, {}
    if set(mapping) - {"tables", "links", "bin_steps", "conversion"}:
        raise ValueError("结构包只允许 tables、links、bin_steps、conversion")
    tables = deepcopy(mapping["tables"])
    if not isinstance(tables, list) or not tables:
        raise ValueError("表清单不能为空")
    unique(t["name"] for t in tables)
    index = {}
    for t in tables:
        table = t["name"]
        fields = t["fields"]
        if not isinstance(fields, list):
            raise ValueError("fields 应为数组")
        unique(fields)
        index[table] = set(fields)
        if (
            not {"TestTime", "SN"} <= index[table]
            or t.setdefault("sn_field", "SN") != "SN"
            or t.setdefault("time_field", "TestTime") != "TestTime"
        ):
            raise ValueError(f"{table} 当前需要 SN、TestTime 两个公共字段")
        business = t.setdefault(
            "business_fields",
            [f for f in fields if f not in {"SN", "TestTime", "Result", "TestData", "JsonData"}],
        )
        unique(business)
        for f in business:
            require(index, table, f)
    steps = deepcopy(mapping.get("bin_steps", []))
    extra = mapping.get("conversion", [])
    links = deepcopy(mapping.get("links", {}))
    if not links:
        if steps or extra:
            raise ValueError("需先定义 links 主关联")
        return tables, {}, [], [], {}, {}
    master, cs = links["master"], links["cs"]
    for t, c in [(master, cs), (links.get("unbind"), links.get("unbind_cs"))]:
        if t is None and c is None:
            continue
        require(index, t, c)
        if c in ("SN", "TestTime"):
            raise ValueError("CS 关联字段不能为 SN 或 TestTime")
    require(index, master, cs)
    inputs = {"Bracket_SN": (master, ["SN"]), "CS_SN": (master, [cs])}
    anchors = {master: "bracket"}
    columns = mc.OUTPUT_COLUMNS[:2]
    seen = {(master, "SN"), (master, cs)}
    for item in extra:
        kind, t, f, a = (item[k] for k in ("kind", "table", "field", "anchor"))
        require(index, t, f)
        if kind == mc.CA_ARM:
            # 该表 SN 是滑块码。输出按 SNB / SNC 定位，同一物理字段不重复注册。
            if (
                a != "slider"
                or t != mc.CA_MODULE
                or f != mc.CA_ARM
                or (t, f) in seen
                or anchors.setdefault(t, a) != a
            ):
                raise ValueError("P316 必须唯一映射到 CA 模组的 ARM_BASE_M2590P316__Sn")
            inputs[kind] = (t, [f])
            seen.add((t, f))
            columns.extend((f + "_" + pos, kind, t, pos) for pos in mc.CA_POSITIONS)
            continue
        if (
            kind not in mc.CODE_ORDER + M2590_ORDER
            or kind in ("Bracket_SN", "CS_SN")
            or a not in ("cs", "bracket")
            or f in ("SN", "TestTime")
            or (t, f) in seen
        ):
            raise ValueError(f"转换映射无效或重复 {kind} / {t}.{f}")
        seen.add((t, f))
        if anchors.setdefault(t, a) != a or inputs.setdefault(kind, (t, []))[0] != t:
            raise ValueError(f"{kind} 同类码需在同一张表，且每表只能有一个 SN 角色")
        inputs[kind][1].append(f)
        entry = (item.get("title", f), kind, t, f)
        if kind == "SN48":
            columns.insert(0, entry)
        else:
            columns.append(entry)
    if mc.CA_ARM in inputs:
        if (
            inputs.get("Slider_SN") != (mc.CA_CS_TABLE, list(mc.CA_POSITIONS))
            or anchors.get(mc.CA_CS_TABLE) != "cs"
        ):
            raise ValueError("P316 需要 CA_CS 绑码表的 SNB、SNC 两个滑块位置")
    unique(["输入码", *(c[0] for c in columns)])
    names = []
    for n, s in enumerate(steps):
        t = s["table"]
        role = s["key_type"]
        if n == 0 and (t != master or role != "D"):
            raise ValueError("分Bin首步必须是主关联表")
        if t not in index or role not in ("D", "7", "M") or s.setdefault("sn_field", "SN") != "SN":
            raise ValueError(f"分Bin步骤无效 {t}")
        if role == "M":
            if s.get("key_source") not in ("SNB", "SNC") or s.get("key_source") not in names:
                raise ValueError("M 步骤需要前序的 SNB 或 SNC")
        elif anchors.setdefault(t, "bracket" if role == "D" else "cs") != (
            "bracket" if role == "D" else "cs"
        ):
            raise ValueError(f"{t} 的 SN 角色不一致")
        for out in s["outputs"]:
            require(index, t, out["db"])
            names.append(out["name"])
            if out["name"] in ("SNB", "SNC") and role != "7":
                raise ValueError("SNB / SNC 需要来自 CS 关联表")
    unique(["查询码", *names])
    return tables, links, steps, columns, inputs, anchors
