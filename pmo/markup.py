"""Markdown -> Jira ADF / Jira wiki markup / Confluence storage format.

Supports the subset of Markdown the toolkit generates: headings, paragraphs,
bullet / numbered / task lists (nested by indentation), fenced code, tables,
blockquotes, horizontal rules, and inline bold / italic / code / links.
"""

from __future__ import annotations

import html
import re
from typing import Any

# --------------------------------------------------------------------------- parsing

_INLINE_RE = re.compile(
    r"(?P<code>`[^`]+`)"
    r"|(?P<link>\[[^\]]+\]\([^)\s]+\))"
    r"|(?P<bold>\*\*[^*]+\*\*)"
    r"|(?P<italic>(?<![\w*])\*[^*\s][^*]*\*(?![\w*])|(?<!\w)_[^_\s][^_]*_(?!\w))"
)


def parse_inline(text: str) -> list[dict]:
    """Return spans: {text, marks: set[str], href?}."""
    spans: list[dict] = []
    pos = 0
    for m in _INLINE_RE.finditer(text):
        if m.start() > pos:
            spans.append({"text": text[pos : m.start()], "marks": set()})
        tok = m.group(0)
        if m.group("code"):
            spans.append({"text": tok[1:-1], "marks": {"code"}})
        elif m.group("link"):
            lm = re.match(r"\[([^\]]+)\]\(([^)\s]+)\)", tok)
            spans.append({"text": lm.group(1), "marks": {"link"}, "href": lm.group(2)})
        elif m.group("bold"):
            spans.append({"text": tok[2:-2], "marks": {"strong"}})
        else:
            spans.append({"text": tok[1:-1], "marks": {"em"}})
        pos = m.end()
    if pos < len(text):
        spans.append({"text": text[pos:], "marks": set()})
    return [s for s in spans if s["text"]]


_LIST_RE = re.compile(r"^(?P<indent>\s*)(?P<marker>[-*+]|\d+[.)])\s+(?P<body>.*)$")
_TASK_RE = re.compile(r"^\[(?P<state>[ xX])\]\s+(?P<body>.*)$")


def parse_blocks(md: str) -> list[dict]:
    lines = md.replace("\r\n", "\n").split("\n")
    blocks: list[dict] = []
    i = 0
    para: list[str] = []

    def flush_para() -> None:
        if para:
            blocks.append({"type": "para", "text": " ".join(s.strip() for s in para)})
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            flush_para()
            i += 1
            continue
        if stripped.startswith("```"):
            flush_para()
            lang = stripped[3:].strip()
            buf = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            blocks.append({"type": "code", "lang": lang, "text": "\n".join(buf)})
            i += 1
            continue
        hm = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if hm:
            flush_para()
            blocks.append({"type": "heading", "level": len(hm.group(1)), "text": hm.group(2).strip()})
            i += 1
            continue
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            flush_para()
            blocks.append({"type": "hr"})
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            flush_para()
            header = _split_row(stripped)
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i].strip()))
                i += 1
            blocks.append({"type": "table", "header": header, "rows": rows})
            continue
        if stripped.startswith(">"):
            flush_para()
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip())
                i += 1
            blocks.append({"type": "quote", "text": " ".join(buf)})
            continue
        if _LIST_RE.match(line):
            flush_para()
            items: list[tuple[int, bool, str]] = []
            while i < len(lines):
                lm = _LIST_RE.match(lines[i])
                if lm:
                    items.append(
                        (len(lm.group("indent").expandtabs(4)), lm.group("marker")[0].isdigit(), lm.group("body"))
                    )
                    i += 1
                elif lines[i].strip() and items and lines[i].startswith("  "):
                    ind, ordered, body = items[-1]
                    items[-1] = (ind, ordered, body + " " + lines[i].strip())
                    i += 1
                else:
                    break
            blocks.append(_build_list(items))
            continue
        para.append(line)
        i += 1
    flush_para()
    return blocks


def _split_row(row: str) -> list[str]:
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [c.strip() for c in row.split("|")]


def _build_list(items: list[tuple[int, bool, str]]) -> dict:
    """Turn (indent, ordered, text) tuples into a nested list block."""

    def build(idx: int, base: int) -> tuple[dict, int]:
        ordered = items[idx][1]
        lst = {"type": "list", "ordered": ordered, "items": []}
        while idx < len(items):
            ind, _, body = items[idx]
            if ind < base:
                break
            if ind > base and lst["items"]:
                child, idx = build(idx, ind)
                lst["items"][-1]["children"].append(child)
                continue
            task = None
            tm = _TASK_RE.match(body)
            if tm:
                task = tm.group("state").lower() == "x"
                body = tm.group("body")
            lst["items"].append({"text": body, "task": task, "children": []})
            idx += 1
        return lst, idx

    lst, _ = build(0, items[0][0])
    return lst


