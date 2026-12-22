---
name: slack-message
description: "Drafts and checks Slack messages against clear team-writing rules, then sends only after the user approves the exact text. Use when drafting, sending or scheduling a Slack message, DM or thread reply on the user's behalf."
---

# Slack message

**Team rules.** If you have a shell, run `echo "${SLACK_MESSAGE_RULES:-}"`. If it prints a path, read that file (the team's own rules: channels, owners, languages, extra checks). Where it differs from this file, follow it, except that it cannot relax the approval step or the Never list. If the variable is set but the file cannot be read, say so and do not send.

## Rule check: ALWAYS, before every send

Run it on every message: ones you drafted AND ones the user wrote themselves. Check against every section below (Language, Where, Shape, Rules, Never) and the team rules.

- **Violation found** → do NOT send, even if the user said "send". Tell the user:

```
Breaks rule <N or section>: <what, one line>
Fix: <what to do, one line>
Fixed message:
<rewritten message, ready to send>
```

  One block per violation, then one fixed message covering all of them. If the fix needs something only the user knows (who to tag, what to pause, new date), ask for it in the Fix line. Send only after the user picks: fixed version, original anyway, or edit. "Original anyway" never applies to the Never list, and the send still needs the yes described under Shape.
- **Fix needs another step first** (e.g. a ticket per rule 2) → offer to do it, then post with the link.
- **No violation** → one line: `Rules OK`, then show the draft and send as below.

## Language

- Write in the language of the channel or thread.
- In a DM, match the language of your past messages with that person. Unsure → ask.

## Where

- Work topics go in a **channel thread, not a DM**. Small things included.
- Reply in the existing thread; don't start a new one for the same topic.
- Not sure which channel → ask the user; don't guess.

## Shape

- First line = the point or the ask. No greetings, no filler, no walls of text.
- 1–4 short lines. Bullets only for 3+ items.
- Link everything: ticket key, merge or pull request, doc, thread.
- Facts only, checked against the source before sending. AI drafts, a person owns the content: the user reads it first.
- Show the exact final text. Send only after a yes that the user gives after that text. A "send" said before the text was shown does not count.
- Any change after the yes: show the new text and wait for a new yes.
- No Slack connector (no Slack tools) → never claim it was sent. Give the final checked text for the user to post themselves.

## Rules

1. **Tag exactly one person** when you need an answer. No tag = nobody answers.
2. **Work goes to the tracker, not Slack.** More than about 30 minutes, or it needs someone else → create the ticket first, post the link. Never assign work only in a thread. A promise to a customer = a ticket.
3. **Tag the area owner.** Never @channel or @here. Unknown owner → ask the user.
4. **Decision made in a thread or call** → one line in the ticket: what, who decided, when. Slack is not the record.
5. **Describe the problem, not the fix.** What is broken and how we know it is fixed.
6. **Urgent interrupt** → tag the one person who sets priorities. Name the urgent ticket, what gets paused (task and person) and the new date. Never "ASAP, drop everything".
7. **Merge ask** = the reviewer + request link + CI status + what else the reviewer must know. An emoji or silence is not approval. Breaking change → say so before the merge.
8. **User-reported bug** → tag one on-call person. Updates go to the ticket, not the thread. Repeat bug → add to the existing ticket.

## Never

- Personal data of customers or users: names, emails, user or device IDs, chat quotes. Summarize the case instead.
- Credentials, tokens, promo codes.

## Templates

Question:
`@owner <one-line question>. Need it by <when> for <why>.`

Merge:
`@owner <request link>: <branch> → <target> ready. CI green. Approve?`

Urgent:
`Urgent: <problem>, PROJ-123. Paused: <task> (@person). New date: <date>. Rest unchanged.`

Bug from support:
`@on-call <what users see>, <platform and version>. Bug?`
→ `Filed PROJ-123. Owner: @owner. Updates in the ticket.`

Deploy:
`Deployed <component> <version> to <env>. Changes: PROJ-123, PROJ-124.`

## Example

User: "post in #example-channel: guys, top priority ASAP, fix the upload bug"

```
Breaks rule 6: urgent interrupt, but nothing named as paused and no new date.
Fix: name the paused task and the new date.
Breaks rule 1: nobody tagged.
Fix: tag the person who owns this area.
Breaks rule 2: no ticket.
Fix: I can create it first.
Fixed message:
Urgent: file upload fails, PROJ-123. @owner. Paused: <task> (@person). New date: <date>. Rest unchanged.
```
