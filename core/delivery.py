"""同目录核对清单。保存期间有未完成标记，成功后再移除。"""

from __future__ import annotations

from datetime import datetime
from collections import Counter

from .exporter import save_csv, save_xlsx, safe_filename


def check_counts(result, src):
    if "tables" in result and not result["tables"]:
        raise ValueError("没有返回请求的数据表")
    counts = Counter()
    examples = []
    for part in result.get("tables", [result]):
        trace = part["trace"]
        if len(trace) != len(src.codes):
            raise ValueError("核对失败，输入数与核对记录数不符")
        pos = 1
        for key, record in zip(src.codes, trace):
            if key != record.code or pos != record.first or record.last < pos:
                raise ValueError(f"核对失败，{pos} 行输入顺序或输出范围不符")
            pos = record.last + 1
            counts[record.status] += 1
            if record.status != "完整命中" and len(examples) < 10:
                examples.append(
                    f"{part.get('name', '')} {record.code} · {record.status}  {record.detail[:260]}"
                )
        if pos != len(part["rows"]) + 1:
            raise ValueError("核对失败，结果行数不符")
    result["source"] = src
    result["counts"] = counts
    result["examples"] = examples
    result.setdefault("created", datetime.now().isoformat(timespec="seconds"))


def save_check(path, result, names):
    src = result["source"]
    project = result.get("project", "")

    def lines():
        for n, code, state, detail in src.skipped:
            yield [result["created"], src.title, n, code, "", "", state, "", "", "", "", detail, project]
        for part in result.get("tables", [result]):
            name = part.get("name", result["module"])
            for n, r in zip(src.lines, part["trace"]):
                yield [
                    result["created"],
                    src.title,
                    n,
                    r.code,
                    name,
                    names.get(name, ""),
                    r.status,
                    r.first,
                    r.last,
                    r.matches,
                    r.when,
                    " | ".join(filter(None, [src.notes.get(n), r.detail])),
                    project,
                ]

    save_csv(
        path,
        [
            "任务时间",
            "来源",
            "源行号",
            "输入码",
            "模块或数据表",
            "结果文件",
            "状态",
            "起始数据行",
            "结束数据行",
            "匹配数（适用时）",
            "采用时间",
            "详情",
            "项目",
        ],
        lines(),
    )


def time_manifest(path, result, names, auto=False):
    parts = {t["name"]: t for t in result["tables"]}
    output = []
    for name in result["requested"]:
        t = parts.get(name)
        errors = [e["error"] for e in result["errors"] if e["table"] == name]
        written = bool(t and (not auto or t.get("saved")))
        status = (
            "查询失败" if not t else "保存失败" if not written else "截断" if t["truncated"] else "已保存"
        )
        if written and t.get("missing"):
            status += "（缺列）"
        output.append(
            [
                name,
                result["begin"],
                result["exclusive"],
                result["filter"],
                status,
                len(t["rows"]) if t else "",
                len(t["rows"]) if written else 0,
                names.get(name, "") if written else "",
                "是" if t and t["truncated"] else "否",
                "、".join(t["dropped"]) if t else "",
                " | ".join(errors),
                "、".join(t.get("missing", [])) if t else "",
                t.get("blank_sn", 0) if t else "",
                result.get("project", ""),
            ]
        )
    save_csv(
        path,
        [
            "表名",
            "起点（含）",
            "终点（不含）",
            "SN过滤",
            "状态",
            "保留行数",
            "保存行数",
            "结果文件",
            "超过上限",
            "全空列",
            "查询或首次保存异常",
            "字段缺失或不可见（留空）",
            "空SN行数",
            "项目",
        ],
        output,
    )


def export_jobs(jobs, fmt, result, progress=None):
    base = jobs[0][0]
    base.parent.mkdir(parents=True, exist_ok=True)
    prefix = base.name if len(jobs) == 1 else "多表结果"
    check = base.parent / (prefix + "_核对.csv")
    flag = base.parent / (prefix + "_未完成.txt")
    flag.write_text("本批尚未完成，请勿作为完整结果使用。", encoding="utf-8")
    files = {}
    if "source" in result:
        check_counts(result, result["source"])
    for path, sheets in jobs:
        if fmt == "csv":
            _, headers, rows = sheets[0]
            save_csv(path, headers, rows)
        else:
            save_xlsx(path, sheets)
        for name, _, _ in sheets:
            files[name] = path.name
    if "requested" in result:
        time_manifest(check, result, files)
    else:
        if len(jobs) == 1:
            files[result["module"]] = base.name
        save_check(check, result, files)
    flag.unlink()
    return str(check)


def write_metrics(folder, module, result):
    rows = result.get("metrics")
    if not rows:
        return
    try:
        path = folder / (
            safe_filename(module) + "_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".csv"
        )
        save_csv(
            path,
            [
                "表",
                "字段",
                "方式",
                "本次查找起始键序号",
                "键数",
                "读回行数(-1失败)",
                "execute秒",
                "到首块秒(含execute)",
                "fetch累计秒",
                "总秒",
                "外批输入起点",
                "外批输入终点",
            ],
            rows,
        )
        result["metric_note"] = f"性能明细 {path}"
    except Exception as exc:
        result["metric_note"] = f"性能明细写入失败 {exc}"
