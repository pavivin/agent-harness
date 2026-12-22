#!/usr/bin/env python3
"""Build a well-typeset Google Doc from a small Markdown subset, via Docs API batchUpdate requests.

Three phases (one documents.batchUpdate call each, documents.get between):
  phase1 SPEC.md [--clear-end N] [--rev REV]      -> requests: (optional clear) + all text + paragraph/text styles,
                                                     tables as placeholder lines  "⟦T0⟧", "⟦T1⟧", ...
  phase2 SPEC.md DOC.json                           -> requests: replace placeholders with filled tables (bottom-up)
  phase3 SPEC.md DOC.json                           -> requests: table borders, padding, column widths, header bold,
                                                     cell fonts, rows kept on one page, inline styles inside cells
  fix    SPEC.md DOC.json                           -> re-apply heading sizes and column widths only
  "%% widths 80 60 120" on the line before a table fixes its column widths (pt, scaled to the text width)
Markdown subset:
  # Title            ## Heading 1        ### Heading 2       #### Heading 3
  plain line = paragraph (blank line separates)    "- " bullet    "1. " numbered    "> " note (shaded)
  ```  fenced code block  ```
  | a | b |  table (first row = header; a separator row |---| is optional and ignored)
  inline: **bold**, `code`, [text](url); bare #channel tokens become code automatically
  "~" alone on a line = small gray meta line (use right after the title)
Prints JSON {"requests": [...], "writeControl": {...}} to stdout: the body of a documents.batchUpdate call.
DOC.json is the response of documents.get.

Theme: set DOC_DESIGN_THEME to a JSON file to change fonts and colours. All keys are optional:
  {"body_font": "Inter", "mono_font": "Roboto Mono", "ink": "#212124", "muted": "#6B6B73",
   "rule": "#CCCCD1", "code_bg": "#F1F2F4", "note_bg": "#F6F6F7"}
An unknown key, a bad colour or an unreadable file stops the script.
"""
import json, os, re, sys

# ---------- design tokens (writing rules + Butterick, Practical Typography) ----------
BODY_FONT = "Inter"
MONO_FONT = "Roboto Mono"
INK = (0.13, 0.13, 0.14)        # near-black text
MUTED = (0.42, 0.42, 0.45)      # meta lines, captions
RULE = (0.80, 0.80, 0.82)       # thin table lines
CODE_BG = (0.945, 0.949, 0.957) # light gray behind code
NOTE_BG = (0.965, 0.965, 0.97)
SIZES = {"TITLE": 22, "HEADING_1": 14, "HEADING_2": 12, "HEADING_3": 10.5, "NORMAL_TEXT": 10.5}
WEIGHT = {"TITLE": 700, "HEADING_1": 600, "HEADING_2": 600, "HEADING_3": 600}
CONTENT_W = 612 - 2 * 90  # Letter width minus margins, pt
SPACE = {  # (above, below) in pt
    "TITLE": (0, 4), "HEADING_1": (20, 6), "HEADING_2": (14, 4), "HEADING_3": (10, 2),
    "NORMAL_TEXT": (0, 7), "LIST": (0, 3), "LIST_LAST": (0, 8), "META": (0, 14), "CODE": (2, 8), "NOTE": (4, 10),
}
LINE = {"TITLE": 100, "HEADING": 105, "BODY": 125, "LIST": 120, "TABLE": 110, "CODE": 110}
TABLE_SIZE = 9.5
CODE_SIZE = 9
PAD = 4.32   # 0.06 in
RULE_W = 0.5
MARGIN_LR = 90  # 1.25 in -> ~85 characters per line at 10.5 pt

