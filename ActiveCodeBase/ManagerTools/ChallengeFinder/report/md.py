"""A small Markdown to HTML converter, enough for GUIDE.md and ARCHITECTURE.md (headings, paragraphs, tables,
fenced code, nested lists, block quotes, rules, inline code, bold, italic and links). Standard library only.

parse(text) returns a list of blocks:
    ("h", level, title)            a heading
    ("html", html)                everything else, already converted
"""
import html
import re


def slug(title):
    """GitHub-style heading id."""
    t = re.sub(r"[`*_]", "", title).strip().lower()
    t = re.sub(r"[^\w\- ]", "", t)
    return t.replace(" ", "-")


def inline(text, link_prefix=""):
    codes = []

    def keep(m):
        codes.append(m.group(1))
        return "\x00%d\x00" % (len(codes) - 1)
    t = re.sub(r"`([^`]+)`", keep, text)
    t = html.escape(t, quote=False)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?![*\w])", r"<em>\1</em>", t)

    def link(m):
        label, href = m.group(1), m.group(2)
        if href.startswith("#"):
            return '<a href="#%s%s" class="xref" data-ref="%s">%s</a>' % (link_prefix, href[1:], href[1:], label)
        return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (href, label)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, t)
    t = re.sub(r"\x00(\d+)\x00", lambda m: "<code>%s</code>" % html.escape(codes[int(m.group(1))], quote=False), t)
    return t


def split_row(line):
    """Split a table row on pipes that are not inside backticks."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    cells, cur, in_code = [], "", False
    for ch in s:
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def table(lines, link_prefix):
    head = split_row(lines[0])
    aligns = []
    for c in split_row(lines[1]):
        c = c.strip()
        aligns.append("right" if c.endswith(":") and not c.startswith(":") else ("center" if c.startswith(":") and c.endswith(":") else ""))
    rows = [split_row(l) for l in lines[2:]]
    out = ['<div class="tablewrap"><table class="dt"><thead><tr>']
    for i, h in enumerate(head):
        out.append("<th>%s</th>" % inline(h, link_prefix))
    out.append("</tr></thead><tbody>")
    for r in rows:
        out.append("<tr>")
        for i in range(len(head)):
            cell = r[i] if i < len(r) else ""
            out.append("<td>%s</td>" % inline(cell, link_prefix))
        out.append("</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


LIST_RE = re.compile(r"^(\s*)([-*]|\d+\.)\s+(.*)$")


def render_list(items, link_prefix):
    """items: [(indent, marker, text_lines)] -> nested <ul>/<ol>."""
    out = []
    stack = []        # (indent, tag)

    def open_list(indent, marker):
        tag = "ol" if marker[0].isdigit() else "ul"
        out.append("<%s>" % tag)
        stack.append((indent, tag))

    def close_to(indent):
        while stack and stack[-1][0] > indent:
            out.append("</li></%s>" % stack.pop()[1])
    first = True
    for indent, marker, lines in items:
        text = inline(" ".join(l.strip() for l in lines), link_prefix)
        if first:
            open_list(indent, marker)
            out.append("<li>%s" % text)
            first = False
            continue
        if indent > stack[-1][0]:
            open_list(indent, marker)
            out.append("<li>%s" % text)
        else:
            close_to(indent)
            out.append("</li><li>%s" % text)
    while stack:
        out.append("</li></%s>" % stack.pop()[1])
    return "".join(out)


def parse(text, link_prefix=""):
    lines = text.replace("\r\n", "\n").split("\n")
    blocks, i, n = [], 0, len(lines)
    para = []

    def flush():
        nonlocal para
        if para:
            blocks.append(("html", "<p>%s</p>" % inline(" ".join(p.strip() for p in para), link_prefix)))
            para = []
    while i < n:
        line = lines[i]
        if line.startswith("```"):
            flush()
            lang = line[3:].strip()
            i += 1
            code = []
            while i < n and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            blocks.append(("html", '<div class="code"><button class="copy" type="button">Copy</button><pre><code%s>%s</code></pre></div>'
                           % (' class="lang-%s"' % lang if lang else "", html.escape("\n".join(code), quote=False))))
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*$", line)
        if m:
            flush()
            blocks.append(("h", len(m.group(1)), m.group(2)))
            i += 1
            continue
        if re.match(r"^\s*(---+|\*\*\*+)\s*$", line):
            flush()
            i += 1
            continue
        if line.lstrip().startswith("|") and i + 1 < n and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            flush()
            tl = []
            while i < n and lines[i].lstrip().startswith("|"):
                tl.append(lines[i])
                i += 1
            blocks.append(("html", table(tl, link_prefix)))
            continue
        if line.startswith(">"):
            flush()
            q = []
            while i < n and lines[i].startswith(">"):
                q.append(lines[i][1:].strip())
                i += 1
            blocks.append(("html", '<aside class="callout">%s</aside>' % inline(" ".join(q), link_prefix)))
            continue
        if LIST_RE.match(line):
            flush()
            items = []
            while i < n:
                lm = LIST_RE.match(lines[i])
                if lm:
                    items.append([len(lm.group(1).expandtabs(4)), lm.group(2), [lm.group(3)]])
                    i += 1
                elif lines[i].strip() == "":
                    j = i
                    while j < n and lines[j].strip() == "":
                        j += 1
                    if j < n and (LIST_RE.match(lines[j]) or lines[j].startswith("   ")) and items:
                        if LIST_RE.match(lines[j]):
                            i = j
                            continue
                        items[-1][2].append(lines[j].strip())
                        i = j + 1
                        continue
                    break
                elif lines[i].startswith("  ") and items:
                    items[-1][2].append(lines[i].strip())
                    i += 1
                else:
                    break
            blocks.append(("html", render_list([tuple(x) for x in items], link_prefix)))
            continue
        if line.strip() == "":
            flush()
            i += 1
            continue
        para.append(line)
        i += 1
    flush()
    return blocks


if __name__ == "__main__":
    import sys
    b = parse(open(sys.argv[1], encoding="utf-8").read())
    print(len(b), "blocks;", sum(1 for x in b if x[0] == "h"), "headings;", sum(x[1].count("<table") for x in b if x[0] == "html"), "tables")
