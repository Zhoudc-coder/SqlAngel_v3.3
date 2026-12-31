# -*- coding: utf-8 -*-
"""多码转换：在多类码之间互相转换。

下面的常量是项目一内置模板。运行时由项目注册表提供实际码型、表及字段。通过 Bracket_SN / CS_SN 两个“锚”把分散在各表中的码关联起来：
  - Table_Bracket绑码：SN=Bracket_SN(D结尾)，CS中支撑_Sn=CS_SN(7结尾)，及各类 Bracket_* 业务码；
  - Table_CA_CS绑码：SN=CS_SN(7结尾)，SNB/SNC=Slider_SN(M结尾)；
  - Table_CS模组绑码：SN=CS_SN(7结尾)，及 Swing_Arm / Arm_Base / Swing_Arm_Mirror 业务码；
  - Table_浮板绑码：SN=Bracket_SN(D结尾)，SN_Floor_L/R=Sink_Floor_SN(18位 A/B结尾)；
  - Table_搓动码绑码：SN=Bracket_SN(D结尾)，明码=48位SN。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .storage import RowStore
from db.connection import CODE_LOOKUP_SCAN_BATCH_SIZE, DbClient, read_latest_rows
from db.selection import Conflict, select_latest, timestamp

from .binding import Binding, check_unbind, key_of, read_for, recheck, resolve_master

ProgressFn = Callable[[int, int, str], None]

BRACKET_TABLE = "Table_Bracket绑码"
CUODONG_TABLE = "Table_搓动码绑码"
CA_CS_TABLE = "Table_CA_CS绑码"
CA_MODULE = "Table_CA模组绑码"
CA_ARM = "ARM_BASE_M2590P316__Sn"
CA_POSITIONS = ("SNB", "SNC")
CLEAR_LABEL = "明码（AH_SN，48位SN）"
CS_MODULE_TABLE = "Table_CS模组绑码"
FUBAN_TABLE = "Table_浮板绑码"

# 表 → 主键锚类型（"bracket"=Bracket_SN，"cs"=CS_SN）
TABLE_ANCHOR = {
    BRACKET_TABLE: "bracket",
    CUODONG_TABLE: "bracket",
    CA_CS_TABLE: "cs",
    CS_MODULE_TABLE: "cs",
    FUBAN_TABLE: "bracket",
}

# 输出列顺序（固定；48位SN 勾选时排最前）
# 每项 (表头, 类别key, 表, 字段)；表为 None 表示直接用锚值("bracket"/"cs")
OUTPUT_COLUMNS = [
    ("Bracket_SN", "Bracket_SN", None, "bracket"),
    ("CS_SN", "CS_SN", None, "cs"),
    ("SNB", "Slider_SN", CA_CS_TABLE, "SNB"),
    ("SNC", "Slider_SN", CA_CS_TABLE, "SNC"),
    (
        "Bracket_MD_S_C2177P602__Sn",
        "Bracket_MD_S_C2177P602__Sn",
        BRACKET_TABLE,
        "Bracket_MD_S_C2177P602__Sn",
    ),
    (
        "Bracket_TB_S_C2177P603__Sn",
        "Bracket_TB_S_C2177P603__Sn",
        BRACKET_TABLE,
        "Bracket_TB_S_C2177P603__Sn",
    ),
    (
        "Bracket_TB_N_C2177P605__Sn",
        "Bracket_TB_N_C2177P605__Sn",
        BRACKET_TABLE,
        "Bracket_TB_N_C2177P605__Sn",
    ),
    ("Swing_Arm_C2177P614-2__Sn", "Swing_Arm_C2177P614", CS_MODULE_TABLE, "Swing_Arm_C2177P614-2__Sn"),
    ("Arm_Base_C2177P606-2__Sn", "Arm_Base_C2177P606", CS_MODULE_TABLE, "Arm_Base_C2177P606-2__Sn"),
    (
        "Swing_Arm_Mirror_C2177P615-2__Sn",
        "Swing_Arm_Mirror_C2177P615",
        CS_MODULE_TABLE,
        "Swing_Arm_Mirror_C2177P615-2__Sn",
    ),
    (
        "Swing_Arm_Mirror_C2177P615-1__Sn",
        "Swing_Arm_Mirror_C2177P615",
        CS_MODULE_TABLE,
        "Swing_Arm_Mirror_C2177P615-1__Sn",
    ),
    ("Arm_Base_C2177P606-1__Sn", "Arm_Base_C2177P606", CS_MODULE_TABLE, "Arm_Base_C2177P606-1__Sn"),
    ("Swing_Arm_C2177P614-1__Sn", "Swing_Arm_C2177P614", CS_MODULE_TABLE, "Swing_Arm_C2177P614-1__Sn"),
    ("SN_Floor_L", "Sink_Floor_SN", FUBAN_TABLE, "SN_Floor_L"),
    ("SN_Floor_R", "Sink_Floor_SN", FUBAN_TABLE, "SN_Floor_R"),
]

# 48位SN 列（勾选时排最前）
SN48_COLUMN = ("48位SN", "SN48", CUODONG_TABLE, "明码")

# 输入类别：类别key -> (表, 搜索字段列表)
INPUT_CATEGORIES = {
    "Bracket_SN": (BRACKET_TABLE, ["SN"]),
    "CS_SN": (BRACKET_TABLE, ["CS中支撑_Sn"]),
    "SN48": (CUODONG_TABLE, ["明码"]),
    "Slider_SN": (CA_CS_TABLE, ["SNB", "SNC"]),
    "Bracket_MD_S_C2177P602__Sn": (BRACKET_TABLE, ["Bracket_MD_S_C2177P602__Sn"]),
    "Bracket_TB_S_C2177P603__Sn": (BRACKET_TABLE, ["Bracket_TB_S_C2177P603__Sn"]),
    "Bracket_TB_N_C2177P605__Sn": (BRACKET_TABLE, ["Bracket_TB_N_C2177P605__Sn"]),
    "Swing_Arm_C2177P614": (CS_MODULE_TABLE, ["Swing_Arm_C2177P614-2__Sn", "Swing_Arm_C2177P614-1__Sn"]),
    "Arm_Base_C2177P606": (CS_MODULE_TABLE, ["Arm_Base_C2177P606-2__Sn", "Arm_Base_C2177P606-1__Sn"]),
    "Swing_Arm_Mirror_C2177P615": (
        CS_MODULE_TABLE,
        ["Swing_Arm_Mirror_C2177P615-2__Sn", "Swing_Arm_Mirror_C2177P615-1__Sn"],
    ),
    "Sink_Floor_SN": (FUBAN_TABLE, ["SN_Floor_L", "SN_Floor_R"]),
}

# 类别显示名（勾选列表顺序）
CATEGORY_LABELS = [
    ("SN48", "48位SN"),
    ("Bracket_SN", "Bracket_SN"),
    ("CS_SN", "CS_SN"),
    ("Slider_SN", "Slider_SN"),
    ("Bracket_MD_S_C2177P602__Sn", "Bracket_MD_S_C2177P602__Sn"),
    ("Bracket_TB_S_C2177P603__Sn", "Bracket_TB_S_C2177P603__Sn"),
    ("Bracket_TB_N_C2177P605__Sn", "Bracket_TB_N_C2177P605__Sn"),
    ("Swing_Arm_C2177P614", "Swing_Arm_C2177P614"),
    ("Arm_Base_C2177P606", "Arm_Base_C2177P606"),
    ("Swing_Arm_Mirror_C2177P615", "Swing_Arm_Mirror_C2177P615"),
    ("Sink_Floor_SN", "Sink_Floor_SN"),
]

# 表头别名（导入时识别列）
CATEGORY_ALIASES = {
    "SN48": ["48位SN", "明码", "AH_SN", CLEAR_LABEL, "产品序列号", "Serial Number", "48位"],
    "Bracket_SN": [
        "Bracket_SN",
        "bracket sn",
        "Bracket SN",
        "Bracket",
        "bracket",
        "支架SN",
        "支架序列号",
    ],
    "CS_SN": ["CS_SN", "cs sn", "CS SN", "CS中支撑_Sn", "CS_Sn", "CS", "cs", "CS序列号"],
    "Slider_SN": ["Slider_SN", "SNB", "SNC"],
    "Bracket_MD_S_C2177P602__Sn": ["Bracket_MD_S_C2177P602__Sn"],
    "Bracket_TB_S_C2177P603__Sn": ["Bracket_TB_S_C2177P603__Sn"],
    "Bracket_TB_N_C2177P605__Sn": ["Bracket_TB_N_C2177P605__Sn"],
    "Swing_Arm_C2177P614": [
        "Swing_Arm_C2177P614-2__Sn",
        "Swing_Arm_C2177P614-1__Sn",
        "Swing_Arm_C2177P614",
    ],
    "Arm_Base_C2177P606": ["Arm_Base_C2177P606-2__Sn", "Arm_Base_C2177P606-1__Sn", "Arm_Base_C2177P606"],
    "Swing_Arm_Mirror_C2177P615": [
        "Swing_Arm_Mirror_C2177P615-2__Sn",
        "Swing_Arm_Mirror_C2177P615-1__Sn",
        "Swing_Arm_Mirror_C2177P615",
    ],
    "Sink_Floor_SN": ["Sink_Floor_SN", "SN_Floor_L", "SN_Floor_R"],
}

# 识别顺序（表头识别优先级）
CODE_ORDER = [
    "SN48",
    "Bracket_SN",
    "CS_SN",
    "Slider_SN",
    "Bracket_MD_S_C2177P602__Sn",
    "Bracket_TB_S_C2177P603__Sn",
    "Bracket_TB_N_C2177P605__Sn",
    "Swing_Arm_C2177P614",
    "Arm_Base_C2177P606",
    "Swing_Arm_Mirror_C2177P615",
    "Sink_Floor_SN",
]

# 9 位码结尾字符 -> 类别
_SUFFIX_MAP = {
    "D": "Bracket_SN",
    "7": "CS_SN",
    "M": "Slider_SN",
    "E": "Bracket_MD_S_C2177P602__Sn",
    "C": "Bracket_TB_S_C2177P603__Sn",
    "B": "Bracket_TB_N_C2177P605__Sn",
    "H": "Swing_Arm_C2177P614",
    "9": "Arm_Base_C2177P606",
    "I": "Swing_Arm_Mirror_C2177P615",
}


def detect_code_type_by_value(code: str) -> str | None:
    """按码特征（长度/结尾字符）判断码类别。"""
    c = (code or "").strip()
    n = len(c)
    if n == 48:
        return "SN48"
    if n == 18 and c[-1].upper() in ("A", "B"):
        return "Sink_Floor_SN"
    if n == 9:
        return _SUFFIX_MAP.get(c[-1].upper())
    return None


def detect_code_type_by_header(headers, sn_aliases=None):
    """按列标题识别码类别，返回 (列索引, 类别key, 表头) 或 None。"""
    aliases = {k: list(v) for k, v in CATEGORY_ALIASES.items()}
    if sn_aliases:
        for kind in sn_aliases:
            extra = sn_aliases.get(kind) or []
            for a in extra:
                a = str(a).strip()
                if a and a.lower() not in {str(x).lower() for x in aliases.get(kind, [])}:
                    aliases.setdefault(kind, []).append(a)
    for kind in dict.fromkeys([*CODE_ORDER, *aliases]):
        alias_set = {str(a).strip().lower() for a in aliases.get(kind, []) if str(a).strip()}
        for i, h in enumerate(headers):
            if h is not None and str(h).strip().lower() in alias_set:
                return i, kind, str(h).strip()
    return None


@dataclass(slots=True)
class _Conversion(Binding):
    category: str = ""
    slider: str = ""
    records: dict = field(default_factory=dict)


def _arm_inputs(items, read, rules):
    """先从 P316 定位 V 码。该表的 SN 不能直接用于 CS 或 Bracket 查询。"""
    for x, row in read_for(
        items, read, CA_MODULE, CA_ARM, lambda x: x.code if x.category == CA_ARM else "", ["SN", CA_ARM]
    ):
        if not row:
            x.fail(f"{CA_MODULE}.{CA_ARM} 未找到该码", "未命中")
            continue
        x.note("P316反查滑块", row)
        slider = key_of(row, "SN")
        if rules.detect(slider) != "Slider_SN":
            x.fail("P316 对应滑块为空或不符合项目码型，已停止关联", "关联冲突")
            continue
        x.slider = slider


def _arm_ownership(read, hits):
    """对实际命中的 P316 批量复核滑块及零件归属，防止旧 CS 串入其他产品的零件。"""
    keys = {k: None for k, r in hits.items() if key_of(r, CA_ARM)}
    if not keys:
        return {}
    errors = {}
    owners = {}
    for pos in CA_POSITIONS:
        rows, failed = read(CA_CS_TABLE, pos, keys, ["SN", *CA_POSITIONS, "TestTime"])
        errors.update(failed)
        for slider, row in rows.items():
            owners.setdefault(slider, []).append(row)
    parts = dict.fromkeys(key_of(hits[k], CA_ARM) for k in keys)
    origins, failed = read(CA_MODULE, CA_ARM, parts, ["SN", CA_ARM, "TestTime"])
    checks = {}
    for slider in keys:
        part = key_of(hits[slider], CA_ARM)
        row, note = select_latest(owners.get(slider, []), CA_CS_TABLE)
        error = errors.get(slider) or failed.get(part)
        if not error and isinstance(note, Conflict):
            error = note
        if not error and (not row or key_of(origins.get(part, {}), "SN") != slider):
            error = "P316 与滑块的最新归属不一致或无法核实"
        checks[slider] = row, error
    return checks


def _arm_outputs(items, read, rules, selected, verify):
    """同一批次合并查询两侧的 CA 记录，回填时严格保留 SNB/SNC 原位置。"""
    pending = []
    keys = {}
    for x in items:
        if x.error or (not selected and x.category != CA_ARM):
            continue
        bridge = x.records.get(CA_CS_TABLE, {})
        positions = {}
        for pos in CA_POSITIONS:
            key = key_of(bridge, pos)
            if not key or (not selected and key != x.slider):
                continue
            if rules.detect(key) != "Slider_SN":
                x.missing.append(pos + " 不符合滑块码规则，已停止该位置的 CA 关联")
                continue
            positions[pos] = key
        if x.category == CA_ARM and x.slider not in positions.values():
            x.fail("最新 CS 关联已不含原滑块，无法确认 P316 归属", "关联冲突")
            continue
        if not positions:
            continue
        if len(set(positions.values())) != len(positions):
            x.notes.append("SNB 与 SNC 为同一滑块，请核对位置")
        keys.update(dict.fromkeys(positions.values()))
        pending.append((x, positions))
    if not keys:
        return
    hits, failures = read(CA_MODULE, "SN", keys, ["SN", CA_ARM, "TestTime"])
    checks = _arm_ownership(read, hits) if verify else {}
    for x, positions in pending:
        result = {}
        for pos, key in positions.items():
            if key in failures:
                x.fail(failures[key])
                break
            row = hits.get(key)
            if not row:
                x.missing.append(f"{pos} 缺少 CA 模组记录")
                continue
            if key in checks:
                owner, issue = checks[key]
                if issue or key_of(owner, "SN") != x.cs or key_of(owner, pos) != key:
                    x.missing.append(f"{pos} 关联冲突，已留空：" + str(issue or "滑块已改绑或位置改变"))
                    continue
            x.note("CA模组_" + pos, row)
            result[pos] = key_of(row, CA_ARM)
        if x.error:
            continue
        if x.category == CA_ARM and not any(
            key == x.slider and result.get(pos, "").casefold() == x.code.casefold()
            for pos, key in positions.items()
        ):
            x.fail("原滑块最新 CA 记录与输入 P316 不一致，已停止追溯", "关联冲突")
            continue
        x.records[CA_MODULE] = result


def locate(items, read, inputs, anchors):
    """各安装位置都查，时间优先。禁止把旧输入码填回到新行。"""
    groups = {}
    for x in items:
        if not x.error:
            groups.setdefault("Slider_SN" if x.category == CA_ARM else x.category, []).append(x)
    for category, group in groups.items():
        if category == "Bracket_SN":
            for x in group:
                x.bracket = x.code
            continue
        if category == "CS_SN":
            for x in group:
                x.cs = x.code
            continue
        table, positions = inputs[category]
        candidates = {}
        for pos in positions:
            for x, row in read_for(
                group, read, table, pos, lambda x: x.slider or x.code, ["SN", *positions]
            ):
                if row:
                    candidates.setdefault(x.slider or x.code, {})[pos] = row
        for x in group:
            if x.error:
                continue
            found = candidates.get(x.slider or x.code, {})
            if not found:
                if x.slider:
                    x.fail(
                        f"P316 对应滑块 {x.slider} 在 {table} 的 SNB、SNC 均未命中，无法确定位置",
                        "未命中",
                    )
                else:
                    x.fail(f"{table} 未找到该码", "未命中")
                continue
            row, note = select_latest(list(found.values()), table)
            if isinstance(note, Conflict):
                x.fail(note)
                continue
            if len(found) > 1:
                x.notes.append(
                    "跨位置命中，按最新记录选择 "
                    + "、".join(
                        f"{pos}→{key_of(value, 'SN')} {timestamp(value)}" for pos, value in found.items()
                    )
                )
            x.note("输入定位", row)
            anchor = key_of(row, "SN")
            if not anchor:
                x.fail("定位记录缺少 SN", "关联冲突")
            else:
                setattr(x, anchors[table], anchor)


def run_multi_code(
    client: DbClient,
    codes: list[str],
    selected_categories: list[str],
    forced_type: str | None = None,
    include_input_code: bool = True,
    progress: ProgressFn | None = None,
    *,
    registry=None,
) -> dict:
    if registry is None:
        from .registry import get_registry

        registry = get_registry()
    inputs, anchors = registry.inputs, registry.anchors
    selected = set(selected_categories)
    if not registry.links or selected - dict(registry.labels).keys():
        raise ValueError("当前项目缺少主关联或目标码规则与字段映射")
    master = registry.links["master"]
    columns = [col for col in registry.columns if col[1] in selected]
    headers = (["输入码"] if include_input_code else []) + [col[0] for col in columns]
    rows, errors, trace = RowStore(len(headers)), [], RowStore(7)
    total = len(codes)

    def read(*args):
        return read_latest_rows(client, *args)

    for start in range(0, total, CODE_LOOKUP_SCAN_BATCH_SIZE):
        batch = codes[start : start + CODE_LOOKUP_SCAN_BATCH_SIZE]
        if getattr(client, "stream_queries", False) is True:
            client.input_span = (start + 1, start + len(batch))
        if progress:
            progress(start, total, f"匹配输入码（第 {start + 1}–{start + len(batch)} 条）")
        items = []
        needed = {}
        for _, target, table, col in columns:
            if target == CA_ARM:
                needed.setdefault(CA_CS_TABLE, set()).update(CA_POSITIONS)
            elif table:
                needed.setdefault(table, set()).add(col)
        for raw in batch:
            code = (raw or "").strip()
            kind = registry.codes.detect(code)
            x = _Conversion(code, category=kind or "")
            if not kind:
                x.fail("无法识别编码长度或尾字符", "格式异常")
            elif kind not in inputs:
                x.fail(f"当前项目未配置 {kind} 对应的表和字段", "格式异常")
            else:
                if forced_type and kind != forced_type:
                    x.notes.append("表头与码型不同，按实际码型 " + registry.titles[kind] + " 查询")
                table, fields = inputs["Slider_SN" if kind == CA_ARM else kind]
                needed.setdefault(table, set()).update(fields)
            items.append(x)
        arm_batch = CA_ARM in selected or any(x.category == CA_ARM for x in items)
        if arm_batch:
            _arm_inputs(items, read, registry.codes)
        locate(items, read, inputs, anchors)
        if progress:
            progress(start, total, "核对最新 Bracket 和 CS 关联")
        resolve_master(
            items,
            read,
            sorted(needed.get(master, [])),
            required=False,
            links=registry.links,
            rules=registry.guard_codes,
        )
        for x in items:
            if x.master:
                x.records[master] = x.master
            elif not x.error and x.category in ("Bracket_SN", "CS_SN"):
                x.fail("未找到该码对应的 Bracket 绑码记录", "未命中")
        check_unbind(client, items, read, registry.links)
        for table, fields in needed.items():
            if table == master:
                continue
            if progress:
                progress(start, total, "读取最新记录 " + table)
            # 只有选择 P316 或输入 P316 时才扩展到滑块关联表。
            all_rows = any(c[2] == table for c in columns) or (
                table == CA_CS_TABLE and CA_ARM in selected
            )
            targets = [
                x
                for x in items
                if not x.error
                and (
                    all_rows
                    or inputs[x.category][0] == table
                    or (x.category == CA_ARM and table == CA_CS_TABLE)
                )
            ]
            for x, row in read_for(
                targets, read, table, "SN", lambda x: x.downstream(anchors[table]), sorted(fields)
            ):
                if row:
                    x.records[table] = row
                    x.note(table, row)
                else:
                    x.missing.append("缺少 " + table)
        if arm_batch:
            if progress and CA_ARM in selected:
                progress(start, total, "按 SNB、SNC 查询 CA 模组 P316")
            _arm_outputs(
                items,
                read,
                registry.codes,
                CA_ARM in selected,
                getattr(client, "verify_relationships", False),
            )
        recheck(client, items, read, registry.links)
        for x in items:
            values = [x.code] if include_input_code else []
            if x.error:
                errors.append({"code": x.code, "error": x.error})
                values.extend([""] * len(columns))
            else:
                source, fields = inputs[x.category]
                current = x.records.get(source, {})
                if x.category == CA_ARM:
                    fields = CA_POSITIONS
                actual = [key_of(current, f) for f in fields]
                if x.code not in actual:
                    x.notes.append(
                        f"原码与最新记录不同，请复核重绑或大小写，当前值 {' / '.join(actual) or '空'}"
                    )
                for title, target_kind, table, col in columns:
                    value = getattr(x, col) if table is None else key_of(x.records.get(table, {}), col)
                    if not value:
                        x.missing.append("目标为空 " + title)
                    elif registry.codes.detect(value) != target_kind:
                        x.notes.append("目标码与项目规则不符，保留原值 " + title)
                    values.append(value)
            rows.append(values)
            trace.append(x.record(len(rows)))
        if progress:
            progress(start + len(batch), total, "已完成本批转换")
    return {"headers": headers, "rows": rows.finish(), "errors": errors, "trace": trace.finish()}
