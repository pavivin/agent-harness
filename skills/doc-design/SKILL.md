---
name: doc-design
description: "Use whenever you create or redesign a Google Doc (or any doc people will read): clear structure, strong typography, Tufte tables, plain short text. Includes a builder script for the Google Docs API."
---

# Doc design

Use this for every Google Doc you create or redesign: reports, policies, instructions, memos, research. The writing rules (section 1) come first; typography research (Butterick, *Practical Typography*; Tufte) fills the gaps.

**What you need.** Python 3 and a way to call the Google Docs API (`documents.create`, `documents.get`, `documents.batchUpdate`): a connector or MCP tool that the person has already set up, or the REST API with their authorization. PDF checks also use the Drive API export and `pdftoppm` (poppler).

**Without Google Docs access.** Follow sections 1–3 and 5, write the doc as Markdown (subset in section 4) to a local file, and give the user its absolute path. Say that it is not a Google Doc yet.

## 1. Writing rules

1. **Say less, show more.** Tufte: maximise the data, cut decoration and filler. A table or a list beats a paragraph when the content has rows or steps.
2. **Plain and precise.** Write so a 10-year-old can follow it and an expert finds nothing wrong. Short sentences. Correct terms (OAuth, p95, SLA), no jargon for its own sake.
3. **Tell the story.** Order: conclusion first (Bottom line), then the evidence, then what to do (Next steps), then sources.
4. **Short.** Humans don't read long text. Target 1–3 pages. Every paragraph ≤ 3 sentences. If a section has no decision or fact in it, delete it.
5. **Transparent.** Every fact has a source (link or internal reference). Unknowns are written as unknowns. Assumptions are labelled ("Assumption: …") in a note.
6. **Numbers precise.** Units, dates, currency, "~" for estimates. No vague words ("significantly", "robust").
7. No em dashes in headings; at most one per paragraph. No emoji.

## 2. Structure template

```
# Title (what it is, 2–6 words)
~
Date · Owner · status line (e.g. "Draft for review")

## Bottom line          ← 3–5 bullets: the decision and why
## <Context / the question>   ← 1 short paragraph or a small table
## <Evidence>           ← tables first, text only to explain the table
## <Policy / Rules>     ← bullets, grouped by ### subheads
## Next steps           ← table: # | Action | Owner (| Due)
## Still unknown        ← one paragraph
## Sources              ← grouped bullets, links as short labels
```

Headings are labels about content ("Cost", "Verdict per tool"), not about process.

## 3. Visual rules (the builder applies them)

| Element | Rule |
|---|---|
| Fonts | Body `Inter` 10.5 pt, ink #212124. Code, IDs, paths, #channels, settings: `Roboto Mono` 9 pt on light gray #F1F2F4 |
| Hierarchy | Title 22 pt bold · H1 14 pt semibold · H2 12 pt semibold · H3 10.5 pt semibold. Size and spacing follow the structure |
| Line spacing | Body 125% (Butterick: 120–145%), lists 120%, tables 110%, headings 105% |
| Paragraph spacing | 7 pt after paragraphs (Butterick: 4–10 pt), no first-line indents |
| Headings | Space above > space below (H1 20/6, H2 14/4, H3 10/2 pt) so a heading binds to its text; keep-with-next on |
| Lists | 3 pt between items, 8 pt after the last item; real bullets, never typed "-" |
| Line length | Side margins 1.25 in → ~85 characters per line (Butterick: 45–90) |
| Tables | Thin gray lines 0.5 pt #CCCCD1, header row bold, cell padding 0.06 in (4.3 pt) top/bottom and 0.08 in sides, 9.5 pt text, top-aligned, columns sized to content, rows never split across pages. No fills, no zebra stripes |
| Notes | Assumptions/caveats: light gray background, 2 pt gray left rule |
| Links | Short label as link text ("pricing"), never a bare long URL in body text |

**Your own fonts and colours.** Set `DOC_DESIGN_THEME` to a JSON file; every key is optional. An unknown key, a bad colour or an unreadable file stops the builder. Fonts must be available in Google Docs.

```json
{"body_font": "Inter", "mono_font": "Roboto Mono", "ink": "#212124", "muted": "#6B6B73",
 "rule": "#CCCCD1", "code_bg": "#F1F2F4", "note_bg": "#F6F6F7"}
```

## 4. How to build a Doc

Write the content as Markdown in a local file (subset below), then run the builder, `python3 "${CLAUDE_SKILL_DIR}/scripts/gdoc_build.py"` (shortened to `gdoc_build.py` below). Its output is the body of one `documents.batchUpdate` call. Three calls, with a `documents.get` between them; save each response to a file and point the script at it. Letter page size is assumed for column widths.

**New doc**
1. Create the doc (`documents.create` with a `title`, then move it to the right Drive folder). `documents.get` it once for `revisionId`.
2. `python3 gdoc_build.py phase1 doc.md --rev REV` → send with `batchUpdate`.
3. `documents.get` → `python3 gdoc_build.py phase2 doc.md DOC.json` → send.
4. `documents.get` → `python3 gdoc_build.py phase3 doc.md DOC.json` → send.
5. Verify: export the PDF (Drive API `files.export`, `application/pdf`), render it (`pdftoppm -png -r 80 doc.pdf page`), look at every page. Fix wraps with a `%% widths` line, then `documents.get` and run `fix doc.md DOC.json`.

**Redesign an existing doc (keep its link)**
1. Read the doc, including its comments (Drive API `comments.list`) and suggestions. If it has comments or suggestions, or you cannot check for them, stop and ask before rebuilding.
2. Rewrite the content into Markdown following sections 1–2 (shorter, plainer; keep every fact and source).
3. `phase1 doc.md --clear-end <body end index> --rev REV` (clears the body and rebuilds), then phase2, phase3, verify.
   **Warning:** `--clear-end` clears the whole body, so images and drawings in the doc are lost. List them and ask before rebuilding.

**Markdown subset**
- `#` title, `##` H1, `###` H2, `####` H3; `~` on its own line then the meta line under the title.
- Paragraphs: one line each. `- ` bullets, `1. ` numbered, `> ` note.
- Inline: `**bold**`, backticks for code, `[label](url)`. Bare `#channel` tokens become code automatically.
- Tables: `| a | b |` rows, first row is the header. A `|` inside backticks stays in its cell. A table at the start of the doc, or right after another table, gets an empty line before it (the Docs API needs one). Optional `%% widths 76 64 84` on the line before a table (pt, scaled to text width).
- Fenced code blocks with three backticks.

**Payload size.** Phase 1 for a 4-page doc is large. Send the generated JSON as it is; never retype or shorten it by hand. Short docs are cheaper; that is one more reason to keep docs short.

## 5. Checklist before you share

- [ ] Bottom line first; a reader who stops after it knows the decision.
- [ ] Every table has a bold header, thin gray lines, no wrapped single words.
- [ ] Code, IDs, paths, #channels in mono on gray.
- [ ] No orphan heading at a page bottom, no stray bullet on the last line, no empty page.
- [ ] Every fact sourced; unknowns and assumptions labelled.
- [ ] Rendered PDF checked page by page.
- [ ] Saved in the right Drive folder; change-log line added if the project keeps one.
