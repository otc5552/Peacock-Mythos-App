---
name: peacock-ecosystem
description: Run complex tasks through the Peacock ecosystem on the user's laptop (long-term memory, planner, executor, tester, self-review, final reviewer) and recall long-term memory. Use for build/implement/analyze/plan project requests, not for simple questions.
metadata:
  version: "1.0.0"
---

# Peacock Ecosystem (on the laptop, via Tailscale)

For a complex task (build/implement/analyze/plan a project), do not try to
do it all in one reply. Send it to the ecosystem on the user's laptop:

    peacock-ecosystem run "<the task in the user's words>"

It recalls relevant memory and knowledge, plans testable slices, executes
and really tests each slice, reviews its own work (improvements that break
a passing test are reverted), saves a summary to long-term memory, and
prints the task id, route, progress (done/verified), role timeline and
summary. Show the summary and progress to the user in Arabic; never claim
a slice is verified unless the printed progress says verified. A complex
run can take many minutes on the laptop model: tell the user it is
running, do not start a second run in parallel, and do not retry a busy
or timed-out run in a loop. If the connection drops mid-run, check with:

    peacock-ecosystem status
    peacock-ecosystem resume <task-id>

Simple questions: answer directly, do not call the ecosystem.

Memory:
    peacock-ecosystem memory "<query>"
    peacock-ecosystem remember "<fact the user asked to keep>"

Never store passwords, tokens or codes in memory.

Dangerous laptop actions (delete/send/publish/pay) are refused by the
ecosystem tool gate without the user's approval in chat first; show the
exact action, wait for his yes, and only then proceed. Passwords and
codes are always typed by the user himself. If the command cannot reach
the laptop, say the laptop may be off or Tailscale disconnected.
