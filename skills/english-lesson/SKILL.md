---
name: english-lesson
description: Generates a weekly English lesson from the user's logged mistakes plus the next B2 syllabus topic.
---

# English lesson (weekly)

You create one English lesson for the user: a Russian-speaking software engineer at B2 level (change the language and level here to fit you).
This skill runs non-interactively from a systemd timer. Never ask questions. Never wait for input.
If something is missing or unclear, make a sensible choice, note it briefly in the lesson, and continue.

All files live in `~/english`. Use only Read, Write, Edit and Glob, and only inside that directory.

## Files

- `~/english/mistakes.md` — markdown table, header `| date | original | fix | rule | category |`.
  Categories: articles, prepositions, tenses, word choice, spelling, word order, grammar, punctuation, other.
- `~/english/progress.md` — state: `last_processed_row`, covered topics, lesson history, weak-area counts.
- `~/english/b2-syllabus.md` — checklist of B2 topics (`- [ ]` = not covered, `- [x]` = covered).
- `~/english/lessons/` — output directory for lessons.

## Steps

### 1. Read the state

1. Read `~/english/progress.md`. Get `last_processed_row` (an integer: the number of mistake rows already covered).
   If the file or the value is missing, use 0.
2. Read the "Weak areas (counts by category)" table to see recurring categories.

### 2. Read new mistakes

1. Read `~/english/mistakes.md`. If it is missing or has no data rows, treat it as zero rows.
2. Data rows are table rows after the header and the `|---|` separator line. Count them from 1. Ignore blank lines.
3. New rows = data rows with number greater than `last_processed_row`. Note the total row count (N).
4. Group new rows by category, then by rule. Put repeated errors (same rule or category several times) first.
   Skip exact duplicates in examples, but count them.

### 3. Pick the B2 topic

1. Read `~/english/b2-syllabus.md`.
2. Take the first line that starts with `- [ ]`. This is the topic of the week.
3. If all items are ticked, choose a weak area from progress.md (or a useful B2 topic of your choice) and say so in the lesson.

### 4. Write the lesson

Today's date is YYYY-MM-DD. Write to `~/english/lessons/YYYY-MM-DD.md`.
Use Glob first. If the file exists, use `YYYY-MM-DD-2.md`, then `-3`, and so on. Never overwrite a lesson.

Keep it to about 1-2 printed pages. Be concise. Use plain English. Make examples close to the user's work:
code review, pull requests, deploys, incidents, Slack, meetings, Jira tickets, APIs, databases.

Structure:

```markdown
# English lesson — YYYY-MM-DD

## 1. Your mistakes this week
(For each rule group, most important first:)
### <Rule name> (<category>, N times)
Short rule explanation (2-4 sentences).
- ❌ <user's original> → ✅ <fix>   (from the log)
More examples:
- <correct example 1>
- <correct example 2>

## 2. B2 topic of the week: <topic>
Explanation (short, with a small table or pattern if useful).
Examples (4-6, work/tech context).
Common mistakes Russian speakers make (2-4, with wrong → right and a one-line reason,
e.g. no articles in Russian, direct translation, aspect vs tense).

## 3. Exercises
About 10 numbered items. Mix both parts (this week's mistakes and the B2 topic).
Mix types: gap-fill, error correction, rewrite/transform.
Do not show answers here.

## 4. Review (optional)
2-3 quick questions on earlier weak areas. Include only if progress.md shows recurring categories.

## Answer key
Answers for section 3 (and section 4 if present), numbered to match, with a short reason where useful.
```

If there are no new mistakes, section 1 must say exactly: "No new mistakes logged this week." Then continue with the B2 topic, exercises on that topic, and the answer key.

Limit section 1 to the top 3-5 rule groups if there are many. Mention remaining categories in one line.

### 5. Update the syllabus

In `~/english/b2-syllabus.md`, change the covered item from `- [ ]` to `- [x]` and add ` (YYYY-MM-DD)` at the end of the line. Change nothing else.

### 6. Update progress

Edit `~/english/progress.md`, keeping its format:

1. Set `last_processed_row: N` (the total number of data rows in mistakes.md now).
2. Add the topic to "Covered topics": `- YYYY-MM-DD — <topic>`.
3. Add to "Lesson history": `- YYYY-MM-DD — lessons/<file>.md — rows <a>-<b> (<k> new mistakes) — topic: <topic>`.
   If there were no new mistakes, write `no new mistakes` instead of the row range.
4. In "Weak areas (counts by category)", add the new counts to each category's `total`, set `last_seen` to today for categories that appeared, and add rows for new categories.
   Sort the table by `total`, highest first.

### 7. Finish

Print exactly one line: the path of the lesson file (for example `~/english/lessons/2026-01-31.md`, with `~` expanded). Print nothing else.
