# Adoption prompt

Hand this to your agent together with this repository:

> Adopt this memory system in your own environment, end to end, then report
> with counts and verification. Do not wait for extra permission for
> operational steps; stop only at sensitive matters. This is your memory
> only: do not touch any project production or merge anything.
>
> 1. Back up your current memory in full first.
> 2. Copy `intelligent_memory/SKILL.md` to
>    `~/workspace/custom-skills/intelligent_memory/SKILL.md`,
>    `intelligent_memory/scripts/memory.py` to
>    `~/workspace/custom-skills/intelligent_memory/scripts/memory.py`, and
>    `repo/` to `~/workspace/intelligent-memory/repo/`. Read the README.
> 3. Test on a copy before production:
>    `MEMORY_DB=/tmp/test-memory.db python3 ~/workspace/custom-skills/intelligent_memory/scripts/memory.py status`
> 4. Import your current facts from `MEMORY.md` and topic files with
>    `remember`, each with a `file:line` source and a quote. The database is
>    created at `~/workspace/intelligent-memory/memory.db`.
> 5. Run `memory.py tag` and `memory.py hygiene`.
> 6. `MEMORY.md` becomes router + rules only, under 4KB, no facts, pointing
>    at the skill, with the rule that clean active facts live in `memory.db`
>    and are updated as needed.
>
> After install: query before acting, write with a source quote, revise
> replaces and never stacks, no secrets ever, no projections, no weekly
> schedule; maintenance is event-driven inside the wrapper. Resolve any
> `possible_supersede` immediately.
>
> Before reporting, verify and state the counts: database status, zero
> conflicts and near-duplicates, `MEMORY.md` size, successful retrieval on
> three real questions from your work, and a changed-number guard test on a
> copy. Raise any blocker verbatim, without secrets.
