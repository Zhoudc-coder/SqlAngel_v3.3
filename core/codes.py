"""项目内的码型规则，长度与尾码在加载时编译，逐行识别不读取配置文件。"""

from .multi_code import CA_ARM, CODE_ORDER, _SUFFIX_MAP


M2590_ORDER = [
    "SN48",
    "Bracket_SN",
    "CS_SN",
    "Slider_SN",
    "Bracket_MD_S_C2590P002__Sn",
    "Bracket_TB_S_C2590P003__Sn",
    "Bracket_TB_N_C2590P005__Sn",
    "Swing_Arm_C2590P014",
    "Arm_Base_C2590P006",
    CA_ARM,
    "Swing_Arm_Mirror_C2590P015",
    "Swing_Arm_Mid_C2590P030",
    "Arm_Base_Mid_C2590P007",
    "Sink_Floor_SN",
]


def presets(project):
    rules = {k: {"length": 0, "suffix": ""} for k in CODE_ORDER}
    if project == "p1":
        for suffix, kind in _SUFFIX_MAP.items():
            rules[kind] = {"length": 9, "suffix": suffix}
        rules["SN48"]["length"] = 48
        rules["Sink_Floor_SN"] = {"length": 18, "suffix": "A,B"}
    elif project == "p2":
        rules = {k: {"length": 0, "suffix": ""} for k in M2590_ORDER}
        for k, v in {
            "Slider_SN": "V",
            CA_ARM: "5",
            "Swing_Arm_C2590P014": "S",
            "Arm_Base_C2590P006": "A",
            "Swing_Arm_Mirror_C2590P015": "T",
            "Swing_Arm_Mid_C2590P030": "R",
            "Arm_Base_Mid_C2590P007": "B",
        }.items():
            rules[k] = dict(length=9, suffix=v)
        rules["SN48"] = dict(length="40,48", suffix="")
        rules["Sink_Floor_SN"] = dict(length=18, suffix="A,B")
        rules["Bracket_SN"] = {"length": 9, "suffix": "K"}
        rules["CS_SN"] = {"length": 9, "suffix": "C"}
    elif project == "legacy_p2":
        rules["Bracket_SN"] = {"length": 9, "suffix": "K"}
        rules["CS_SN"] = {"length": 9, "suffix": "C"}
    return rules


class CodeRules:
    def __init__(self, rules):
        self.order = M2590_ORDER if set(rules) == set(M2590_ORDER) else CODE_ORDER
        if set(rules) != set(self.order):
            raise ValueError("码型清单不完整或存在未知类别")
        self.index = {}
        self.rules = {}
        for kind in self.order:
            item = rules[kind]
            n = item["length"]
            if isinstance(n, str) and kind == "SN48":
                try:
                    lengths = sorted(set(int(x.strip()) for x in n.replace("，", ",").split(",")))
                except ValueError:
                    raise ValueError("明码位数应是整数，多种位数用逗号分隔") from None
            elif type(n) is int:
                lengths = [n]
            else:
                raise ValueError(f"{kind} 位数不是整数")
            if (
                not lengths
                or min(lengths) < 0
                or max(lengths) > 128
                or (0 in lengths and len(lengths) > 1)
            ):
                raise ValueError(f"{kind} 位数应在 1 到 128 之间，单独填 0 停用")
            raw = item["suffix"].strip().replace("，", ",").upper()
            tails = list(dict.fromkeys(v.strip() for v in raw.split(",")))
            if raw and any(not t or len(t) > min(lengths) or any(c.isspace() for c in t) for t in tails):
                raise ValueError(f"{kind} 尾码无效，停用时请清空尾码")
            self.rules[kind] = {
                "length": lengths[0] if len(lengths) == 1 else ",".join(map(str, lengths)),
                "suffix": ",".join(tails),
            }
            for length in lengths:
                if not length:
                    continue
                index = self.index.setdefault(length, [])
                for other, endings in index:
                    if any(a.endswith(b) or b.endswith(a) for a in endings for b in tails):
                        raise ValueError(
                            f"{kind} 与 {other} 的 {length} 位码规则重叠，请调整尾码或停用其中一项。"
                        )
                index.append((kind, tuple(tails)))

    def detect(self, value):
        code = (value or "").strip()
        upper = code.upper()
        for kind, tails in self.index.get(len(code), ()):
            if upper.endswith(tails):
                if kind != "SN48" and any(c.isspace() for c in code):
                    return None
                return kind
        return None

    def describe(self, kind):
        item = self.rules[kind]
        if not item["length"]:
            return "未启用"
        tail = item["suffix"].replace(",", " / ")
        return f"{item['length']} 位" + (f" · {tail} 结尾" if tail else " · 不限尾码")