def load_theme(path):
    try:
        with open(path, encoding="utf-8") as f:
            theme = json.load(f)
    except (OSError, ValueError) as e:
        sys.exit(f"DOC_DESIGN_THEME: cannot read {path}: {e}")
    if not isinstance(theme, dict):
        sys.exit("DOC_DESIGN_THEME: the file must hold a JSON object.")
    for key, value in theme.items():
        if key in ("body_font", "mono_font") and isinstance(value, str) and value:
            globals()[key.upper()] = value
        elif (key in ("ink", "muted", "rule", "code_bg", "note_bg")
              and isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)):
            globals()[key.upper()] = tuple(int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
        else:
            sys.exit(f"DOC_DESIGN_THEME: unknown key or bad value: {key}={value!r}")

def rgb(c): return {"color": {"rgbColor": {"red": c[0], "green": c[1], "blue": c[2]}}}
def u16(s): return len(s.encode("utf-16-le")) // 2

# ---------- parsing ----------
INLINE = re.compile(r"\*\*(.+?)\*\*|`(.+?)`|\[([^\]]+)\]\(((?:[^()]|\([^()]*\))+)\)|(?<![\w`/])(#[a-z0-9][\w\-*]*)")

def inline(text):
    """-> plain text, list of (start, end, kind, extra) in UTF-16 units relative to text start"""
    out, marks, pos = "", [], 0
    for m in INLINE.finditer(text):
        out += text[pos:m.start()]
        s = u16(out)
        if m.group(1) is not None:
            bold, inner = inline(m.group(1))
            out += bold
            marks += [(s + a, s + z, k, x) for a, z, k, x in inner]
            marks.append((s, u16(out), "bold", None))  # last, so code inside stays bold
        elif m.group(2) is not None:
            out += m.group(2); marks.append((s, u16(out), "code", None))
        elif m.group(3) is not None:
            out += m.group(3); marks.append((s, u16(out), "link", m.group(4)))
        else:
            out += m.group(5); marks.append((s, u16(out), "code", None))
        pos = m.end()
    out += text[pos:]
    return out, marks

WIDTHS = []  # optional per-table column widths in pt, from "%% widths 80 60 ..." lines

def split_cells(line):
    """Cells of a table row; a "|" inside backticks does not split."""
    row, cells, start = line.strip().strip("|"), [], 0
    for m in re.finditer(r"`[^`]*`|\|", row):
        if m.group() == "|":
            cells.append(row[start:m.start()]); start = m.end()
    cells.append(row[start:])
    return [c.strip() for c in cells]

def parse(md):
    blocks, lines, i = [], md.splitlines(), 0
    WIDTHS.clear(); pending = None
    while i < len(lines):
        l = lines[i]
        if not l.strip():
            i += 1; continue
        if l.startswith("%% widths"):
            pending = [float(x) for x in l.split()[2:]]; i += 1; continue
        if l.startswith("```"):
            j = i + 1; buf = []
            while j < len(lines) and not lines[j].startswith("```"):
                buf.append(lines[j]); j += 1
            if "\n".join(buf):  # an empty block would give a zero-length range
                blocks.append(("code", "\n".join(buf)))
            i = j + 1; continue
        if l.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = split_cells(lines[i])
                dashes = 1 if len(rows) == 1 else 2  # one dash only right under the header, else it is data
                if not all(re.fullmatch(r":?-{%d,}:?" % dashes, c) for c in cells):
                    rows.append(cells)
                i += 1
            n = max(len(r) for r in rows)
            WIDTHS.append(pending); pending = None
            blocks.append(("table", [r + [""] * (n - len(r)) for r in rows])); continue
        m = re.match(r"(#{1,4}) (.*)", l)
        if m:
            kind = {1: "TITLE", 2: "HEADING_1", 3: "HEADING_2", 4: "HEADING_3"}[len(m.group(1))]
            if m.group(2).strip():
                blocks.append((kind, m.group(2)))
            i += 1; continue
        if l.strip() == "~":
            i += 1
            if i < len(lines) and lines[i].strip():
                blocks.append(("meta", lines[i])); i += 1
            continue
        if l.startswith("- "):
            if l[2:].strip():
                blocks.append(("bullet", l[2:]))
            i += 1; continue
        m = re.match(r"\d+\. (.*)", l)
        if m:
            if m.group(1).strip():
                blocks.append(("number", m.group(1)))
            i += 1; continue
        if l.startswith("> "):
            if l[2:].strip():
                blocks.append(("note", l[2:]))
            i += 1; continue
        blocks.append(("para", l)); i += 1
    return blocks

# ---------- phase 1 ----------
def phase1(md, clear_end=None, rev=None):
    blocks = parse(md)
    req, text, spans = [], "", []   # spans: (kind, start, end, marks)
    tcount = 0
    # The Docs API needs a paragraph before every table: phase 2 cannot insert a table at index 0, or
    # delete a placeholder whose newline sits directly before the next table.
    spaced = []
    for b in blocks:
        if b[0] == "table" and (not spaced or spaced[-1][0] == "table"):
            spaced.append(("spacer", ""))
        spaced.append(b)
    blocks = spaced
    for b in blocks:
        kind, val = b
        if kind == "table":
            t = f"⟦T{tcount}⟧"; tcount += 1; marks = []
        elif kind == "code":
            t, marks = val, []
        else:
            t, marks = inline(val)
        s = 1 + u16(text)
        text += t + "\n"
        spans.append((kind, s, 1 + u16(text), marks, b))
    if clear_end and clear_end > 2:
        req.append({"deleteContentRange": {"range": {"startIndex": 1, "endIndex": clear_end - 1}}})
    req.append({"insertText": {"location": {"index": 1}, "text": text}})
    end_all = 1 + u16(text)
    req.append({"deleteParagraphBullets": {"range": {"startIndex": 1, "endIndex": end_all + 1}}})  # incl. trailing paragraph
    req.append({"updateParagraphStyle": {"range": {"startIndex": end_all, "endIndex": end_all + 1},
        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT", "shading": {"backgroundColor": {}},
                           "indentStart": {"magnitude": 0, "unit": "PT"}, "indentFirstLine": {"magnitude": 0, "unit": "PT"}},
        "fields": "namedStyleType,shading,borderLeft,indentStart,indentFirstLine"}})
    req.append({"updateDocumentStyle": {"documentStyle": {"marginLeft": {"magnitude": MARGIN_LR, "unit": "PT"},
                "marginRight": {"magnitude": MARGIN_LR, "unit": "PT"}}, "fields": "marginLeft,marginRight"}})
    # base text style for everything
    req.append({"updateTextStyle": {"range": {"startIndex": 1, "endIndex": end_all},
        "textStyle": {"weightedFontFamily": {"fontFamily": BODY_FONT, "weight": 400}, "bold": False, "italic": False,
                      "fontSize": {"magnitude": SIZES["NORMAL_TEXT"], "unit": "PT"}, "foregroundColor": rgb(INK)},
        "fields": "weightedFontFamily,bold,italic,fontSize,foregroundColor"}})
    lists = []  # (kind, start, end) runs
    for idx, (kind, s, e, marks, b) in enumerate(spans):
        nxt = spans[idx + 1][0] if idx + 1 < len(spans) else None
        named, above, below, line, extra = "NORMAL_TEXT", *SPACE["NORMAL_TEXT"], LINE["BODY"], {}
        if kind in ("TITLE", "HEADING_1", "HEADING_2", "HEADING_3"):
            named = kind; above, below = SPACE[kind]
            line = LINE["TITLE"] if kind == "TITLE" else LINE["HEADING"]
            extra = {"keepWithNext": True}
            req.append({"updateTextStyle": {"range": {"startIndex": s, "endIndex": e - 1},
                "textStyle": {"fontSize": {"magnitude": SIZES[kind], "unit": "PT"}, "bold": True,
                              "weightedFontFamily": {"fontFamily": BODY_FONT, "weight": WEIGHT[kind]}},
                "fields": "fontSize,bold,weightedFontFamily"}})
        elif kind == "meta":
            above, below = SPACE["META"]
            req.append({"updateTextStyle": {"range": {"startIndex": s, "endIndex": e - 1},
                "textStyle": {"foregroundColor": rgb(MUTED), "fontSize": {"magnitude": 9.5, "unit": "PT"}},
                "fields": "foregroundColor,fontSize"}})
        elif kind in ("bullet", "number"):
            last = nxt != kind
            above, below = SPACE["LIST_LAST" if last else "LIST"]; line = LINE["LIST"]
            if lists and lists[-1][0] == kind and lists[-1][2] == s:
                lists[-1] = (kind, lists[-1][1], e)
            else:
                lists.append((kind, s, e))
        elif kind == "code":
            above, below = SPACE["CODE"]; line = LINE["CODE"]
            extra = {"shading": {"backgroundColor": rgb(CODE_BG)}, "indentStart": {"magnitude": 6, "unit": "PT"},
                     "indentEnd": {"magnitude": 6, "unit": "PT"}}
            req.append({"updateTextStyle": {"range": {"startIndex": s, "endIndex": e - 1},
                "textStyle": {"weightedFontFamily": {"fontFamily": MONO_FONT, "weight": 400},
                              "fontSize": {"magnitude": CODE_SIZE, "unit": "PT"}},
                "fields": "weightedFontFamily,fontSize"}})
        elif kind == "note":
            above, below = SPACE["NOTE"]
            extra = {"shading": {"backgroundColor": rgb(NOTE_BG)},
                     "borderLeft": {"color": rgb(MUTED), "width": {"magnitude": 2, "unit": "PT"},
                                    "padding": {"magnitude": 8, "unit": "PT"}, "dashStyle": "SOLID"},
                     "indentStart": {"magnitude": 12, "unit": "PT"}, "indentFirstLine": {"magnitude": 12, "unit": "PT"}}
        elif kind in ("table", "spacer"):
            above, below = 0, 0
        ps = {"namedStyleType": named, "spaceAbove": {"magnitude": above, "unit": "PT"},
              "spaceBelow": {"magnitude": below, "unit": "PT"}, "lineSpacing": line}
        ps.update(extra)
        req.append({"updateParagraphStyle": {"range": {"startIndex": s, "endIndex": e},
                    "paragraphStyle": ps, "fields": ",".join(ps.keys())}})
        for (a, z, mk, x) in marks:
            req.extend(mark_req(s + a, s + z, mk, x))
    for kind, s, e in lists:
        req.append({"createParagraphBullets": {"range": {"startIndex": s, "endIndex": e - 1},
            "bulletPreset": "BULLET_DISC_CIRCLE_SQUARE" if kind == "bullet" else "NUMBERED_DECIMAL_ALPHA_ROMAN"}})
    out = {"requests": req}
    if rev: out["writeControl"] = {"requiredRevisionId": rev}
    return out

