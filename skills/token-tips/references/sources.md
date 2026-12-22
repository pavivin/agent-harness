# Sources for token-tips

All checked 2026-12-22 on Anthropic Help Center pages. UI names can change; recheck before big
edits.

- Usage factors (message length, file attachment size, conversation length, tools such as
  Research and web search, model choice, effort level, artifacts, multi-step tasks); project
  content is cached and counts less when reused; cache expires after inactivity; plan ahead,
  batch similar requests, review the prompt before sending; chat search and memory on paid
  plans; Settings > Usage shows "Current session" and "Weekly limits" (session resets every
  five hours):
  https://support.claude.com/en/articles/9797557-usage-limit-best-practices
- Start a new conversation when near the limit in a long chat; keep project instructions
  concise; remove unused project files; turn off the thinking toggle when not needed, or use a
  lower effort level where thinking is always on; turn off connected apps; ask Claude not to
  search the web; tools and connectors are token-intensive:
  https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work
- Project RAG: turns on automatically when project knowledge nears the context limit, paid
  plans. The page does not say how it affects usage limits (not claimed):
  https://support.claude.com/en/articles/11473015-retrieval-augmented-generation-rag-for-projects
- Cowork: each step uses tokens; group related work into one task; new conversation for
  unrelated work; Settings > Usage:
  https://support.claude.com/en/articles/13345190-get-started-with-claude-cowork
- Web search toggle under "+" (the new Claude experience has no toggle):
  https://support.claude.com/en/articles/10684626-enable-and-use-web-search
- Connectors per chat under "+" > Connectors:
  https://support.claude.com/en/articles/14730684-how-claude-suggests-connected-apps
- Research under "+" > Research:
  https://support.claude.com/en/articles/11088861-use-research-on-claude

"Ask for a compact answer" and "a quick answer, not a file" are general advice (less text is
fewer tokens), not quoted from a page.

## Not claimed (no source found)

- Skills as a token saver.
- Editing an earlier prompt instead of adding a follow-up.
- Exact attachment size limits, effort level names, and where the model picker sits.
