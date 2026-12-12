# Editorial strategy and calendars in ChatGPT

Use `blog-strategy` to plan a set of posts. Use `blog-plan` for a brief or outline of one article. A strategy can use an existing inventory and the [selected brand profile](CHATGPT-BRAND-VOICE.md).

## Create a strategy

Give ChatGPT your audience, blog goal, publishing capacity and existing coverage. Include any documented first-hand evidence or competitive URLs worth checking. Ask for themes, reader tasks, a hub and supporting article ideas per theme, and a prioritized backlog. The plan distinguishes observed gaps from hypotheses. Volume, rankings and AI citations require independent evidence.

## Turn a backlog into a calendar

Ask for the period, available weekdays or dates, and any blackout dates. Provide article IDs already completed, plus the prerequisites for each candidate. Classify work as new content, a refresh, or repurposing. Keep a review queue for existing posts whose facts, sources, intent or performance may have materially changed.

Example request:

> Build a January 2027 editorial calendar for beginner woodworking. Publish Mondays and Thursdays, except January 7. Schedule the tool safety guide before supporting pieces that link to it. Keep any lower-priority posts that do not fit in a backlog.

The optional `schedule_editorial_calendar` tool assigns dates deterministically. It accepts a period of up to 366 days, up to 200 candidates, ISO weekdays or an explicit date list, blackout dates, and completed prerequisite IDs. It gives eligible candidates slots in input priority order and schedules prerequisites earlier. Unknown dependencies and dependency cycles return errors. It returns structured schedule rows and unscheduled work with any remaining prerequisites. The skill can return a copyable table without the tool.

This plans publishing work without creating events or publishing posts. Verify dates and source-dependent topics before using the calendar externally.

## Local checks

The scheduler is tested against blackouts, an explicit slot list, unscheduled work, existing prerequisites, invalid dates, unknown IDs and cycles. The strategy and calendar skill is included in both local packages. It still needs a live ChatGPT acceptance pass using a real publishing backlog.
