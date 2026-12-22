#!/usr/bin/env bash
# Hard block: Claude never sends or schedules Slack DMs. Channels (C..., G...) stay allowed.
ch=$(jq -r '.tool_input.channel_id // ""')
case "$ch" in
  U*|W*|D*)
    jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Slack DMs are blocked by the user. Draft the text in chat for the user to send, or post in a channel the user names."}}'
    ;;
esac
exit 0
