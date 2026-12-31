"""单文件、无脚本的离线阅读版。只输出转义文本和本地样式。"""

from __future__ import annotations

from html import escape
from shutil import copyfileobj
from tempfile import TemporaryFile

from .files import local_path
from .workbook import percent

HEAD = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'; connect-src 'none'">
<meta name="referrer" content="no-referrer"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SqlAngel · 离线数据分析</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f7f6f1;color:#40392f;font:15px/1.65 system-ui,sans-serif}
main{max-width:1500px;margin:auto;padding:3vw}header{font-weight:700;color:#846024;letter-spacing:.14em}
h1{font-size:30px;margin:12px 0 0}p{margin:6px 0 12px;color:#70634e;overflow-wrap:anywhere}
nav{display:flex;flex-wrap:wrap;gap:8px;margin:24px 0}a{color:#594627;text-decoration:none;padding:6px 12px;border-radius:6px;background:#ede3cd}
article,.cards div{border:1px solid #dad1be;border-radius:14px;background:white;padding:20px;margin:16px 0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(146px,1fr));gap:12px}
b{display:block;font-size:29px;color:#62471d}.scroll{overflow:auto;max-height:65vh}
table{border-spacing:0;min-width:100%;font-size:14px;white-space:nowrap;text-align:left;font-variant-numeric:tabular-nums}
td,th{padding:8px 13px;border-bottom:1px solid #ece8df}th{position:sticky;top:0;background:#f4efe4;color:#695231}tr:hover{background:#f8f6f0}
td.wrap{white-space:pre-wrap;overflow-wrap:anywhere;min-width:260px;max-width:600px}
h2{font-size:20px;margin:0}article a{float:right;font-size:13px}
aside{background:#fff1d6;padding:8px 12px;color:#855523}small{color:#826e52}
@media print{.scroll{max-height:none;overflow:visible}nav,a{display:none}table{white-space:normal;font-size:9pt}td,th{overflow-wrap:anywhere;padding:3px}}
</style></head><body><main id="top"><header>SqlAngel　 /　 本地离线报告</header>"""


def esc(value):
    return escape(str(value))


def export_html(rep, path, progress=None):
    dest = local_path(path)
    if dest.suffix.lower() != ".html":
        raise ValueError("请选择 HTML 文件")
    with TemporaryFile(mode="w+b") as buf:

        def emit(text):
            buf.write(text.encode("utf-8"))

        emit(HEAD)
        emit(
            f"<h1>{esc(rep.title)}</h1><p>{esc(rep.project)}　·　{esc(rep.created)}　·　含业务数据，请妥善保管</p>"
        )
        emit('<div class="cards">')
        for name, n in rep.cards:
            emit(f"<div>{esc(name)}<b>{n:,}</b></div>")
        emit("</div>")
        for s in rep.alerts:
            emit(f"<aside>{esc(s)}</aside>")
        emit("<nav>")
        for i, s in enumerate(rep.sections):
            emit(f'<a href="#s{i}">{esc(s.title)}</a>')
        emit("</nav><details><summary>统计范围与说明</summary>")
        for note in rep.notes:
            emit(f"<p>{esc(note)}</p>")
        emit("</details>")
        for i, s in enumerate(rep.sections):
            emit(
                f'<article id="s{i}"><a href="#top">返回目录 ↑</a><h2>{esc(s.title)}　<small>{len(s.rows):,} 项</small></h2><p>{esc(s.note)}</p><div class="scroll"><table><thead><tr>'
            )
            for h in s.columns:
                emit("<th>" + esc(h) + "</th>")
            emit("</tr></thead><tbody>")
            for row in s.rows:
                emit("<tr>")
                for h, v in zip(s.columns, row):
                    if percent(h) and isinstance(v, (float, int)):
                        w = min(100, max(0, 100 * v))
                        emit(
                            f'<td style="background:linear-gradient(to right,#f1dfb7 {w:.3f}%,transparent {w:.3f}%)">{v:.2%}</td>'
                        )
                    else:
                        text = "—" if v is None else esc(v)
                        cls = ' class="wrap"' if len(text) > 65 else ""
                        emit(f"<td{cls}>{text}</td>")
                emit("</tr>")
            emit("</tbody></table></div></article>")
        emit("</main></body></html>")
        buf.seek(0)
        with dest.open("xb") as out:
            try:
                copyfileobj(buf, out)
            except Exception:
                out.close()
                dest.unlink(missing_ok=True)
                raise
    return str(dest)
