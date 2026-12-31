"""仅依赖标准库。迭代已完成的结果，不依赖数据库、GUI 或预览表。"""

from __future__ import annotations

import re
from array import array
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from .fields import FieldAnalysis, Stats, blank, numeric, ratio

NAMES = {
    "time": "时间范围查询",
    "mt": "多表查找",
    "bin": "分Bin信息查询",
    "multi": "多码转换",
    "custom": "自定义查询",
}
KEEP = {"完整命中", "命中有提示", "部分命中"}
LIMIT = 200


@dataclass(frozen=True)
class Context:
    project: str
    table: str = ""
    detect: Callable | None = None
    targets: dict = field(default_factory=dict)
    keys: tuple = ()
    provisional: bool = False
    shifts: tuple = (480, 1200)
    clocks: dict = field(default_factory=dict)
    events: dict = field(default_factory=dict)


@dataclass
class Section:
    title: str
    columns: list
    rows: list
    note: str
    bar: int  # 进度条列，百分率存为原始比例
    label: int = 0


@dataclass
class Report:
    title: str
    project: str
    created: str = field(default_factory=lambda: datetime.now().isoformat(sep=" ", timespec="seconds"))
    cards: list = field(default_factory=list)
    sections: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    alerts: list = field(default_factory=list)

    def add(self, title, cols, rows, note, bar=1, label=0):
        self.sections.append(Section(title, cols.split(), list(rows), note, bar, label))


class Meter:
    def __init__(self, amount, event, progress):
        self.amount, self.event, self.progress = amount, event, progress
        self.n = 0
        self.prev = -1
        self.poll()

    def poll(self):
        if self.event and self.event.is_set():
            raise InterruptedError("分析已停止")
        pct = 100 * self.n // max(1, self.amount)
        if self.progress and pct != self.prev:
            self.progress(pct, 100, "分析中")
            self.prev = pct

    def tick(self):
        self.n += 1
        if self.n % 256 == 0:
            self.poll()


def profile_report(rep, profiles, total, keys):
    fields = []
    categories = []
    measures = []
    bins = []
    thickness = []
    for p in profiles:
        h = p.name
        miss = total - p.filled
        fields.append(
            [h, p.filled, miss, ratio(p.filled, total), len(p.freq) if p.freq is not None else "未展开"]
        )
        if p.stats.n or (p.thick and not p.bin_count):
            line = [h, *p.stats.values(), miss, p.filled - p.stats.n]
            measures.append(line)
            if p.thick:
                thickness.append(line)
        if p.freq:
            for k, n in p.freq.most_common():
                line = [h, k, n, ratio(n, p.filled), ratio(n, total)]
                categories.append(line)
                if (
                    not p.thick
                    and not p.bin_count
                    and ("cs+arm_base" in h.lower() or "bin" in h.lower() or h in keys)
                ):
                    bins.append(line)
    fmt = "字段 数值数 最小值 均值 最大值 样本标准差 零值数 空白 非数值"
    note = "仅统计可解析的有限数值，空白不补零。样本标准差至少需要两条数值。未设工艺上下限，不判定超差。"
    freqnote = "占比分别按本字段非空数、纳入统计的记录数计算。超过 64 类或单值超 128 字符的列不展开，详见字段完整性。"
    if bins:
        rep.add(
            "原始档位" if any(p.bin_count for p in profiles) else "分Bin分布",
            "字段 档位 条数 非空占比 记录占比",
            bins,
            freqnote,
            3,
        )
    if thickness:
        rep.add("弧轨厚度", fmt, thickness, note, 3)
    rep.add(
        "字段完整性",
        "字段 非空 空白 填充率 取值种类",
        sorted(fields, key=lambda x: -x[2]),
        "仅统计有业务返回的记录，含部分命中。排除未命中、冲突等占位行及输入回显列。缺列见查询提示。",
        3,
    )
    if measures and measures != thickness:
        rep.add("数值统计", fmt, measures, note, 3)
    if categories:
        rep.add("分类分布", "字段 取值 条数 非空占比 记录占比", categories, freqnote, 3)