# --------------------------------------------------------------------------- ADF (Jira Cloud v3)


def _adf_inline(text: str) -> list[dict]:
    out = []
    for s in parse_inline(text):
        node: dict[str, Any] = {"type": "text", "text": s["text"]}
        marks = []
        for mk in sorted(s["marks"]):
            if mk == "link":
                marks.append({"type": "link", "attrs": {"href": s["href"]}})
            else:
                marks.append({"type": mk})
        if marks:
            node["marks"] = marks
        out.append(node)
    return out


def _adf_list(block: dict) -> dict:
    items = []
    for it in block["items"]:
        text = it["text"]
        if it["task"] is not None:
            text = ("☑ " if it["task"] else "☐ ") + text
        content: list[dict] = [{"type": "paragraph", "content": _adf_inline(text)}]
        content += [_adf_list(c) for c in it["children"]]
        items.append({"type": "listItem", "content": content})
    return {"type": "orderedList" if block["ordered"] else "bulletList", "content": items}


def md_to_adf(md: str) -> dict:
    content: list[dict] = []
    for b in parse_blocks(md):
        t = b["type"]
        if t == "heading":
            content.append({"type": "heading", "attrs": {"level": b["level"]}, "content": _adf_inline(b["text"])})
        elif t == "para":
            content.append({"type": "paragraph", "content": _adf_inline(b["text"])})
        elif t == "list":
            content.append(_adf_list(b))
        elif t == "code":
            node: dict[str, Any] = {"type": "codeBlock", "content": [{"type": "text", "text": b["text"] or " "}]}
            if b["lang"]:
                node["attrs"] = {"language": b["lang"]}
            content.append(node)
        elif t == "quote":
            content.append({"type": "blockquote", "content": [{"type": "paragraph", "content": _adf_inline(b["text"])}]})
        elif t == "hr":
            content.append({"type": "rule"})
        elif t == "table":
            rows = [
                {
                    "type": "tableRow",
                    "content": [
                        {"type": "tableHeader", "content": [{"type": "paragraph", "content": _adf_inline(c)}]}
                        for c in b["header"]
                    ],
                }
            ]
            for r in b["rows"]:
                rows.append(
                    {
                        "type": "tableRow",
                        "content": [
                            {"type": "tableCell", "content": [{"type": "paragraph", "content": _adf_inline(c)}]}
                            for c in r
                        ],
                    }
                )
            content.append({"type": "table", "content": rows})
    # ADF rejects empty paragraphs' content arrays containing nothing? (allowed) — keep as is.
    return {"type": "doc", "version": 1, "content": content}


