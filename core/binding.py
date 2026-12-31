"""批量核对最新绑定。输出一个产品只能使用一条确定的 Bracket 关系。"""

from __future__ import annotations

from dataclasses import dataclass, field

from db.selection import Conflict, timestamp

from .trace import Record, join_notes

BRACKET = "Table_Bracket绑码"
CS = "CS中支撑_Sn"
DEFAULT_LINKS = dict(master=BRACKET, cs=CS, unbind="Table_解绑记录", unbind_cs="CS_SN")


@dataclass(slots=True)
class Binding:
    code: str
    bracket: str = ""
    cs: str = ""
    error: str = ""
    state: str = ""
    notes: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    times: list = field(default_factory=list)
    master: dict | None = None
    cs_blocked: bool = False

    def downstream(self, role):
        if role == "cs" and self.cs_blocked:
            return ""
        return getattr(self, role)

    def fail(self, message, state="查询失败"):
        self.error = message
        self.state = "关联冲突" if isinstance(message, Conflict) else state

    def note(self, name, row):
        if row.get("_audit"):
            self.notes.append(row["_audit"])
        if timestamp(row):
            self.times.append(name + "=" + timestamp(row))

    def record(self, line):
        state = self.state or ("部分命中" if self.missing else "命中有提示" if self.notes else "完整命中")
        return Record(
            self.code,
            state,
            line,
            line,
            "",
            join_notes(self.times),
            join_notes([self.error, *self.notes, *self.missing]),
        )


def key_of(row, field):
    v = row.get(field)
    return "" if v is None else str(v)


def read_for(items, read, table, field, get_key, columns):
    batch = [(x, k) for x in items if not x.error and (k := get_key(x))]
    if not batch:
        return
    keys = dict.fromkeys(k for x, k in batch)
    hits, failures = read(table, field, keys, list(dict.fromkeys([*columns, "TestTime"])))
    for x, k in batch:
        if k in failures:
            x.fail(failures[k])
        else:
            yield x, hits.get(k)


def resolve_master(items, read, columns, required=True, links=DEFAULT_LINKS, rules=None):
    master, cs_field = links["master"], links["cs"]
    reverse = {}
    if rules:
        # 反查得到的锚值也必须来自该项目，避免把旧项目或其他零件码用于关联。
        for x in items:
            if x.error:
                continue
            if x.cs and rules.detect(x.cs) != "CS_SN":
                x.fail("定位记录的 CS 不符合当前项目码型，已停止追溯", "关联冲突")
            elif x.bracket and rules.detect(x.bracket) != "Bracket_SN":
                x.fail("定位记录的支架码不符合当前项目码型，已停止追溯", "关联冲突")
    # 从 CS 反查 D 后再按 D 锁定最新整行。后续绝不混用旧 CS。
    for x, row in read_for(
        items, read, master, cs_field, lambda x: x.cs if not x.bracket else "", ["SN", cs_field]
    ):
        if row:
            x.bracket = key_of(row, "SN")
            if rules and x.bracket and rules.detect(x.bracket) != "Bracket_SN":
                x.fail("反查到的支架码不符合项目规则，已停止关联", "关联冲突")
                continue
            reverse[x.cs] = row
            x.note("反查CS", row)
        if not x.bracket:
            if required:
                x.fail("未找到该码对应的 Bracket 绑码记录", "未命中")
            else:
                x.missing.append("缺少 Bracket 关联")
    for x, row in read_for(items, read, master, "SN", lambda x: x.bracket, ["SN", cs_field, *columns]):
        if not row:
            if required:
                x.fail("未找到该码对应的 Bracket 绑码记录", "未命中")
            else:
                x.missing.append("缺少 Bracket 绑码记录")
            continue
        x.master = row
        x.note("Bracket", row)
        if rules and not timestamp(row):
            x.notes.append("支架绑定缺少 TestTime，无法根据时间确认最新关系")
        current = key_of(row, cs_field)
        if x.bracket != key_of(row, "SN"):
            x.notes.append("数据库返回的支架码原值 " + key_of(row, "SN"))
        if x.cs and x.cs != current:
            x.notes.append(f"疑似重绑，原 CS {x.cs}，最新 CS {current or '为空'}，按最新记录追溯")
        x.cs = current
        x.bracket = key_of(row, "SN")
        if not x.bracket:
            x.fail("最新记录的 Bracket 为空", "关联冲突")
        if not x.cs:
            x.missing.append("最新记录缺少 CS")
        elif rules and rules.detect(x.cs) != "CS_SN":
            x.cs_blocked = True
            x.missing.append(f"主表 CS 原值 {x.cs} 不符合 CS_SN 规则，已停止 CS 及其下游关联")

    # 反向核验，防止同一个 CS 已经装到另一产品时串入其工序。
    def needs_check(x):
        if not x.master or x.cs_blocked:
            return ""
        # 同批 CS 已按相同投影反查，且支架码、时间均一致时复用。末尾重读照常执行。
        matched = reverse.get(x.cs)
        if (
            matched
            and key_of(matched, "SN") == x.bracket
            and key_of(matched, cs_field) == x.cs
            and timestamp(x.master)
            and timestamp(matched) == timestamp(x.master)
        ):
            if matched.get("_audit"):
                x.notes.append(matched["_audit"])
            return ""
        return x.cs

    for x, row in read_for(items, read, master, cs_field, needs_check, ["SN", cs_field]):
        if row and row.get("_audit"):
            x.notes.append(row["_audit"])
        if not row or key_of(row, "SN") != x.bracket:
            other = key_of(row or {}, "SN")
            x.fail(f"CS {x.cs} 反查最新支架 {other or '无记录'} 与 {x.bracket} 不一致", "关联冲突")


def check_unbind(client, items, read, links=DEFAULT_LINKS):
    """解绑表没有明确的生效状态定义，只作风险提示。"""
    if not getattr(client, "verify_relationships", False):
        return
    keys = dict.fromkeys(x.cs for x in items if x.master and x.cs and not x.error and not x.cs_blocked)
    if not keys:
        return
    table = links.get("unbind")
    if not table:
        for x in items:
            if x.cs in keys and not x.error:
                x.notes.append("本项目未配置解绑表，未核实解绑记录")
        return
    col = links["unbind_cs"]
    hits, errors = read(table, col, keys, ["SN", col, "TestTime"])
    for x in items:
        if not x.master or not x.cs or x.error:
            continue
        if x.cs in errors:
            x.notes.append("解绑记录未能核实 " + str(errors[x.cs]))
        elif x.cs in hits:
            t = timestamp(hits[x.cs])
            other = key_of(hits[x.cs], "SN")
            if other and other != x.bracket:
                x.notes.append(f"同 CS 的解绑记录对应其他 SN {other}，请复核 {t}")
                continue
            label = (
                "解绑时间不早于绑定或时间缺失，请复核"
                if not t or not timestamp(x.master) or t >= timestamp(x.master)
                else "存在历史解绑"
            )
            x.notes.append(f"{label} {x.cs} {t}")


def recheck(client, items, read, links=DEFAULT_LINKS):
    """重读关键关系，发现查询期间变更时隔离该行。"""
    master, cs_field = links["master"], links["cs"]
    if not getattr(client, "verify_relationships", False):
        return
    for x, row in read_for(
        items, read, master, "SN", lambda x: x.bracket if x.master else "", ["SN", cs_field]
    ):
        if not row or key_of(row, cs_field) != x.cs or timestamp(row) != timestamp(x.master):
            x.fail("查询期间 Bracket 绑定发生变化，请重新查询", "关联冲突")