def mark_req(a, z, kind, extra):
    if kind == "bold":
        return [{"updateTextStyle": {"range": {"startIndex": a, "endIndex": z},
                 "textStyle": {"bold": True}, "fields": "bold"}}]
    if kind == "code":
        return [{"updateTextStyle": {"range": {"startIndex": a, "endIndex": z},
                 "textStyle": {"weightedFontFamily": {"fontFamily": MONO_FONT, "weight": 400},
                               "backgroundColor": rgb(CODE_BG), "fontSize": {"magnitude": 9, "unit": "PT"}},
                 "fields": "weightedFontFamily,backgroundColor,fontSize"}}]
    if kind == "link":
        return [{"updateTextStyle": {"range": {"startIndex": a, "endIndex": z},
                 "textStyle": {"link": {"url": extra}}, "fields": "link"}}]
    return []

# ---------- helpers for phases 2-3 ----------
def body(doc):
    d = doc.get("content", doc)
    t = d["tabs"][0]["documentTab"] if "tabs" in d else d
    return d.get("revisionId"), t["body"]["content"]

def para_text(p):
    return "".join(e.get("textRun", {}).get("content", "") for e in p["paragraph"]["elements"])

def tables_in(md):
    return [v for k, v in parse(md) if k == "table"]

# ---------- phase 2: insert tables bottom-up ----------
def phase2(md, doc):
    rev, content = body(doc)
    tables = tables_in(md)
    found = []
    for i, el in enumerate(content):
        if "paragraph" in el:
            m = re.fullmatch(r"⟦T(\d+)⟧\n", para_text(el))
            if m:
                found.append((int(m.group(1)), el["startIndex"], el["endIndex"], content[i - 1]["endIndex"]))
    req = []
    for n, s, e, prev_end in sorted(found, key=lambda x: -x[1]):
        rows = tables[n]; R, C = len(rows), len(rows[0])
        req.append({"deleteContentRange": {"range": {"startIndex": s, "endIndex": e}}})  # drop placeholder paragraph
        at = s - 1  # end of previous paragraph (before its newline)
        prev = next(x for x in content if x.get("endIndex") == s)
        if prev.get("paragraph", {}).get("paragraphStyle", {}).get("namedStyleType", "").startswith("NORMAL"):
            req.append({"updateParagraphStyle": {"range": {"startIndex": prev["startIndex"], "endIndex": prev["endIndex"]},
                "paragraphStyle": {"spaceBelow": {"magnitude": 8, "unit": "PT"}}, "fields": "spaceBelow"}})
        req.append({"insertTable": {"rows": R, "columns": C, "location": {"index": at}}})
        after = at + 3 + R * (2 * C + 1)  # empty paragraph Google adds after the table
        req.append({"updateParagraphStyle": {"range": {"startIndex": after, "endIndex": after + 1},
            "paragraphStyle": {"namedStyleType": "NORMAL_TEXT", "spaceAbove": {"magnitude": 0, "unit": "PT"},
                               "spaceBelow": {"magnitude": 4, "unit": "PT"}, "lineSpacing": 100},
            "fields": "namedStyleType,spaceAbove,spaceBelow,lineSpacing"}})
        req.append({"deleteParagraphBullets": {"range": {"startIndex": after, "endIndex": after + 1}}})
        cells = []
        for r in range(R):
            for c in range(C):
                cells.append((at + 4 + r * (2 * C + 1) + 2 * c, inline(rows[r][c])[0]))
        for idx, t in sorted(cells, key=lambda x: -x[0]):
            if t:
                req.append({"insertText": {"location": {"index": idx}, "text": t}})
    return {"requests": req, "writeControl": {"requiredRevisionId": rev}}

