---
name: intelligent_memory
description: Durable fact store in a local memory.db. Use whenever prior facts, decisions, people, projects, money, dates, open items or standing rules matter before acting or answering, and whenever a durable fact, decision, correction or open item is learned and must be remembered. Replaces writing facts into MEMORY.md.
---

# Intelligent Memory (memory.db)

Durable facts live in `~/workspace/intelligent-memory/memory.db`, not in
`~/MEMORY.md`. `MEMORY.md` is a small router with standing rules only.
Repo code: `~/workspace/intelligent-memory/repo` (commit 3100c82), local
only, cloud off, projections never run outside that folder.
Wrapper: `~/workspace/custom-skills/intelligent_memory/scripts/memory.py`
(profile `default`; Arabic questions are expanded to English keywords and
results reranked, because most facts are English).

## Query before acting

- Before acting on or answering about prior work, decisions, people,
  projects, money, dates or open items, recall first:

  `python3 ~/workspace/custom-skills/intelligent_memory/scripts/memory.py recall "<query>"`

- Query in Arabic or English; include names/identifiers exactly. Read the
  top facts with their source refs. If recall is thin or stale-looking,
  query again with English keywords, then check `~/memory/topics/` detail
  files, then verify live where the fact can change (GitHub, Cloudflare,
  board, production). Memory is a lead, not proof.
- Open decisions and dated checks: recall with scope terms such as
  `pending decision` / `قرار معلق`.

## Write durable facts to the db, never to MEMORY.md

- **NEVER write facts into `~/MEMORY.md`.** It holds standing rules and the
  router only, under 4KB. Only the owner may add or change a standing-rule
  line there. If background memory jobs append facts to it, consolidate
  them into memory.db and prune it back under 4KB.
- New durable fact, decision, correction or open item:

  `python3 ~/workspace/custom-skills/intelligent_memory/scripts/memory.py remember "<fact, dated>" --source-ref "<where>" --quote "<verbatim source>"`

- Changed fact: `revise <fact_id> "<new fact>"` — the old fact is
  superseded, never stacked beside the new one. Wrong/obsolete fact:
  `forget <fact_id> --mode archive|revoke` with a reason; `restore` undoes
  a revoke.
- One fact per write, dated when it can go stale, with a source quote.
  Secrets, tokens, passwords and ID/account numbers are never stored.
- `conflicts_with` flags from lexical detection are noisy on dense prose;
  ignore them unless the two facts genuinely contradict, then revise.
- Health check: `.../memory.py status` reports db size and fact counts.
- Filters: `.../memory.py tag` backfills filter tags on active facts.

## System update 2026-12-26 

Wrapper guards, tested on a db copy before production:
- Conflict flags from lexical detection are cleared on every write.
- Dedup on write: a near-identical active fact (token similarity >= 0.85,
  same negation polarity) is reused, not duplicated (`deduped` in output).
- Bundled writes (>2 clauses or >300 chars with clauses) split into
  standalone facts automatically (`split_into` in output).
- Rules rank above ordinary facts in recall.
- Cancellation lifecycle: recording a cancellation/deletion archives the
  entity's remaining present-tense facts when the entity is rare
  (<=4 active facts) and named beside the cancellation word
  (`lifecycle_archived` in output). Generic entities are exempt.
- `memory.py hygiene [--apply]`: rotating backup (keeps 4), clears
  conflict flags, archives one of each near-duplicate pair, reports
  bundled/pending/dead candidates. Dead candidates are report-only,
  never auto-archived (auto-archiving them proved too broad 2026-12-26;
  the run was restored from its own backup and the logic fixed).
- Event-driven maintenance replaces the weekly cron : every remember/revise/forget runs `_maintain` over the
  whole store — conflict flags cleared, cancellation sweep archives,
  revival sweep restores archived facts of a reopened entity, and an
  archive action triggers a full near-duplicate hygiene pass.
  `hygiene` remains available manually; no schedule.
- Filters + semantic supersede guard :
  every fact auto-tagged (`projects:<name>`, `preferences`, `money`,
  `legal`, `jobs`, `marketing`, `machine`, `games`, `general`) in
  tags_json; `memory.py tag` backfills. On write the guard compares
  only same-filter facts: identical-except-numbers supersedes the old
  fact; high similarity + changed numbers + newer explicit date
  auto-supersedes; medium similarity returns `possible_supersede`
  candidates in the write output — revise them in the same turn.
- Remaining layers live 2026-12-26: big/Arabic-entity cancellation and
  revival sweep (batched, cap 25/write, rules and historical facts
  untouched, present-tense only for big entities); MEMORY.md bloat
  guard alerts in write output when the router exceeds 4KB;
  near-duplicate detection uses a token inverted index (hygiene
  ~1.8s vs 3.7s). One-time backlog cleanup (bundled/pending/dead)
  delegated with its own backup and log.
