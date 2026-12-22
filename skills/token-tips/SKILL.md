---
name: token-tips
description: >-
  Guidance for people using Claude on claude.ai or Cowork who hit the usage limit too often or
  want Claude to use fewer tokens. Asks what the person does most, then gives 3 to 6 practical
  tips with the trade-off of each and where to click. Advice only: it changes no setting and
  edits no file. Use when someone says "hitting usage limit", "I reached my limit", "use fewer
  tokens", "Claude says I'm out of messages", "make Claude cheaper", or "why does Claude run
  out so fast".
---

# token-tips

Advice only. This skill cannot change a setting. It explains what to do and the person does it.
Say each step in the Claude app. Menu names can differ by plan and app version: if a menu item
is not there, say so and offer the plain-words fallback (ask Claude in the message).

## Steps

1. **Ask what they do most.** Use a choice question if the app offers one. Otherwise ask in
   one short numbered list and let them reply with a number (more than one is fine):
   1. Long chats about one big task (writing, analysis)
   2. Many files or documents, or the same documents again and again
   3. Research, web search or connected apps (chat, tracker, drive)
   4. Quick questions and small edits
   5. Long multi-step tasks in Cowork
   6. Not sure. Just show me the top tips.
2. **Give 3 to 6 tips** that fit the answer, from the list below. For each tip: what to do, how
   to do it, and one line "Drawback". Keep each tip under 4 lines. Use plain words.
3. **Offer more.** Ask if they want the other topics. Offer to check Settings, Usage together
   (they read the numbers to you).

## Tips

Facts and sources: `references/sources.md`. Say only what is on this list.

- **Start a new chat for a new topic.** Long chats use more of your limit. Do it: open a new
  chat or Cowork task. Tip: ask Claude for a short summary first and paste it into the new
  chat. Drawback: Claude does not carry the old chat over unless you paste the summary (paid
  plans can also ask Claude to search past chats).
- **Group related questions in one message.** Fewer messages, fewer follow-ups. Do it: write
  the full request once, with background, audience and what a good answer looks like. Read
  it once before you send. Drawback: takes a minute more to write.
- **Turn off what you do not need.** Connected apps and web search use many tokens. Do it:
  click "+" in the chat box, point at Connectors, switch off apps you do not need in this
  chat. For web search, click "+" and untick "Web search"; if there is no toggle, write "do
  not search the web". Turn Research off the same way. Drawback: Claude cannot see live data
  or your apps until you turn them back on.
- **Lower the effort or turn off thinking.** Higher effort uses more tokens. Do it: in the
  model menu pick a lower effort level, or turn off the thinking toggle if your model has one.
  Drawback: answers can be less deep. Keep it high for hard problems.
- **Use a lighter model for simple jobs.** The model you pick changes how fast you use your
  limit. Do it: choose a lighter model where you pick the model. Drawback: hard tasks may come
  out weaker.
- **Put repeated documents in a Project.** Project content is cached, so using it again counts
  less against your limit. Do it: create a project and add the files to project knowledge.
  Keep project instructions short and remove files you no longer use. Large projects on paid
  plans switch to a search mode on their own. Drawback: the saving ends after a long break
  (the cache expires).
- **Keep attachments small.** Big files count more. Do it: attach only the pages or sheet you
  need, or paste the key part as text. Drawback: Claude cannot see what you left out.
- **In Cowork, bundle work.** Each step Claude takes uses tokens. Do it: put related work in
  one task, start a new task for unrelated work, and say when you only need a quick answer,
  not a file. Drawback: a big task is harder to steer once it runs.
- **Ask for a compact answer.** Long answers and long pasted data stay in the chat and count
  again later. Do it: write "short answer, bullet points only" or "only the fields I named".
  Ask Claude to pull just the part you need from a doc or app. Drawback: you may need one more
  message for detail.
- **Check your usage.** Open Settings, then Usage. It shows the current session (resets every
  five hours) and weekly limits on paid plans. If the chat is very long, start a new one.
  Drawback: the numbers show only what you have already used.

## Match tips to the answer

| Answer | Lead with |
|---|---|
| 1 | new chat for new topic, compact answers, group questions, effort and thinking, check usage |
| 2 | Projects, small attachments, new chat, group questions |
| 3 | switch off connectors, web search and Research, compact answers, new chat |
| 4 | lighter model, lower effort, compact answers, group questions |
| 5 | Cowork bundling, connectors off, lower effort, new task |
| 6 | new chat, group questions, switch off what you do not need, lighter model, check usage |

## Rules

- Do not promise exact savings or exact limits. Say limits depend on message length, files,
  chat length, tools, model and effort.
- Do not name a setting that is not in this skill. If unsure where a menu is, say so.
- Do not ask for or accept account details, tokens or passwords.
- If the person is blocked now, say a limit resets on its own schedule (see Settings, Usage)
  and offer the tips above for the next time.