# ---------- phase 3: style tables ----------
def col_widths(start, rows, fixed=None):
    """Each column gets at least room for its longest word; the rest goes to columns with longer text."""
    C = len(rows[0])
    if fixed and len(fixed) == C:
        k = CONTENT_W / sum(fixed); pts = [round(x * k) for x in fixed]; pts[-1] += CONTENT_W - sum(pts)
        return [{"updateTableColumnProperties": {"tableStartLocation": {"index": start}, "columnIndices": [c],
                 "tableColumnProperties": {"widthType": "FIXED_WIDTH", "width": {"magnitude": pts[c], "unit": "PT"}},
                 "fields": "widthType,width"}} for c in range(C)]
    def longest_word(c):  # no word should break mid-word (paths, IDs, headers)
        return max(len(w) for r in rows for w in (inline(r[c])[0].split() or [""]))
    mins = [min(max(26, longest_word(c) * 5.6 + 12), 110) for c in range(C)]  # ~5.6 pt per char at 9.5 pt
    need = [min(max(len(inline(r[c])[0]) for r in rows), 60) ** 0.5 for c in range(C)]  # sqrt: long columns don't hog
    if sum(mins) > CONTENT_W:
        mins = [m * CONTENT_W / sum(mins) for m in mins]
    extra = max(CONTENT_W - sum(mins), 0)
    wsum = sum(need) or 1
    pts = [round(mins[c] + extra * need[c] / wsum) for c in range(C)]
    pts[-1] += CONTENT_W - sum(pts)
    return [{"updateTableColumnProperties": {"tableStartLocation": {"index": start}, "columnIndices": [c],
             "tableColumnProperties": {"widthType": "FIXED_WIDTH", "width": {"magnitude": pts[c], "unit": "PT"}},
             "fields": "widthType,width"}} for c in range(C)]

