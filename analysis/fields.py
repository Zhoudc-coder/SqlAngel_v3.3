"""业务字段分类和单遍汇总。只消费本地值与本批来源时间。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from math import isfinite, sqrt


def ratio(a, b):
    return a / b if b else None


def blank(v):
    return v is None or isinstance(v, str) and not v.strip()


class Stats:
    """在线计算，非数值、缺失与零分别计数。"""

    def __init__(self):
        self.n = self.zeros = 0
        self.mean = self.ss = 0.0
        self.low = self.high = None

    def push(self, v):
        self.n += 1
        self.zeros += v == 0
        d = v - self.mean
        self.mean += d / self.n
        self.ss += d * (v - self.mean)
        if not isfinite(self.ss):
            raise ArithmeticError("数值超出统计范围")
        if self.low is None or v < self.low:
            self.low = v
        if self.high is None or v > self.high:
            self.high = v

    def values(self):
        return [
            self.n,
            self.low,
            self.mean if self.n else None,
            self.high,
            sqrt(max(self.ss, 0) / (self.n - 1)) if self.n > 1 else None,
            self.zeros,
        ]


def numeric(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, str) and not re.fullmatch(
        r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", v.strip()
    ):
        return None
    try:
        x = float(v)
    except (ValueError, TypeError, OverflowError):
        return None
    return x if isfinite(x) else None


# 不从区间倒推出测量值。保留前缀及区间精度，避免混淆同号不同规格。
_BIN = re.compile(
    r"(?:(?P<label>[A-Z0-9]+)\s*[:：]\s*)?BIN\s*0*(?P<grade>\d+)\s*[#＃]?\s*(?P<interval>.*)",
    re.IGNORECASE,
)
_POSITION = re.compile(r"(?:[-_]([A-Z])_(?:弧轨厚度|厚度)|-([A-Z])$)", re.IGNORECASE)
_SN = re.compile(
    r"sn|明码|序列号|条形码|支架码|产品码|滑块码|查询码|输入码|部件码|零件码|过程码|箱码|二维码|条码",
    re.IGNORECASE,
)
_OTHER = re.compile(
    r"time|时间|日期|编号|序号|code|(^|_)id($|_)|result|bin|批号|批次|料号|工位|cs\+arm_base|判定|状态|良率|班次",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"(?:^testtime$|time(?:_?sn[bc])?$|^测试时间$)", re.IGNORECASE)
UNKNOWN = "未知班次"


def grade(text):
    m = _BIN.fullmatch(text)
    if not m:
        return None
    token = (m["label"].upper() + ":" if m["label"] else "") + "BIN " + m["grade"] + "#"
    interval = re.sub(r"\s+", "", m["interval"]).replace("～", "-").replace("~", "-")
    return token, interval


def hhmm(n):
    return f"{n // 60:02}:{n % 60:02}"


def shift(value, bounds):
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        s = value.strip().replace("/", "-")
        if not re.match(r"^\d{4}-\d\d-\d\d[ T]\d\d:\d\d", s):
            return UNKNOWN, ""
        try:
            dt = datetime.fromisoformat(
                s[:26] if len(s) > 26 and s[19] == "." and s[20:].isdigit() else s
            )
        except ValueError:
            return UNKNOWN, ""
    else:
        return UNKNOWN, ""
    minute = dt.hour * 60 + dt.minute
    day, night = bounds
    name = "白班" if day <= minute < night else "夜班"
    date = dt.date()
    if minute < day and date.toordinal() > 1:
        date -= timedelta(days=1)
    return name, date.isoformat()


def is_sn(name):
    return (
        bool(_SN.search(name))
        and not _CLOCK.search(name)
        and not re.search(r"厚度|时间|日期|批次|编号|料号|测量|扭力|宽度|角度|高度|压力|滑轨\d+", name)
    )


class Profile:
    def __init__(self, name, force_sn, track_categories):
        self.name = name
        self.thick = "弧轨厚度" in name
        self.sn = force_sn or is_sn(name)
        self.measure = not self.sn and (self.thick or not _OTHER.search(name))
        self.stats = Stats()
        self.ref = Stats()
        self.filled = self.bin_count = 0
        self.freq = Counter() if track_categories else None
        self.bins = Counter()
        self.codes = Counter()
        self.shifts = defaultdict(Counter)

        self.time_index = None
        self.time_label = ""
        m = _POSITION.search(name)
        self.pos = next((g.upper() for g in m.groups() if g), "") if m else ""

    def push(self, v, period):
        self.filled += 1
        if self.freq is not None:
            key = str(v)
            if len(key) > 128 or len(self.freq) >= 64 and key not in self.freq:
                self.freq = None
            else:
                self.freq[key] += 1
        if self.sn:
            s = str(v).strip()
            self.codes[period, len(s), s[-1]] += 1
            self.shifts[period]["sn"] += 1
            return
        if isinstance(v, str) and "bin" in v.lower():
            parsed = grade(v.strip()) if len(v) <= 256 else None
            if parsed:
                self.bin_count += 1
                self.bins[parsed] += 1
                return
        if not self.measure:
            return
        x = numeric(v)
        if x is None:
            return
        self.stats.push(x)
        counters = self.shifts[period]
        counters["n"] += 1
        if x == 0 or x == 999:
            counters[int(x)] += 1
            return int(x)
        self.ref.push(x)


class TableScan:
    def __init__(self, owner, name, headers, offset):
        self.name = name
        self.owner = owner
        self.rows = 0
        self.offset = offset
        self.columns = []
        self.use = []
        self.events = set()
        context = owner.ctx
        mode = owner.mode
        timecols = [i for i, h in enumerate(headers) if h.casefold() in {"testtime", "测试时间"}]
        positions = {h: i for i, h in enumerate(headers)}
        self.key = next(
            (
                i
                for i, h in enumerate(headers)
                if h.lower() in ("sn", "输入码", "查询码", "bracket_sn", "产品码")
            ),
            None,
        )
        for j, h in enumerate(headers):
            echo = j < offset
            p = Profile(h, mode == "multi" and not echo, mode in ("custom", "bin") and not echo)
            self.columns.append(p)
            # 多表和自定义的第一列是查找键，仅对实际命中的 SN 统计，并在报告中标识。
            if echo and (mode in ("multi", "bin") or not p.sn):
                continue
            if echo:
                p.name += "（命中查找键）"
            if _CLOCK.search(h) and mode not in ("bin", "custom"):
                continue
            if mode == "bin":
                p.time_index = positions.get(context.clocks.get(h))
            elif len(timecols) == 1:
                p.time_index = timecols[0]
            if p.time_index is not None:
                p.time_label = headers[p.time_index]
            else:
                p.time_label = context.events.get(h, "")
                if mode in ("mt", "custom") and not timecols:
                    p.time_label = "核对采用时间"
                if p.time_label:
                    self.events.add(p.time_label)
            self.use.append((j, p))
        self.periods = Counter()

    def consume(self, row, number, record=None):
        self.rows += 1
        cache = {}
        event = {}
        if self.events and record and record.when:
            if "核对采用时间" in self.events and record.first == record.last:
                event["核对采用时间"] = record.when
            for part in record.when.split(" | "):
                k, sep, v = part.partition("=")
                if sep and k in self.events:
                    event[k] = v if k not in event or event[k] == v else ""
        inc = 0
        for j, p in self.use:
            v = row[j]
            if blank(v):
                continue
            if j >= self.offset:
                inc += 1
            idx = p.time_index
            token = idx if idx is not None else p.time_label
            if token not in cache:
                clock = row[idx] if idx is not None else event.get(token)
                cache[token] = (*shift(clock, self.owner.ctx.shifts), clock)
            period, date, clock = cache[token]
            flag = p.push(v, period)
            if p.sn:
                value = str(v).strip()
                self.periods[p.name, date, period, len(value), value[-1]] += 1
            if flag is not None and len(self.owner.examples) < 200:
                key = record.code if record else (row[self.key] if self.key is not None else "")
                self.owner.examples.append(
                    [
                        self.name,
                        p.name,
                        number,
                        str(key if key is not None else ""),
                        str(v),
                        period,
                        str(clock or ""),
                    ]
                )
        return inc

    def finish(self):
        for _, p in self.use:
            self.owner.collect(self.name, p, self.rows)
        totals = Counter()
        for (name, date, period, length, tail), count in self.periods.items():
            totals[name, date, period] += count
        for (name, date, period, length, tail), count in sorted(self.periods.items()):
            total = totals[name, date, period]
            self.owner.dates.append(
                [self.name, name, date or "—", period, length, tail, count, ratio(count, total), total]
            )


class FieldAnalysis:
    def __init__(self, context, mode):
        self.ctx = context
        if not 0 <= context.shifts[0] < context.shifts[1] < 1440:
            raise ValueError("白班起点必须早于夜班起点")
        self.mode = mode
        self.bins = []
        self.codes = []
        self.per_shift = []
        self.dates = []
        self.measures = []
        self.flags = []
        self.examples = []
        self.by_shift = []
        self.incoming = Profile("输入码", True, False)
        self.bin_info = []
        self.grades = []

    def table(self, name, headers, offset=0):
        return TableScan(self, name, headers, offset)

    def input_code(self, v):
        if not blank(v):
            self.incoming.push(v, UNKNOWN)

    def collect(self, source, p, total):
        base = [source, p.name]
        if p.bin_count:
            self.bin_info.append(
                [
                    *base,
                    p.pos,
                    p.bin_count,
                    p.filled - p.bin_count,
                    total - p.filled,
                    ratio(p.bin_count, p.filled),
                ]
            )
            sums = Counter()
            variants = Counter()
            for (k, interval), n in p.bins.most_common():
                sums[k] += n
                variants[k] += 1
                self.bins.append(
                    [*base, p.pos, k, interval, n, ratio(n, p.bin_count), ratio(n, p.filled)]
                )
            for k, n in sums.most_common():
                self.grades.append([*base, p.pos, k, variants[k], n, ratio(n, p.bin_count)])
        if p.sn:
            counts = Counter()
            for (period, length, tail), n in sorted(p.codes.items()):
                counts[length, tail] += n
                self.per_shift.append(
                    [
                        *base,
                        period,
                        length,
                        tail,
                        n,
                        ratio(n, p.shifts[period]["sn"]),
                        p.time_label or "无对应时间",
                    ]
                )
            for (length, tail), n in counts.most_common():
                self.codes.append(
                    [*base, length, tail, n, ratio(n, p.filled), p.filled, total - p.filled]
                )
        if p.stats.n:
            n = p.stats.n
            zeros = p.stats.zeros
            big = n - p.ref.n - zeros
            self.measures.append(
                [*base, *p.stats.values(), big, total - p.filled, p.filled - n - p.bin_count, p.bin_count]
            )
            self.flags.append(
                [*base, n, zeros, big, ratio(zeros + big, n), p.stats.mean, *p.ref.values()[:5]]
            )
            for period, x in sorted(p.shifts.items()):
                self.by_shift.append(
                    [
                        *base,
                        period,
                        x["n"],
                        x[0],
                        x[999],
                        ratio(x[0] + x[999], x["n"]),
                        p.time_label or "无对应时间",
                    ]
                )

    def publish(self, rep):
        start, end = map(hhmm, self.ctx.shifts)
        shifts = (
            f"白班 {start} 至 {end}，夜班 {end} 至次日 {start}，含起点、不含终点。凌晨归入前一生产日。"
        )
        rep.notes.append(shifts + "仅使用本次返回的对应时间，缺失、冲突或无对应时间均归入未知班次。")
        if self.incoming.filled:
            self.collect("提交输入", self.incoming, self.incoming.filled)
        if self.bins:
            rep.add(
                "分Bin分布",
                "来源 字段 位置 档位 区间 条数 档位占比 非空占比",
                self.bins,
                "位置取字段名。档位前缀和规格区间分别保留。两列占比分母依次为本字段识别出的 Bin 条数和全部非空条数。",
                6,
                1,
            )
            # 关键分 Bin 报告优先显示识别出的档位。
            if self.mode == "bin":
                rep.sections.insert(0, rep.sections.pop())
            if any(row[4] > 1 for row in self.grades):
                rep.add(
                    "同档汇总",
                    "来源 字段 位置 档位 区间种类 条数 档位占比",
                    self.grades,
                    "按同一列的档位标记汇总。区间不同仍按同一档号合计，请结合分Bin分布核对规格变化。",
                    6,
                    1,
                )
            rep.add(
                "档位识别",
                "来源 字段 位置 Bin条数 其他非空 空白 识别率",
                self.bin_info,
                "检查未识别文本或混合数值。Bin 区间不作为实测数值。",
                6,
                1,
            )
        if self.flags:
            self.flags.sort(key=lambda x: -x[5])
            rep.add(
                "数值复核",
                "来源 字段 数值数 零值数 999数 疑似占比 原均值 参考数 参考最小 参考均值 参考最大 参考标准差",
                self.flags,
                "疑似占比按数值数计算。原统计保留 0 和 999，参考列仅排除这两类值，不判定产品不良。",
                5,
                1,
            )
            rep.add(
                "实测数值",
                "来源 字段 数值数 最小值 均值 最大值 样本标准差 零值数 999数 空白 其他非数值 Bin条数",
                self.measures,
                "按原始有限数值统计。标准差为样本标准差。混合列单列 Bin 条数，空白不补零。",
                4,
                1,
            )
            rep.add(
                "班次数值",
                "来源 字段 班次 数值数 零值数 999数 疑似占比 时间依据",
                self.by_shift,
                shifts + "疑似占比按组内数值数计算。",
                6,
                1,
            )
            if self.examples:
                n = sum(r[3] + r[4] for r in self.flags)
                rep.alerts.append(f"数值 0 或 999 共 {n:,} 处，请复核。")
                rep.add(
                    "数值定位",
                    "来源 字段 数据行 输入或SN 原值 班次 对应时间",
                    self.examples,
                    "按读取顺序保留前 200 处。数据行从 1 开始，不计表头。汇总计入全部记录。",
                    -1,
                )
        if self.codes:
            rep.add(
                "SN码型分布",
                "来源 字段 位数 尾码 条数 非空占比 非空 空白",
                self.codes,
                "去除首尾空白，按位数和末位字符联合分组，保留大小写与前导零。命中查找键按实际保留行计次。",
                5,
                1,
            )
            rep.add(
                "班次码型",
                "来源 字段 班次 位数 尾码 条数 班内占比 时间依据",
                self.per_shift,
                shifts + "占比按同来源、同字段、同班次非空数计算。",
                6,
                1,
            )
            if self.dates:
                rep.add(
                    "生产日班次",
                    "来源 字段 生产日 班次 位数 尾码 条数 班内占比 班内总数",
                    self.dates,
                    shifts + "按生产日及班次分别统计码型，重复出现按记录计次。",
                    7,
                    1,
                )