def time_report(rep, result, meter, analysis):
    overview = []
    trend = []
    outcomes = []
    raw_values = []
    problems = []
    quality = []
    totals = Counter()
    start, end = result.get("begin"), result.get("exclusive")
    hourly = (
        isinstance(start, datetime)
        and isinstance(end, datetime)
        and (end - start).total_seconds() <= 3 * 86400
    )
    rep.notes.append(
        f"查询区间 [{start}, {end})   SN 筛选条件 {result.get('filter') or '不限'}。各表按记录独立计数，同一产品跨表或重复测试会多次计入。"
    )
    if (
        result.get("partial")
        or result.get("errors")
        or any(t.get("truncated") or t.get("missing") for t in result["tables"])
    ):
        rep.alerts.append("查询仅部分完成。统计范围限已返回记录，详见查询提示。")
    for err in result.get("errors", []):
        problems.append([err["table"], "错误", err["error"]])
    for t in result["tables"]:
        name = t["name"]
        for k, title in (("missing", "缺列或不可见"), ("dropped", "已移除全空列")):
            for h in t.get(k, []):
                problems.append([name, title, h])
        if t.get("truncated"):
            problems.append([name, "截断", "已达到查询行数上限"])
        headers = [h.lower() for h in t["headers"]]
        ti, ri, si = [headers.index(h) if h in headers else None for h in ("testtime", "result", "sn")]
        scan = analysis.table(name, t["headers"])
        groups = defaultdict(Counter)
        count = Counter()
        labels = Counter()
        raw = Counter()
        for row in t["rows"]:
            meter.tick()
            if len(row) != len(headers):
                raise ValueError("列数不一致")
            scan.consume(row, scan.rows + 1)
            tm = str(row[ti]) if ti is not None else ""
            key = (
                tm[: 13 if hourly else 10]
                if re.match(r"^\d{4}-\d\d-\d\d[ T]\d\d:", tm)
                else "时间缺失或未识别"
            )
            s = row[ri] if ri is not None else None
            value = str(s).strip().upper() if not blank(s) else ""
            kind = (
                "OK"
                if value in ("OK", "PASS", "合格", "良品")
                else "NG"
                if value in ("NG", "FAIL", "不合格", "不良")
                else "其他"
                if value
                else "空白或缺列"
            )
            if raw is not None and value:
                raw_key = (str(s), kind)
                if len(str(s)) > 128 or len(raw) >= 64 and raw_key not in raw:
                    raw = None
                    problems.append(
                        [
                            name,
                            "Result 类别未展开",
                            "超过 64 类或单值超过 128 字符，判定统计仍包含所有记录",
                        ]
                    )
                else:
                    raw[raw_key] += 1
            labels[kind] += 1
            groups[key][kind] += 1
            count["空SN"] += si is not None and blank(row[si])
            count["无时间"] += key.startswith("时间")
        n = len(t["rows"])
        scan.finish()
        totals.update(labels)
        overview.append(
            [
                name,
                n,
                labels["OK"],
                labels["NG"],
                ratio(labels["NG"], labels["NG"] + labels["OK"]),
                labels["其他"],
                labels["空白或缺列"],
                "已截断" if t.get("truncated") else "缺列" if t.get("missing") else "已返回",
            ]
        )
        quality.append(
            [
                name,
                n,
                count["空SN"] if si is not None and "SN" not in t.get("missing", []) else None,
                count["无时间"],
                len(t.get("missing", [])),
                len(t.get("dropped", [])),
            ]
        )
        for key, g in sorted(groups.items()):
            trend.append(
                [
                    name,
                    key,
                    sum(g.values()),
                    g["OK"],
                    g["NG"],
                    ratio(g["NG"], g["OK"] + g["NG"]),
                    g["其他"] + g["空白或缺列"],
                ]
            )
        if raw:
            raw_values.extend([name, value, k, v, ratio(v, n)] for (value, k), v in raw.most_common())
        for k, v in labels.most_common():
            outcomes.append([name, k, v, ratio(v, n)])
    rep.cards = [
        ("返回表数", len(overview)),
        ("返回记录", sum(totals.values())),
        ("NG 记录", totals["NG"]),
        ("其他或未知", totals["其他"] + totals["空白或缺列"]),
    ]
    note = "NG 率仅以明确的 OK 和 NG 记录为分母。其他值（含 0、1）、空白或缺列均不判定。"
    rep.add("各表测试结果", "数据表 记录数 OK NG NG率 其他 空白或缺列 状态", overview, note)
    rep.add(
        "分时趋势" if hourly else "每日趋势",
        "数据表 时段 记录数 OK NG NG率 其他或未知",
        trend,
        "图表按时间显示筛选后首张表的有记录时段，可搜索表名切换。" + note,
        2,
        1,
    )
    rep.add(
        "记录质量",
        "数据表 记录数 空SN 无有效时间 缺列 移除全空列",
        quality,
        "无 SN 列时空 SN 数显示为 —。",
    )
    rep.add(
        "结果分类",
        "数据表 判定 记录数 表内占比",
        outcomes,
        "OK 包含 PASS、合格、良品。NG 包含 FAIL、不合格、不良。按 Result 去空白并忽略大小写。",
        3,
        1,
    )
    if raw_values:
        rep.add(
            "结果原值",
            "数据表 取值 判定 记录数 表内占比",
            raw_values,
            "逐表显示非空 Result 原值。占比分母为该表全部返回记录。",
            4,
        )
    if problems:
        rep.add("查询提示", "数据表 项目 说明", problems, "请结合原始批次核对清单确认数据范围。", -1)


