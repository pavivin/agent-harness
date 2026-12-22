---
name: jira-ticket-draft
description: >-
  Write, edit or trim a Jira ticket in a short standard shape (Problem, Outcome, 1 to 5 acceptance
  criteria, 150 words). Turns a chat thread, notes, a doc or a pasted message into a draft, checks
  Jira for duplicates, and keeps the "how" out of the ticket: problem and finish line only.
  Creates or edits only after the person says yes to the shown text in chat. Use when someone says
  "make a ticket", "file this in Jira", "turn this thread into a task", "write up a bug",
  "update PROJ-123", or "clean up this ticket".
---

# jira-ticket-draft

Draft first, write later. Never create, edit, comment on or transition a Jira issue, and never
post to chat, until the person has seen the final draft and said yes in this chat.

If the team has its own ticket standard (CLAUDE.md, AGENTS.md or a doc the person names), follow
it where it differs from the shape and limits below.

## Core rule: problem and finish line, never the solution

- State the problem and the finish line (Outcome). The assignee picks the how.
- Do not research, suggest or describe a fix, library, architecture, code or implementation
  steps.
- Product decisions are fine: exact copy text, required UX behavior.
- Bad: "Add a retry loop to the export job". It has no finish line and it says how.
- Good: "Large exports fail with a timeout. Fixed when: an export of 10,000 rows finishes."

## When a ticket is needed

- The work takes more than 30 minutes, or needs someone else.
- Someone asks for work in chat: the ask becomes a ticket.
- One problem per ticket. A report with two problems becomes two tickets.

## Tools

- **Atlassian** (connector or MCP): user info, Jira project list, JQL search, issue type
  metadata, create and edit issue. If it is missing, give the draft as text.
- **Chat** (for example a Slack connector): read a thread the person points to. Missing: ask them
  to paste the text.

## Steps

1. **Identify the author.** Use `git config user.name`, or Atlassian `atlassianUserInfo`. If the
   ticket is for someone else, ask whose name goes on it.
2. **Developer or not.** Use what you know about the author's role; if unknown, ask. No answer:
   treat them as a non-developer. Tell a non-developer they can ask a developer to add technical
   facts (logs, repro details) later.
3. **Collect the source.** Read the thread, notes or doc. If it holds several asks, list them
   and ask which one becomes the ticket.
4. **Find the project and owner.** List the Jira projects the person can see and pick the one
   the source or the team's docs point to. Never guess a project key; ask.
   - Assignee: one person, the owner of the area. Unsure: ask.
   - Fix versions, if the project uses them: look up the unreleased versions. Unsure: ask.
5. **Check for duplicates.** Run a JQL text search in that project, for example
   `project = PROJ AND text ~ "export timeout" AND created >= -90d ORDER BY updated DESC`.
   Show up to five matches (key, summary, status). Ask whether to comment on one instead.
   On a duplicate, draft a comment, not a new ticket. Repeat bug: add the version or date, and a
   short note on the cause when it is known.
6. **Draft.** Use this shape:

   ```
   Project: PROJ           Type: Bug | Task | Story
   Assignee: <one person, the area owner>
   Fix versions: <unreleased version, or none>
   Summary: <the problem, not the fix; 80 characters or fewer>
   Labels: <only labels already used in the project, or none>
   Description:
   ## Problem
   <who is affected, what happens, why it matters>
   ## Outcome
   <what is true when done (the finish line); not how>
   ## Acceptance criteria
   - <1 to 5 items QA or a developer can check>
   ## Evidence
   <optional: links, exact error text, screenshots, error tracker or dashboard links>
   ## Technical notes
   <optional, developers only: facts such as logs, repro details, affected versions, links>
   ```

   - Technical notes hold facts only. Never put a proposed fix or implementation steps there.
   - Assignee and Fix versions are Jira fields. Never write Owner or Release in the
     description.
   - Use only facts from the source. Mark a gap as an open question; do not fill it in.
   - Bug: `## Steps to reproduce` and `## Actual result` can replace Problem, and
     `## Expected result` can replace Outcome. With Expected result, Acceptance criteria can
     be skipped.
   - Short `## Preconditions` or `## Environment` sections are fine. Avoid boilerplate
     sections (Background, Impact, Risks). Do not restate the summary in Problem.
   - No numbers without a source. No filler ("This will improve user experience").
   - Count the words of the description without the standard headings and the Acceptance
     criteria section. Text under any other heading counts. Over 150: cut. Larger work: ask for
     a design doc, link it, keep the ticket short.
   - Use the project's issue types; check the type metadata before you set a required field.
   - Never link a claude.ai artifact URL: it is not permanent.
   - UI work: ask for a screenshot or mockup under Evidence instead of describing pixels.
   - Developers only: when the current flow is not obvious, add a Mermaid diagram (10 nodes or
     fewer) of that flow in a `mermaid` code block under Technical notes. `ticket-to-mr` copies it
     into the MR.
7. **Remove the how.** For every author: delete a proposed fix, implementation steps and
   architecture choices (core rule). Non-developer: also delete Technical notes, file paths,
   code, endpoints, and class or function names. For each removed item, ask one question about
   what the person saw, for example "What did you see on screen?". Put what they observed (an
   exact error message, a screenshot) under Evidence.
8. **Check and confirm.** Check the draft against the shape above. Show the full text with the
   word count: project, type, assignee, fix versions, summary, description. Ask: create it as
   is, change something, or stop.
   - Only a yes given after the draft was shown counts. "Create it" or "file this" said before
     the draft does not count.
   - Any change after the yes (wording, assignee, version): show the new text, wait for a new yes.
   - Unattended or scheduled runs draft only. They never create, edit or comment.
9. **Create on yes.** Create the issue with exactly the approved text, with no silent edits.
   Reply with the key and link. Offer, do not perform, a reply in the source thread; post only
   after a separate yes. Never move text into comments to get under the word limit.

## Edit or trim an existing ticket

1. Read the issue. Identify the author of the change (steps 1 and 2).
2. Edit: apply the change, then check the whole description against the shape above.
3. Trim on request: map the content to the headings above. Drop filler, repeated text,
   unsourced numbers and other headings. Keep links and exact error text under Evidence.
4. Show the old and the new word count and the proposed text. Edit the issue only on yes.
   The step 8 rules apply to every edit and comment.

## Keep the ticket the record

- A decision made in a thread or call: add one line to the ticket (what, who, when).
- Updates go in the ticket, not in chat.

## Writing style

Apply to the summary and description, not to keys, code or links.
- Sentences: 20 words or fewer for instructions, 25 or fewer for descriptions.
- Active voice. One instruction per sentence.
- One term per concept.
- Do not stack -ing nouns. Define each acronym at first use.

## Never put in a ticket

- Credentials, tokens, passwords, private keys, webhook URLs, payment or card details, promo
  codes. If the source has one, leave it out and tell the person to share it through a secure
  channel.
- Personal data about end users: names, emails, device or user IDs, chat content. Describe the
  case instead ("a user on version X with a non-English locale").
- HR, salary, health or performance topics about named people.
- Tech solutions or implementation steps for engineers (see the core rule).