def adf_to_text(node: Any) -> str:
    """Flatten an ADF document (or a plain string) to text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_to_text(n) for n in node)
    t = node.get("type")
    if t == "text":
        return node.get("text", "")
    if t == "hardBreak":
        return "\n"
    inner = adf_to_text(node.get("content", []))
    if t in ("paragraph", "heading", "listItem", "tableRow", "codeBlock", "blockquote"):
        return inner + "\n"
    if t in ("tableCell", "tableHeader"):
        return inner.strip() + " | "
    return inner


# --------------------------------------------------------------------------- Jira wiki markup (Server/DC v2)


def _wiki_inline(text: str) -> str:
    out = []
    for s in parse_inline(text):
        t = s["text"]
        if "code" in s["marks"]:
            t = "{{" + t + "}}"
        elif "link" in s["marks"]:
            t = f"[{t}|{s['href']}]"
        elif "strong" in s["marks"]:
            t = f"*{t}*"
        elif "em" in s["marks"]:
            t = f"_{t}_"
        out.append(t)
    return "".join(out)


def _wiki_list(block: dict, prefix: str = "") -> list[str]:
    sym = prefix + ("#" if block["ordered"] else "*")
    lines = []
    for it in block["items"]:
        text = it["text"]
        if it["task"] is not None:
            text = ("(/) " if it["task"] else "( ) ") + text
        lines.append(f"{sym} {_wiki_inline(text)}")
        for c in it["children"]:
            lines += _wiki_list(c, sym)
    return lines


def md_to_wiki(md: str) -> str:
    out: list[str] = []
    for b in parse_blocks(md):
        t = b["type"]
        if t == "heading":
            out.append(f"h{b['level']}. {_wiki_inline(b['text'])}")
        elif t == "para":
            out.append(_wiki_inline(b["text"]))
        elif t == "list":
            out.append("\n".join(_wiki_list(b)))
        elif t == "code":
            out.append("{code" + (f":{b['lang']}" if b["lang"] else "") + "}\n" + b["text"] + "\n{code}")
        elif t == "quote":
            out.append("{quote}" + _wiki_inline(b["text"]) + "{quote}")
        elif t == "hr":
            out.append("----")
        elif t == "table":
            rows = ["||" + "||".join(_wiki_inline(c) for c in b["header"]) + "||"]
            rows += ["|" + "|".join(_wiki_inline(c) for c in r) + "|" for r in b["rows"]]
            out.append("\n".join(rows))
    return "\n\n".join(out)


# --------------------------------------------------------------------------- Confluence storage (XHTML)


def _st_inline(text: str) -> str:
    out = []
    for s in parse_inline(text):
        t = html.escape(s["text"], quote=False)
        if "code" in s["marks"]:
            t = f"<code>{t}</code>"
        elif "link" in s["marks"]:
            t = f'<a href="{html.escape(s["href"])}">{t}</a>'
        elif "strong" in s["marks"]:
            t = f"<strong>{t}</strong>"
        elif "em" in s["marks"]:
            t = f"<em>{t}</em>"
        out.append(t)
    return "".join(out)


def _st_list(block: dict) -> str:
    if block["items"] and all(it["task"] is not None for it in block["items"]):
        parts = ["<ac:task-list>"]
        for it in block["items"]:
            status = "complete" if it["task"] else "incomplete"
            parts.append(
                f"<ac:task><ac:task-status>{status}</ac:task-status>"
                f"<ac:task-body>{_st_inline(it['text'])}</ac:task-body></ac:task>"
            )
        parts.append("</ac:task-list>")
        return "".join(parts)
    tag = "ol" if block["ordered"] else "ul"
    parts = [f"<{tag}>"]
    for it in block["items"]:
        parts.append("<li>" + _st_inline(it["text"]) + "".join(_st_list(c) for c in it["children"]) + "</li>")
    parts.append(f"</{tag}>")
    return "".join(parts)


_STATUS_RE = re.compile(r"^\s*\[\[(GREEN|AMBER|RED|GREY)(?::([^\]]*))?\]\]\s*$")
_LOZENGE_COLORS = {"GREEN": "Green", "AMBER": "Yellow", "RED": "Red", "GREY": "Grey"}


def status_macro(rag: str, title: str | None = None) -> str:
    color = _LOZENGE_COLORS.get(rag.upper(), "Grey")
    return (
        '<ac:structured-macro ac:name="status">'
        f'<ac:parameter ac:name="colour">{color}</ac:parameter>'
        f'<ac:parameter ac:name="title">{html.escape(title or rag.upper())}</ac:parameter>'
        "</ac:structured-macro>"
    )


def md_to_storage(md: str) -> str:
    out: list[str] = []
    for b in parse_blocks(md):
        t = b["type"]
        if t == "heading":
            out.append(f"<h{b['level']}>{_st_inline(b['text'])}</h{b['level']}>")
        elif t == "para":
            sm = _STATUS_RE.match(b["text"])
            if sm:
                out.append(f"<p>{status_macro(sm.group(1), sm.group(2))}</p>")
            else:
                out.append(f"<p>{_st_inline(b['text'])}</p>")
        elif t == "list":
            out.append(_st_list(b))
        elif t == "code":
            lang = f'<ac:parameter ac:name="language">{html.escape(b["lang"])}</ac:parameter>' if b["lang"] else ""
            body = b["text"].replace("]]>", "]]]]><![CDATA[>")
            out.append(
                f'<ac:structured-macro ac:name="code">{lang}'
                f"<ac:plain-text-body><![CDATA[{body}]]></ac:plain-text-body></ac:structured-macro>"
            )
        elif t == "quote":
            out.append(f"<blockquote><p>{_st_inline(b['text'])}</p></blockquote>")
        elif t == "hr":
            out.append("<hr/>")
        elif t == "table":
            rows = ["<tr>" + "".join(f"<th>{_st_inline(c)}</th>" for c in b["header"]) + "</tr>"]
            for r in b["rows"]:
                rows.append("<tr>" + "".join(f"<td>{_cell(c)}</td>" for c in r) + "</tr>")
            out.append("<table><tbody>" + "".join(rows) + "</tbody></table>")
    return "\n".join(out)


def _cell(c: str) -> str:
    sm = _STATUS_RE.match(c)
    return status_macro(sm.group(1), sm.group(2)) if sm else _st_inline(c)