def restyle_headings(doc):
    """Re-apply heading sizes and weights by named style."""
    _, content = body(doc); req = []
    for el in content:
        p = el.get("paragraph")
        if not p: continue
        k = p["paragraphStyle"].get("namedStyleType")
        if k in WEIGHT and el["endIndex"] - 1 > el["startIndex"]:
            req.append({"updateTextStyle": {"range": {"startIndex": el["startIndex"], "endIndex": el["endIndex"] - 1},
                "textStyle": {"fontSize": {"magnitude": SIZES[k], "unit": "PT"}, "bold": True,
                              "weightedFontFamily": {"fontFamily": BODY_FONT, "weight": WEIGHT[k]}},
                "fields": "fontSize,bold,weightedFontFamily"}})
    return req

def phase3(md, doc):
    rev, content = body(doc)
    tables = tables_in(md)
    req, n = [], 0
    for el in content:
        if "table" not in el: continue
        rows = tables[n]; n += 1
        t = el["table"]; R, C = t["rows"], t["columns"]
        border = {"color": rgb(RULE), "width": {"magnitude": RULE_W, "unit": "PT"}, "dashStyle": "SOLID"}
        cs = {"borderTop": border, "borderBottom": border, "borderLeft": border, "borderRight": border,
              "paddingTop": {"magnitude": PAD, "unit": "PT"}, "paddingBottom": {"magnitude": PAD, "unit": "PT"},
              "paddingLeft": {"magnitude": PAD + 1.44, "unit": "PT"}, "paddingRight": {"magnitude": PAD + 1.44, "unit": "PT"},
              "contentAlignment": "TOP"}
        req.append({"updateTableCellStyle": {"tableRange": {"tableCellLocation": {"tableStartLocation": {"index": el["startIndex"]},
            "rowIndex": 0, "columnIndex": 0}, "rowSpan": R, "columnSpan": C}, "tableCellStyle": cs, "fields": ",".join(cs.keys())}})
        req.extend(col_widths(el["startIndex"], rows, WIDTHS[n - 1]))
        req.append({"updateTableRowStyle": {"tableStartLocation": {"index": el["startIndex"]},
            "tableRowStyle": {"preventOverflow": True}, "fields": "preventOverflow"}})  # rows never split across pages
        ts, te = el["startIndex"] + 1, el["endIndex"] - 1
        req.append({"updateParagraphStyle": {"range": {"startIndex": ts, "endIndex": te},
            "paragraphStyle": {"namedStyleType": "NORMAL_TEXT", "lineSpacing": LINE["TABLE"],
                "spaceAbove": {"magnitude": 0, "unit": "PT"}, "spaceBelow": {"magnitude": 0, "unit": "PT"}},
            "fields": "namedStyleType,lineSpacing,spaceAbove,spaceBelow"}})
        req.append({"updateTextStyle": {"range": {"startIndex": ts, "endIndex": te},
            "textStyle": {"weightedFontFamily": {"fontFamily": BODY_FONT, "weight": 400},
                          "fontSize": {"magnitude": TABLE_SIZE, "unit": "PT"}, "bold": False, "foregroundColor": rgb(INK)},
            "fields": "weightedFontFamily,fontSize,bold,foregroundColor"}})
        hdr = t["tableRows"][0]["tableCells"]
        req.append({"updateTextStyle": {"range": {"startIndex": hdr[0]["content"][0]["startIndex"],
            "endIndex": hdr[-1]["content"][-1]["endIndex"] - 1}, "textStyle": {"bold": True}, "fields": "bold"}})
        for r, row in enumerate(t["tableRows"]):
            for c, cell in enumerate(row["tableCells"]):
                cs0 = cell["content"][0]["startIndex"]
                _, marks = inline(rows[r][c])
                for a, z, mk, x in marks:
                    req.extend(mark_req(cs0 + a, cs0 + z, mk, x))
        # tidy paragraph after table
    return {"requests": req, "writeControl": {"requiredRevisionId": rev}}

if __name__ == "__main__":
    if os.environ.get("DOC_DESIGN_THEME"):
        load_theme(os.environ["DOC_DESIGN_THEME"])
    cmd, spec = sys.argv[1], open(sys.argv[2], encoding="utf-8").read()
    if cmd == "phase1":
        a = sys.argv[3:]
        ce = int(a[a.index("--clear-end") + 1]) if "--clear-end" in a else None
        rv = a[a.index("--rev") + 1] if "--rev" in a else None
        print(json.dumps(phase1(spec, ce, rv), ensure_ascii=False))
    else:
        doc = json.load(open(sys.argv[3], encoding="utf-8"))
        if cmd == "fix":
            rev, content = body(doc); req = restyle_headings(doc); n = 0
            tabs = tables_in(spec)
            for el in content:
                if "table" in el:
                    req.extend(col_widths(el["startIndex"], tabs[n], WIDTHS[n])); n += 1
            print(json.dumps({"requests": req, "writeControl": {"requiredRevisionId": rev}}, ensure_ascii=False))
        else:
            print(json.dumps((phase2 if cmd == "phase2" else phase3)(spec, doc), ensure_ascii=False))
