"""The guide (web/guide.md) as a page. Knows only the Markdown the guide uses: headings, lists, tables, bold, code, links."""
import html
import re
from pathlib import Path

STYLE = """body{font:15px/1.55 system-ui,sans-serif;background:#15161c;color:#e2e3ea;max-width:760px;margin:0 auto;padding:18px 24px 60px}
h1{font-size:23px;margin:0 0 6px}h2{font-size:18px;margin:34px 0 6px;padding-top:12px;border-top:1px solid #30323d}h3{font-size:15px;margin:20px 0 4px}
p,ul,ol{margin:8px 0}li{margin:4px 0}a{color:#8ab8ff}code{background:#262832;border-radius:4px;padding:1px 5px;font-size:13px;overflow-wrap:anywhere}
table{border-collapse:collapse;margin:10px 0}td,th{border:1px solid #383b49;padding:5px 10px;text-align:left;vertical-align:top}
nav{columns:2;font-size:14px;margin:12px 0}nav a{display:block;padding:2px 0;text-decoration:none}
section:target{animation:flash 2.2s ease-out;border-radius:6px}
@keyframes flash{0%,35%{background:#33415f;box-shadow:0 0 0 8px #33415f}100%{background:#33415f00;box-shadow:0 0 0 8px #33415f00}}"""


def slug(title):
    """The name GitHub gives a heading, so that the same links work in both places."""
    return re.sub(r"[^\w\- ]", "", title.lower()).strip().replace(" ", "-")


def words(text):
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: f'<a href="{html.escape(m[2])}"' + (
        "" if m[2].startswith("#") else ' target="_blank" rel="noopener"') + f">{m[1]}</a>", text)


def page(path):
    path = Path(path)                           # the repository is without it, the download has it
    text = path.read_text(encoding="utf-8") if path.is_file() else "# Guide\n\nThe guide comes with the download. This copy was made from the source, which is without it."
    out, parts, inside = [], [], []             # inside: the levels of the sections still open
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        if heading := re.match(r"(#+) (.+)", lines[0]):
            level, title = len(heading[1]), heading[2]
            while inside and inside[-1] >= level:
                out.append("</section>")
                inside.pop()
            if level > 1:                       # a link to a section makes all of it flash
                out.append(f'<section id="{slug(title)}">')
                inside.append(level)
            out.append(f"<h{level}>{words(title)}</h{level}>")
            if level == 1:
                out.append("<nav></nav>")
            if level == 2:
                parts.append(f'<a href="#{slug(title)}">{words(title)}</a>')
            lines = lines[1:]
        if not lines:
            continue
        if lines[0].startswith("|"):
            rows = [[words(cell.strip()) for cell in line.strip().strip("|").split("|")] for line in lines]
            out.append("<table>" + "".join("<tr>" + "".join(f"<{tag}>{cell}</{tag}>" for cell in row) + "</tr>"
                                           for tag, row in [("th", rows[0]), *(("td", row) for row in rows[2:])]) + "</table>")
        elif mark := re.match(r"(- |\d+\. )", lines[0]):
            tag = "ul" if mark[1] == "- " else "ol"
            items = re.split(r"\n(?=- |\d+\. )", "\n".join(lines))
            out.append(f"<{tag}>" + "".join("<li>" + words(re.sub(r"\s*\n\s*", " ", re.sub(r"^(- |\d+\. )", "", item)))
                                            + "</li>" for item in items) + f"</{tag}>")
        else:
            out.append("<p>" + words(" ".join(lines)) + "</p>")
    out += ["</section>"] * len(inside)
    body = "\n".join(out).replace("<nav></nav>", f"<nav>{''.join(parts)}</nav>", 1)
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Guide</title><style>{STYLE}</style>{body}</html>'