def analyze(mode, result, context, stop=None, progress=None):
    rep = Report(NAMES[mode], context.project)
    rep.notes.append(
        "双击明细行可查看和复制。筛选与排序只改变当前视图，导出保留所有分表。空白或 — 表示不适用、未计算或无有效分母。"
    )
    parts = result.get("tables", [result])
    meter = Meter(sum(len(t["rows"]) for t in parts), stop, progress)
    analysis = FieldAnalysis(context, mode)
    if mode == "time":
        time_report(rep, result, meter, analysis)
        analysis.publish(rep)
        meter.poll()
        return rep
    source = result.get("source")
    n = len(source.codes) if source else len(parts[0]["trace"])
    rep.notes.append(
        "有效输入按查询实际接收的顺序计次，保留的重复输入会重复统计。核对状态沿用查询结果。— 表示不适用或分母为零。"
    )
    if source:
        rep.notes.append(
            f"重复输入 {source.duplicates:,} 次。查询时"
            + ("已去重。" if source.dedup else "保留重复输入。")
        )
        rep.notes.append(
            f"来源 {source.title}　有效输入 {n:,}　已跳过 {len(source.skipped):,}。跳过原因和全部异常见查询导出的核对清单。"
        )
    if result.get("created"):
        rep.notes.append("查询完成时间 " + result["created"])
    mt = mode == "mt"
    multi = mode == "multi"
    isbin = mode == "bin"
    if isbin:
        rep.notes.append(
            "查询范围为"
            + ("关键分Bin字段" if result.get("key_only") else "完整分Bin字段")
            + "。沿用原始列名，不合并不同版本的厚度列。"
        )
        if context.provisional:
            rep.alerts.append("项目二关键厚度列仍待确认。不同位置及版本分别统计，请先核实映射。")
    if mode == "custom":
        rep.notes.append(f"数据表 {context.table}　查找字段 {result['headers'][0]}")
    cover = array("I", [0]) * n if mt else None
    summary = []
    states = []
    problems = []
    issues = []
    buckets = []
    samples = 0
    sources = defaultdict(Counter)
    lengths = Counter()
    valid = Counter()
    filled = Counter()
    for t in parts:
        name = t.get("name", context.table or NAMES[mode])
        cols = t["headers"]
        if len(t["trace"]) != n:
            raise ValueError("核对记录数量不符")
        for h in t.get("missing", []):
            problems.append([name, h])
        offset = 1 if mt or mode == "custom" else int(cols[:1] == ["输入码" if multi else "查询码"])
        fields = cols[offset:]
        scan = analysis.table(name, cols, offset)
        profiles = scan.columns[offset:] if isbin or mode == "custom" else []
        pairs = []
        if isbin:
            # 只按明确且唯一的字母位置配对。同位置多套厚度列并存时不推断。
            for pos in "ABCDEF":
                bins = [
                    j
                    for j, h in enumerate(fields)
                    if re.search(r"CS\+Arm_Base(?:_Mid)?-" + pos + r"$", h, re.IGNORECASE)
                ]
                gauges = [j for j, h in enumerate(fields) if h.endswith("_" + pos + "_弧轨厚度")]
                if len(bins) == len(gauges) == 1:
                    pairs.append((pos, bins[0], gauges[0], defaultdict(Stats)))
        if multi:
            kinds = [context.targets[h] for h in fields]
        obs = Counter()
        match = defaultdict(Counter)
        hits = actual = many = any_value = complete = 0
        it = iter(t["rows"])
        pos = 1
        for i, r in enumerate(t["trace"]):
            if r.first != pos or r.last < pos or source and r.code != source.codes[i]:
                raise ValueError("输入顺序或核对范围不符")
            if (multi or isbin) and r.first != r.last:
                raise ValueError("转换或分Bin记录与输入未一一对应")
            pos = r.last + 1
            obs[r.status] += 1
            keep = r.status in KEEP
            hits += keep
            if mt:
                cover[i] += keep
            if r.status != "完整命中":
                samples += 1
                if len(issues) < LIMIT:
                    issues.append(
                        [
                            name,
                            source.lines[i] if source else i + 1,
                            r.code,
                            r.status,
                            r.first,
                            r.last,
                            r.matches,
                            r.when,
                            r.detail,
                        ]
                    )
            if multi:
                src = context.detect(r.code) or "未识别"
                sources[src]["输入"] += 1
            if mt or mode == "custom":
                amount = r.matches
                many += amount > 1
                group = (
                    "0"
                    if amount == 0
                    else "1"
                    if amount == 1
                    else "2–5"
                    if amount <= 5
                    else "6–10"
                    if amount <= 10
                    else "11 及以上"
                )
                match[group]["输入"] += 1
                match[group]["匹配"] += amount
                match[group]["保留"] += (r.last - r.first + 1) if keep else 0
            if multi or isbin:
                analysis.input_code(r.code)
            for line_no in range(r.first, r.last + 1):
                meter.tick()
                row = next(it)
                if len(row) != len(cols):
                    raise ValueError("结果列数不符")
                if multi:
                    cnt = ok = 0
                    for j, (h, k) in enumerate(zip(fields, kinds), offset):
                        v = row[j]
                        if blank(v):
                            continue
                        cnt += 1
                        filled[h] += 1
                        good = context.detect(str(v)) == k
                        valid[h] += good
                        ok += good
                        if k == "SN48":
                            lengths[len(str(v)), "符合" if good else "不符合"] += 1
                    any_value += cnt > 0
                    complete += bool(fields) and ok == len(fields)
                    sources[src]["返回"] += cnt > 0
                    sources[src]["异常"] += cnt != ok
                if keep:
                    actual += 1
                    inc = scan.consume(row, line_no, r)
                    if profiles and isbin:
                        for loc, a, b, grouped in pairs:
                            grade = row[offset + a]
                            if profiles[a].freq is not None and not blank(grade):
                                x = numeric(row[offset + b])
                                if x is not None:
                                    grouped[str(grade)].push(x)
                        any_value += inc > 0
                        complete += inc == len(profiles)
        if pos - 1 != len(t["rows"]) or sum(obs.values()) != n:
            raise ValueError("结果行数与核对范围不符")
        scan.finish()
        summary.append([name, n, hits, ratio(hits, n), n - hits, many, actual, obs["关联冲突"]])
        for key, x in match.items():
            buckets.append([name, key, x["输入"], ratio(x["输入"], n), x["匹配"], x["保留"]])
        for state, v in obs.most_common():
            states.append([name, state, v, ratio(v, n)])
    if mt:
        hist = Counter(cover)
        rep.cards = [
            ("有效输入", n),
            ("查询表数", len(parts)),
            ("全表命中", hist[len(parts)]),
            ("全部未命中或冲突", hist[0]),
        ]
        rep.add(
            "跨表命中",
            "数据表 输入数 有返回 命中率 无返回 多匹配 结果记录 冲突",
            summary,
            "按每张表的输入次数计算。多匹配按取最新之前的原始匹配数计算。冲突计入无返回。",
            3,
        )
        rep.add(
            "覆盖分布",
            "命中表数 输入数 输入占比",
            [[j, hist[j], ratio(hist[j], n)] for j in range(len(parts), -1, -1)],
            "同一输入在同一张表最多计一次。缺列但有业务记录计为命中。",
            2,
        )
    elif multi:
        rep.cards = [
            ("有效输入", n),
            ("有目标值", any_value),
            ("全列符合规则", complete),
            ("无目标值", n - any_value),
        ]
        rep.add(
            "目标码覆盖",
            "目标列 有值 符合规则 符合率 规则不符 空白 填充率",
            [
                [
                    h,
                    filled[h],
                    valid[h],
                    ratio(valid[h], n),
                    filled[h] - valid[h],
                    n - filled[h],
                    ratio(filled[h], n),
                ]
                for h in fields
            ],
            "两个比例均以全部有效输入为分母。仅检查当前项目的格式规则，绑定关系请看核对状态。各安装位置单独计算。",
            3,
        )
        rep.add(
            "输入码型",
            "识别码型 输入数 有目标值 返回率 含异常码",
            [
                [k, x["输入"], x["返回"], ratio(x["返回"], x["输入"]), x["异常"]]
                for k, x in sources.items()
            ],
            "按当前项目规则识别原始输入，不替代查询时的手工类型选择。",
            3,
        )
        if lengths:
            rep.add(
                "明码长度",
                "位数 格式 条数 占比",
                [[k, s, v, ratio(v, sum(lengths.values()))] for (k, s), v in sorted(lengths.items())],
                "按非空明码计算，保留实际长度。",
                3,
            )
    else:
        rep.cards = (
            [
                ("有效输入", n),
                ("有字段值", any_value),
                ("全部字段非空", complete),
                ("未返回字段值", n - any_value),
            ]
            if isbin
            else [("有效输入", n), ("有返回", hits), ("多匹配输入", many), ("保留记录", actual)]
        )
        profile_report(rep, profiles, actual, context.keys)
        grouped_rows = [
            [loc, grade, *stat.values(), fields[a], fields[b]]
            for loc, a, b, groups in pairs
            if profiles[a].freq is not None and not profiles[b].bin_count
            for grade, stat in sorted(groups.items())
        ]
        if grouped_rows:
            rep.add(
                "各档厚度",
                "位置 档位 数值数 最小值 均值 最大值 样本标准差 零值数 分Bin列 厚度列",
                grouped_rows,
                "同一行、同一字母位置的档位与数值厚度配对。字段对应不唯一或档位未展开时跳过该位置，不跨版本补值。",
                4,
            )
    analysis.publish(rep)
    if buckets:
        rep.add(
            "一对多匹配",
            "数据表 原匹配条数 输入数 输入占比 原匹配总数 保留记录",
            buckets,
            "原匹配包含冲突或取最新前的历史记录。保留记录仅含实际输出的业务记录。",
            3,
            1,
        )
    rep.add(
        "核对状态",
        "来源 状态 次数 组内占比",
        states,
        "按表或模块独立计次。部分命中、提示、关联冲突均保留原始分类。",
        3,
        1,
    )
    if problems:
        rep.alerts.append("存在缺列或不可见字段，留空不代表原数据为空。")
        rep.add("缺列提示", "数据表 字段", problems, "请核对项目字段映射和只读账号可见范围。", -1)
    if samples:
        rep.alerts.append(f"{samples:,} 条核对记录需复核，列出前 {len(issues):,} 条。")
        rep.add(
            "复核样例",
            "来源 源行号 输入码 状态 起始行 结束行 匹配数 采用时间 说明",
            issues,
            "按表及输入顺序列出。起止行为对应业务结果中的数据行（从 1 开始）。完整明细见查询核对清单。",
            -1,
        )
    meter.poll()
    return rep
