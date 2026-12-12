# Blog strategy and editorial calendar

## Strategy handoff

1. **Goal and audience.** State the business goal, audience segments, their decisions or questions and what success could be measured with. Distinguish proposed measurements from results already observed.
2. **Existing coverage.** Use an uploaded inventory, accessible site map or supplied links. Identify gaps, overlap and available first-hand evidence. Label a hypothetical positioning gap as such. Search results alone do not establish what assistants cite, search volume, difficulty or historic trends.
3. **Pillars.** Give each pillar a purpose, hub topic, supporting topics with distinct reader intent, important internal links and a defensible editorial angle. Use user-supplied or inspected competitor evidence when relevant. Avoid fixed post quotas.
4. **Prioritized backlog.** For each article include a stable lowercase ID, working title, reader task, pillar and priority reason. Record its prerequisites and evidence gaps. Provide a simple first phase and later queue based on capacity.

## Calendar handoff

- A monthly or quarterly calendar uses the actual dates of the requested period. Accept cadence as available weekdays or an explicit list of dates. Exclude holidays or paused dates the user specifies. Check external deadlines and seasonal claims against accessible evidence or label them tentative.
- Use new, refresh and repurpose as distinct work types. A starting mix can guide discussion, but the available inventory and work needed determine the final mix. Capacity applies across all three.
- Schedule prerequisites before dependent posts. A pillar belongs before supporting articles when they need links to it. Mark any real matching existing article as already available rather than reserving a duplicate slot.
- Include intended publish date, title, type, pillar or grouping, owner if given, and source check or internal links required. Dates may be proposed. Refresh old dates only when content changes materially.
- Return any unscheduled rows with the reason, such as capacity, unmet prerequisites, incomplete research or lack of evidence of a material change.

The connected scheduler accepts candidate IDs, titles, task kind, and dependencies. Its first-to-last input order is priority among eligible candidates. It uses inclusive ISO dates, ISO weekdays (Monday = 1, Sunday = 7), optional blackout dates, and optionally already-completed IDs. It returns assigned dates and the unscheduled queue. Editorial priorities and claim checks are still separate work.

Adapted from the upstream [strategy](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog-strategy/SKILL.md) and [calendar](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog-calendar/SKILL.md) workflows.
