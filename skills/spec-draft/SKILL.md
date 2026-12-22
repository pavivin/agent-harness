---
name: spec-draft
description: >-
  Draft a short feature spec (problem, goal, non-goals, proposal, optional Mermaid diagram,
  acceptance criteria, open questions, rollout and risks) in plain English, and say where it
  should live: a docs/specs file in the repo for engineers, or a Jira epic or Confluence page for
  cross-team readers. Creates nothing until the person confirms the draft in chat. Use when
  someone says "write a spec", "draft a design for", "spec out this feature", "write up the
  proposal", or "describe this feature for the team". For a single ticket, use jira-ticket-draft.
---

# spec-draft

Draft first, create later. Never create or post a Jira issue, a Confluence page, a repo file
or an MR until the person has seen the final draft and said yes in this chat. Confirm each
target separately.

## Tools

- **Atlassian** (connector or MCP): Jira epics and Confluence pages. If it is missing, give the
  draft as text.
- **Git repo**: in Claude Code, open the MR only after a yes. Where you cannot run git, give the
  file content, path and MR title as text for an engineer.

## Steps

1. **Collect the source.** Read the thread, notes or doc the person names. Ask for the problem
   and the readers if neither is clear.
2. **Find the owner.** Find which service, repo and team own the area, from the repo, its docs or
   the person.
3. **Pick the home by audience.**
   - Engineers of one repo or service: `docs/specs/<slug>.md` in that repo, added by MR (or the
     repo's existing place for specs).
   - Cross-team readers, high-level plans or non-developers: the Jira epic description or a
     Confluence page. For a diagram on a Confluence page, check whether the space has a
     Mermaid macro. If not, commit the `.mmd` file to the repo and link it. In a Jira
     epic, put the diagram in a code block labelled `mermaid`, because Jira may not render it.
     Or commit the `.mmd` file and link it.
   - Never link to claude.ai artifacts or other Claude-hosted URLs. They are not permanent and
     tie the spec to one vendor.
   - UI changes: attach screenshots or mockups to the spec or epic.
4. **Write the draft** in this shape. Keep the body at 400 words or fewer, without the diagram.

   ```
   # <Title>
   ## Problem      why this matters, who is affected
   ## Goal         the outcome in one or two sentences
   ## Non-goals    what this spec does not cover
   ## Proposal     what changes, in steps or short paragraphs
   ## Diagram      optional, Mermaid, 15 nodes or fewer
   ## Acceptance criteria
   - <testable outcome>
   ## Open questions
   ## Rollout and risks   environments, flags, rollback
   ```

   Add a diagram only when a flow, sequence or state is not obvious from the text. Keep only
   facts from the source. Mark anything unclear as an open question.
5. **Ask for confirmation.** Show the draft and the proposed home. Ask: create it as is, change
   something, or stop. Apply edits and show the draft again.
6. **Create on yes.** Create exactly the confirmed text in the confirmed place. Reply with the
   link.

## Writing style

- Instructions: 20 words or fewer per sentence. Descriptions: 25 words or fewer.
- Use the active voice. Use the imperative for steps.
- Write one instruction per sentence. Put steps in a numbered list.
- Use one term for one concept.
- Do not stack nouns or -ing words ("prompt caching layer configuration update").
- Write 6 sentences or fewer per paragraph.
- Define each acronym at its first use.

## Never put in a spec

- Personal data about end users. Describe the case instead. Do not open logs, error events, user
  databases or per-user analytics to write a spec. Aggregates are fine.
- Credentials, tokens, passwords, private keys, webhook URLs, payment or card details.
- HR, salary, health or performance topics about named people.
