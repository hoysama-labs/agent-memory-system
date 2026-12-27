# Full guide

## The problem

Agent memory usually lives in one growing Markdown file. It is injected
every turn, so it costs tokens forever; rules, facts, status and history
pile into the same paragraphs; stale facts stand next to current ones and
the agent cannot tell which wins.

## The split

- `MEMORY.md` (under 4KB): standing rules and a router only. It tells the
  agent where facts live and how to use them. It never holds facts.
- `memory.db` (SQLite): every durable fact, with provenance
  (`file:line` source + quote), lifecycle state, filters and timestamps.
  Queried on demand, so it can grow without taxing every turn.

![Architecture](../assets/architecture-en.webp)

## Writing facts

Use `remember` with a source and a quote. The wrapper then, on every
write, runs event-driven maintenance:

1. Dedup: a near-identical fact returns the existing one instead of stacking.
2. Split: a bundled multi-clause fact is split into standalone facts.
3. Semantic supersede guard: the same statement with a changed number
   (price, date, count) supersedes the old fact automatically when the
   match is confident, and returns `possible_supersede` candidates to
   resolve immediately when it is not.
4. Cancellation / revival sweeps: recording that a project is cancelled
   archives its present-tense facts; reopening it revives them.
5. Filter tagging: facts are tagged `projects:<name>`, `preferences`,
   `money`, `legal`, `jobs`, `marketing`, `machine`, `games`, `general`,
   so recall and the guard compare like with like.
6. Router-bloat alert: if `MEMORY.md` grows past 4KB, the write result
   flags it so stray facts get merged into the database and trimmed.

![Fact lifecycle](../assets/lifecycle-en.webp)

## Recalling

`recall` merges the original query with an Arabic-to-English expanded one,
because stored facts are often English while questions are Arabic. Arabic
normalization folds ة/ه, ى/ي and hamza variants, so spelling differences
do not break matching — including the number guard. Rules rank above
ordinary facts, and short current facts above long historical ones.

## Hygiene

`hygiene` reports active counts, conflict flags, bundled facts,
pending-phrased facts, near-duplicate pairs and death candidates.
`hygiene --apply` clears conflict noise and archives one copy of each
near-duplicate pair, after taking a rotating backup. Death candidates are
report-only by design: archiving them is a decision, not automation.

## Adoption checklist

1. Full backup of current memory.
2. Install skill, wrapper and core; test on a copy (`MEMORY_DB=/tmp/...`).
3. Import existing facts with source + quote; run `tag`, then `hygiene`.
4. Replace `MEMORY.md` with the router template.
5. Verify: zero conflicts and near-duplicates, router under 4KB, three
   real recall questions answered correctly, changed-number test on a copy.

A ready-made prompt for handing this to an agent is in
[`ADOPTION-PROMPT.md`](../ADOPTION-PROMPT.md).
