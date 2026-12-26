#!/usr/bin/env python3
"""Agent memory wrapper: durable facts in a local memory.db.

DB: ~/workspace/intelligent-memory/memory.db (profile "default", local only,
cloud off, projections never run). Arabic natural questions are expanded to
English keywords because most stored facts are English; results from the
original and expanded queries are merged and deduped.
"""
import argparse, json, os, re, shutil, sqlite3, sys, time
from pathlib import Path

HOME = Path.home()
REPO = Path(os.environ.get("MEMORY_REPO", HOME / "workspace/intelligent-memory/repo"))
DB = Path(os.environ.get("MEMORY_DB", HOME / "workspace/intelligent-memory/memory.db"))
sys.path.insert(0, str(REPO / "plugin"))
from intelligent_memory.core.models import FactInput  # noqa: E402
from intelligent_memory.core.store import MemoryStore  # noqa: E402

PROFILE = "default"

# Arabic term -> English keywords present in stored facts.
ALIASES = {
    "فيسبوك": "Facebook", "صفحة": "Page", "صفحات": "Pages", "حساب": "account",
    "تحت": "under owner", "دمج": "merge", "ندمج": "merge", "إنتاج": "production",
    "الانتاج": "production", "تجربة": "preview trial test", "معاينة": "preview",
    "موافقة": "approval approve", "بوابة": "gate", "قاعدة": "rule",
    "قواعد": "rules", "حد": "maximum limit", "أقصى": "maximum",
    "الحد": "maximum", "لعبة": "game", "اللعبة": "game", "اسم": "name renamed", "حالة": "status state current pending", "حالتها": "status state current pending",
    "وش": "", "ليش": "why gate rule", "قبل": "before",
    "تمويل": "finance", "راتب": "salary",
    "وظيفة": "job", "وظائف": "jobs", "سيرة": "resume", "متجر": "store",
    "حزمة": "bundle", "صوت": "voice audio", "ريلز": "reels", "نشر": "publish",
    "جدولة": "schedule scheduled", "وكيلة": "agent", "وكيل": "agent",
    "لوحة": "board", "مشروع": "project", "سعر": "price", "دفع": "payment",
    "اشتراك": "subscription plan", "عميل": "customer", "مجتمع": "community",
    "تصميم": "design", "أسلوب": "style", "لون": "colour color",
    "جهاز": "PC machine", "حرارة": "heat thermal", "أداء": "performance FPS",
    "ماء": "water sea", "بحر": "sea water", "سفينة": "ship", "نار": "fire",
    "قرار": "decision", "معلق": "pending decision", "مفتوح": "open pending",
    "موعد": "date deadline", "جلسة": "hearing session", "قضية": "claim case",
    "ممنوع": "never do not", "ملغي": "cancelled", "إلغاء": "cancelled",
    "سر": "secret token", "توكن": "token", "مفتاح": "key token",
    "ذاكرة": "memory", "كتابة": "write written", "حقائق": "facts durable", "الحقائق": "facts durable", "مهارة": "skill", "مهارات": "skills",
}
# English keyword -> Arabic aliases attached at import/write time.
REVERSE = {}
for ar, en in ALIASES.items():
    for w in en.split():
        REVERSE.setdefault(w.lower(), set()).add(ar)


def expand(query: str) -> str:
    extra = []
    for ar, en in ALIASES.items():
        if ar in query and en:
            extra.append(en)
    return (query + " " + " ".join(extra)).strip()


def aliases_for(content: str) -> tuple:
    low = content.lower()
    out = set()
    for en, ars in REVERSE.items():
        if re.search(rf"\b{re.escape(en)}\b", low):
            out |= ars
    return tuple(sorted(out))



# --- system update 2026-12-26: clean-by-construction guards ---
NEG = {"never","no","not","dont","don't","cancelled","canceled","ممنوع","لا","لم","لن"}
def _tokens(text):
    # Arabic normalization: ة/ه, ى/ي, إأآ/ا, ؤ/و, ئ/ي (Layla's report 2026-12-26)
    text = text.lower().translate(str.maketrans("ةىإأآؤئ", "هياااوي"))
    return set(re.findall(r"[a-z0-9]+|[\u0600-\u06FF]+", text))
def _db():
    con = sqlite3.connect(DB); con.row_factory = sqlite3.Row; return con
def _clear_conflict(fact_id):
    con = _db(); con.execute("update facts set conflicts_with_id=null where fact_id=?", (fact_id,)); con.commit(); con.close()
def _dedup_hit(content, exclude_id=None):
    toks = _tokens(content)
    if len(toks) < 5: return None
    con = _db()
    rows = con.execute("select fact_id, content, normalized_content from facts where status='active'").fetchall(); con.close()
    best = None
    for r in rows:
        if exclude_id and r["fact_id"] == exclude_id: continue
        other = _tokens(r["normalized_content"] or r["content"])
        if not other: continue
        jac = len(toks & other) / len(toks | other)
        if jac >= 0.85 and bool(toks & NEG) == bool(other & NEG):
            if best is None or jac > best[0]: best = (jac, r["fact_id"])
    return best
def _split_bundled(content):
    parts = [c.strip(" .") for c in re.split(r";\s*", content) if c.strip(" .")]
    if len(parts) < 3 and len(content) <= 300: return None
    if len(parts) < 2: return None
    merged = []
    for c in parts:
        if merged and len(c) < 25: merged[-1] = merged[-1] + "; " + c
        else: merged.append(c)
    return merged if len(merged) >= 2 else None
def _cancellation_sweep(s, new_id, content):
    if not re.search(r"\b(cancelled|canceled|deleted|removed)\b|أُلغي|الغي|حذف|محذوف", content, re.I):
        return []
    entities = set()
    for e in set(re.findall(r"\b[A-Z][A-Za-z0-9]+(?:[A-Z][a-z0-9]+)+\b", content)):
        for m in re.finditer(re.escape(e), content):
            window = content[max(0, m.start()-90):m.end()+90]
            if re.search(r"\b(cancelled|canceled|deleted|removed)\b|أُلغي|حذف", window, re.I):
                entities.add(e); break
    archived = []
    if not entities: return archived
    con = _db()
    rows = con.execute("select fact_id, content from facts where status='active' and fact_id != ?", (new_id,)).fetchall(); con.close()
    counts = {e: sum(1 for r in rows if e in r["content"]) for e in entities}
    GENERIC = {'YouTube','PowerShell','OpenRouter','DeepSeek','SQLite','ProgramData','HoySa'}
    entities = {e for e, c in counts.items() if c <= 4 and e not in GENERIC}
    for r in rows:
        if any(e in r["content"] for e in entities) and not re.search(
            r"\b(cancelled|canceled|deleted|history|backup|formerly)\b|أُلغي|حذف|نسخة احتياطية", r["content"], re.I):
            s.archive(r["fact_id"], reason=f"lifecycle: entity cancelled/deleted in fact {new_id}", audit=True)
            archived.append(r["fact_id"])
    return archived


def _revival_sweep(s, new_id, content):
    if not re.search(r"\b(reopened|revived|restored|resumed|reinstated)\b|أعيد فتح|استؤنف|أُحيي|رجع", content, re.I):
        return []
    entities = set(re.findall(r"\b[A-Z][A-Za-z0-9]+(?:[A-Z][a-z0-9]+)+\b", content))
    if not entities: return []
    con = _db()
    rows = con.execute("select fact_id, content from facts where status='archived'").fetchall(); con.close()
    restored = []
    for r in rows:
        if any(e in r["content"] for e in entities) and not re.search(
            r"\b(cancelled|canceled|deleted)\b|أُلغي|حذف", r["content"], re.I):
            con = _db()
            con.execute("update facts set status='active', updated_at=CURRENT_TIMESTAMP where fact_id=?", (r["fact_id"],))
            con.execute("insert into fact_audit (fact_id, profile, action, reason) values (?,?,?,?)",
                        (r["fact_id"], PROFILE, "restore", f"lifecycle: entity revived in fact {new_id}"))
            con.commit(); con.close()
            restored.append(r["fact_id"])
    return restored

def _maintain(s, changed_id, content, action):
    """Event-driven hygiene: every write maintains the whole store.
    Replaces the weekly schedule ."""
    con = _db()
    cleared = con.execute("update facts set conflicts_with_id=null where conflicts_with_id is not null").rowcount
    con.commit(); con.close()
    out = {}
    if cleared: out["conflict_flags_cleared"] = cleared
    if content:
        revived = _revival_sweep(s, changed_id, content)
        big_revived = _big_entity_sweep(s, changed_id, content, "revive")
        revived = sorted(set(revived) | set(big_revived))
        if revived: out["lifecycle_restored"] = revived
        big_cancelled = _big_entity_sweep(s, changed_id, content, "cancel")
        if big_cancelled: out["lifecycle_archived_big"] = big_cancelled
    out.update(_memory_md_guard())
    if action == "archive":
        # Archiving triggers a full hygiene pass over all active facts.
        con = _db()
        facts = [dict(r) for r in con.execute("select * from facts where status='active' order by fact_id")]
        con.close()
        archived, seen = [], set()
        for fa, fb in _near_dup_pairs(facts):
            if True:
                    keep, drop = (fa, fb) if (fa["importance"], len(fa["content"])) >= (fb["importance"], len(fb["content"])) else (fb, fa)
                    if drop["fact_id"] in seen or keep["fact_id"] in seen: continue
                    s.archive(drop["fact_id"], reason=f"hygiene on archive: near-duplicate of {keep['fact_id']}", audit=True)
                    archived.append(drop["fact_id"]); seen.add(drop["fact_id"]); seen.add(keep["fact_id"])
        if archived: out["hygiene_archived"] = archived
    return out


# --- filters + semantic supersede guard 2026-12-26  ---
# Map your own topic scopes to filters here; unknown scopes still classify
# from content, and "projects-<name>" scopes tag themselves automatically.
SCOPE_FILTERS = {
    "legal": {"legal"}, "jobs": {"jobs"}, "marketing": {"marketing"},
    "machine": {"machine"}, "games": {"games"}, "money": {"money"},
    "projects": {"projects"}, "preferences": {"preferences"},
}
def classify(content, scope="", project="", kind=""):
    tags = set(SCOPE_FILTERS.get(scope, set()))
    if scope.startswith("projects-"): tags.add("projects:" + scope[9:])
    if project: tags.add("projects:" + re.sub(r"[^a-z0-9]+", "-", project.lower()).strip("-"))
    if kind == "rule": tags.add("preferences")
    low = content.lower()
    if re.search(r"\b(price|salary|payment|budget|revenue|cost|usd|sar)\b|ريال|دولار|راتب|سعر|ميزانية|مبلغ", low): tags.add("money")
    if re.search(r"\b(court|claim|hearing|contract|lawsuit)\b|قضية|جلسة|محكمة|عقد", low): tags.add("legal")
    if re.search(r"\b(prefers?|likes?|never|always|hates?)\b|يفضل|يحب|ممنوع|دائماً|لا يحب", low): tags.add("preferences")
    if re.search(r"\b(facebook|instagram|reels|youtube|marketing|followers)\b|تسويق|متابعين", low): tags.add("marketing")
    if re.search(r"\b(pc|laptop|gpu|cpu|windows|driver)\b|جهاز|لابتوب", low): tags.add("machine")
    return sorted(tags) or ["general"]

def _tag_fact(fact_id, content, scope="", project="", kind=""):
    con = _db()
    row = con.execute("select tags_json from facts where fact_id=?", (fact_id,)).fetchone()
    old = set(json.loads(row[0] or "[]")) if row else set()
    old = {x for x in old if ":" in x or x in {"preferences","money","legal","jobs","marketing","machine","games","projects","general","people"}}
    tags = sorted(old | set(classify(content, scope, project, kind)))
    con.execute("update facts set tags_json=? where fact_id=?", (json.dumps(tags), fact_id))
    con.commit(); con.close()
    return tags

def _numbers(text):
    return set(re.findall(r"\d[\d,]*\.?\d*", text.replace(",", "")))
def _dates(text):
    return sorted(re.findall(r"20\d\d-\d\d-\d\d", text))

def _semantic_guard(s, new_id, content, new_tags):
    """Same-filter facts on same topic with changed numbers/dates:
    auto-supersede only on high similarity + newer explicit date;
    otherwise report candidates for the agent to revise immediately."""
    nums = _numbers(content)
    if not nums: return {}
    toks = _tokens(content)
    prefixes = {x.split(":")[0] for x in new_tags}
    proj_tags = {x for x in new_tags if x.startswith("projects:")}
    con = _db()
    rows = con.execute("select fact_id, content, normalized_content, tags_json from facts where status='active' and fact_id != ?", (new_id,)).fetchall()
    con.close()
    auto, candidates = [], []
    for r in rows:
        rtags = set(json.loads(r["tags_json"] or "[]"))
        if proj_tags and not (rtags & proj_tags): continue
        if not proj_tags and not ({x.split(":")[0] for x in rtags} & prefixes): continue
        other = _tokens(r["normalized_content"] or r["content"])
        if not other: continue
        jac = len(toks & other) / len(toks | other)
        entities = set(re.findall(r"\b[A-Z][A-Za-z0-9]+(?:[A-Z][a-z0-9]+)+\b", content))
        if jac >= 0.85: continue
        if jac < 0.4 and not (jac >= 0.28 and any(e in r["content"] for e in entities)): continue
        if bool(toks & NEG) != bool(other & NEG): continue
        onums = _numbers(r["content"])
        if not onums or onums == nums: continue
        nd, od = _dates(content), _dates(r["content"])
        if jac >= 0.6 and nd and od and nd[-1] > od[-1]:
            con = _db()
            con.execute("update facts set status='superseded', updated_at=CURRENT_TIMESTAMP where fact_id=?", (r["fact_id"],))
            con.execute("insert into fact_audit (fact_id, profile, action, reason) values (?,?,?,?)",
                        (r["fact_id"], PROFILE, "supersede", f"semantic guard: changed values in newer fact {new_id}"))
            con.commit(); con.close()
            auto.append(r["fact_id"])
        else:
            candidates.append({"fact_id": r["fact_id"], "similarity": round(jac, 2),
                               "old_numbers": sorted(onums), "new_numbers": sorted(nums)})
    out = {}
    if auto: out["semantic_superseded"] = auto
    if candidates: out["possible_supersede"] = sorted(candidates, key=lambda c: -c["similarity"])[:3]
    return out

def cmd_tag(args):
    con = _db()
    rows = con.execute("select fact_id, content, scope, project, kind from facts where status='active'").fetchall()
    con.close()
    from collections import Counter
    dist = Counter()
    for r in rows:
        for tag in _tag_fact(r["fact_id"], r["content"], r["scope"], r["project"], r["kind"]):
            dist[tag.split(":")[0]] += 1
    print(json.dumps({"tagged": len(rows), "filters": dict(dist.most_common())}, ensure_ascii=False))


def _number_twin(content):
    """Active fact identical except numbers/dates: the store's normalized
    hash swallows such writes, so route them as an explicit supersede."""
    toks = {x for x in _tokens(content) if not x.isdigit()}
    nums = _numbers(content)
    if not nums or len(toks) < 4: return None
    con = _db()
    rows = con.execute("select fact_id, content, normalized_content from facts where status='active'").fetchall(); con.close()
    for r in rows:
        other = {x for x in _tokens(r["normalized_content"] or r["content"]) if not x.isdigit()}
        if other == toks and _numbers(r["content"]) != nums:
            return r["fact_id"]
    return None


# --- remaining strengthening layers 2026-12-26  ---
# Add your own Arabic name -> Latin entity mappings here, e.g. {"مشروعي": "MyProject"}.
ENTITY_ALIASES = {}
def _entities_in(content):
    ents = set(re.findall(r"\b[A-Z][A-Za-z0-9]+(?:[A-Z][a-z0-9]+)+\b", content))
    for ar, en in ENTITY_ALIASES.items():
        if ar in content: ents.add(en)
    return ents

def _big_entity_sweep(s, new_id, content, mode):
    """Cancellation/revival for big or Arabic-named entities: batched,
    capped, rules and historical facts untouched, fully audited."""
    if mode == "cancel":
        if not re.search(r"\b(cancelled|canceled|deleted|removed|shut down)\b|أُلغي|الغي|حذف|محذوف|أُغلق", content, re.I): return []
    else:
        if not re.search(r"\b(reopened|revived|restored|resumed|reinstated)\b|أعيد فتح|استؤنف|أُحيي", content, re.I): return []
    entities = _entities_in(content)
    if not entities: return []
    con = _db()
    status = "active" if mode == "cancel" else "archived"
    rows = con.execute("select fact_id, content, kind from facts where status=? and fact_id != ?", (status, new_id)).fetchall()
    con.close()
    done = []
    for r in rows:
        if len(done) >= 25: break
        if r["kind"] == "rule": continue
        if not any(e in r["content"] for e in entities): continue
        if re.search(r"\b(cancelled|canceled|deleted|history|backup|formerly|reopened|revived)\b|أُلغي|حذف|نسخة احتياطية|أعيد فتح", r["content"], re.I): continue
        if mode == "cancel":
            # big entities: only present-tense operational facts, not history
            if not re.search(r"\b(is|are|current|currently|active|live|pending|running)\b|حالياً|الآن|قيد", r["content"], re.I): continue
            s.archive(r["fact_id"], reason=f"lifecycle: entity cancelled in fact {new_id}", audit=True)
        else:
            con = _db()
            con.execute("update facts set status='active', updated_at=CURRENT_TIMESTAMP where fact_id=?", (r["fact_id"],))
            con.execute("insert into fact_audit (fact_id, profile, action, reason) values (?,?,?,?)",
                        (r["fact_id"], PROFILE, "restore", f"lifecycle: entity revived in fact {new_id}"))
            con.commit(); con.close()
        done.append(r["fact_id"])
    return done

def _memory_md_guard():
    """Alert when background writes bloat MEMORY.md past its router role."""
    import hashlib
    f = HOME / "MEMORY.md"
    if not f.exists(): return {}
    data = f.read_bytes(); size = len(data)
    state_file = DB.parent / "memory-md-state.json"
    if size <= 4096:
        state_file.write_text(json.dumps({"size": size, "hash": hashlib.sha256(data).hexdigest()}))
        return {}
    return {"memory_md_alert": f"MEMORY.md is {size} bytes (>4KB router limit); move stray facts to memory.db and trim"}

def _near_dup_pairs(facts, threshold=0.8):
    """Incremental candidate generation via token inverted index."""
    sets = [_tokens(f["normalized_content"] or f["content"]) for f in facts]
    index = {}
    for i, toks in enumerate(sets):
        for tok in toks: index.setdefault(tok, []).append(i)
    seen_pairs, pairs = set(), []
    for tok, ids in index.items():
        if len(ids) > 200: continue
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                i, j = ids[a], ids[b]
                if (i, j) in seen_pairs: continue
                seen_pairs.add((i, j))
                x, y = sets[i], sets[j]
                if x and y and len(x & y) / len(x | y) >= threshold and bool(x & NEG) == bool(y & NEG):
                    pairs.append((facts[i], facts[j]))
    return pairs

def store() -> MemoryStore:
    DB.parent.mkdir(parents=True, exist_ok=True)
    return MemoryStore(DB, profile=PROFILE)


def cmd_recall(args):
    s = store()
    t0 = time.perf_counter()
    pool = {}
    for qi, q in enumerate(dict.fromkeys([args.query, expand(args.query)])):
        for rank, f in enumerate(s.search(q, limit=args.limit * 3)):
            key = f.fact_id
            eff = rank + qi * 2
            if key not in pool or eff < pool[key][0]:
                pool[key] = (eff, f)
    terms = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", expand(args.query))}
    ar_terms = [w for w in re.findall(r"[\u0600-\u06FF]{3,}", args.query)]
    def score(item):
        rank, f = item
        low = f.content.lower()
        overlap = sum(1 for w in terms if w in low)
        ar = sum(0.5 for w in ar_terms if w in f.content and w not in {'قاعدة','وش','ليش','قبل','تحت'})
        pointer = -3 if low.startswith("`~/memory/topics") or "open for" in low[:80] else 0
        entities = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", args.query)}
        entity = 3 * sum(1 for w in entities if w in low) - (5 if entities and not any(w in low for w in entities) else 0)
        rule_boost = 2.5 if getattr(f, 'kind', '') == 'rule' else 0
        short = 1.0 if len(f.content) < 140 else 0
        return overlap + ar + entity + f.importance * 0.5 - rank * 0.45 + pointer + rule_boost + short
    merged = [f for _, f in sorted(pool.values(), key=score, reverse=True)][: args.limit]
    ms = (time.perf_counter() - t0) * 1000
    for f in merged:
        prov = s.list_provenance(f.fact_id)
        src = prov[0].source_ref if prov else "?"
        print(f"[{f.fact_id}] ({src}) {f.content}")
    print(f"-- {len(merged)} facts, {ms:.0f}ms, expanded: {expand(args.query)}")
    s.close()


def _remember_one(s, args, content, supersedes_id=None):
    if not supersedes_id:
        twin = _number_twin(content)
        if twin: supersedes_id = twin
    hit = _dedup_hit(content, exclude_id=supersedes_id)
    if hit and not supersedes_id:
        return {"fact_id": hit[1], "created": False, "deduped": round(hit[0], 2)}
    kw = dict(content=content, kind=args.kind, scope=args.scope,
              source="agent", source_ref=args.source_ref, profile=PROFILE,
              quote=args.quote or content[:500], aliases=aliases_for(content),
              confidence=0.9, importance=args.importance)
    if supersedes_id: kw["supersedes_id"] = supersedes_id
    r = s.remember(FactInput(**kw))
    _clear_conflict(r.fact_id)
    out = {"fact_id": r.fact_id, "created": r.created}
    if supersedes_id: out["superseded"] = supersedes_id
    swept = _cancellation_sweep(s, r.fact_id, content)
    if swept: out["lifecycle_archived"] = swept
    tags = _tag_fact(r.fact_id, content, args.scope, getattr(args, "project", ""), args.kind)
    out["filters"] = tags
    if not supersedes_id:
        out.update(_semantic_guard(s, r.fact_id, content, tags))
    out.update(_maintain(s, r.fact_id, content, "remember"))
    return out

def cmd_remember(args):
    s = store()
    parts = _split_bundled(args.content)
    if parts:
        results = [_remember_one(s, args, c) for c in parts]
        print(json.dumps({"split_into": results}, ensure_ascii=False))
    else:
        print(json.dumps(_remember_one(s, args, args.content), ensure_ascii=False))
    s.close()


def cmd_revise(args):
    s = store()
    parts = _split_bundled(args.content)
    if parts:
        first = _remember_one(s, args, parts[0], supersedes_id=args.fact_id)
        rest = [_remember_one(s, args, c) for c in parts[1:]]
        print(json.dumps({"split_into": [first] + rest, "superseded": args.fact_id}, ensure_ascii=False))
    else:
        out = _remember_one(s, args, args.content, supersedes_id=args.fact_id)
        out["superseded"] = args.fact_id
        print(json.dumps(out, ensure_ascii=False))
    s.close()


def cmd_forget(args):
    s = store()
    if args.mode == "archive":
        s.archive(args.fact_id, reason=args.reason, audit=True)
    elif args.mode == "revoke":
        s.revoke(args.fact_id, reason=args.reason)
    elif args.mode == "restore":
        s.restore(args.fact_id, reason=args.reason)
    out = {"fact_id": args.fact_id, "mode": args.mode}
    out.update(_maintain(s, args.fact_id, "", args.mode))
    print(json.dumps(out, ensure_ascii=False))
    s.close()



def cmd_hygiene(args):
    s = store(); con = _db()
    facts = [dict(r) for r in con.execute("select * from facts where status='active' order by fact_id")]
    report = {"active": len(facts)}
    report["conflict_flags"] = sum(1 for f in facts if f["conflicts_with_id"])
    report["bundled"] = sum(1 for f in facts if f["content"].count(";") >= 2)
    report["pending_wording"] = sum(1 for f in facts if re.search(
        r"\b(pending|awaiting|undecided)\b|معلق|بانتظار", f["content"], re.I))
    pairs = _near_dup_pairs(facts)
    report["near_dup_pairs"] = [[a["fact_id"], b["fact_id"]] for a, b in pairs]
    dead = []
    cancelled_entities = set()
    for f in facts:
        for e in set(re.findall(r"\b[A-Z][A-Za-z0-9]+(?:[A-Z][a-z0-9]+)+\b", f["content"])):
            for m in re.finditer(re.escape(e), f["content"]):
                window = f["content"][max(0, m.start()-90):m.end()+90]
                if re.search(r"\b(cancelled|canceled|deleted)\b|أُلغي|حذف", window, re.I):
                    cancelled_entities.add(e); break
    cancelled_entities = {e for e in cancelled_entities
                          if sum(1 for f in facts if e in f["content"]) <= 8}
    for f in facts:
        if any(e in f["content"] for e in cancelled_entities) and not re.search(
            r"\b(cancelled|canceled|deleted|history|backup|formerly)\b|أُلغي|حذف|نسخة احتياطية", f["content"], re.I):
            dead.append(f["fact_id"])
    report["dead_candidates"] = dead
    if args.apply:
        bdir = DB.parent / "backups"; bdir.mkdir(exist_ok=True)
        stamp = time.strftime("%Y-%m-%d")
        shutil.copy(DB, bdir / f"memory-hygiene-{stamp}.db")
        for old in sorted(bdir.glob("memory-hygiene-*.db"))[:-4]: old.unlink()
        con.execute("update facts set conflicts_with_id=null where conflicts_with_id is not null"); con.commit()
        archived = []
        seen = set()
        for a, b in pairs:
            keep, drop = (a, b) if (a["importance"], len(a["content"])) >= (b["importance"], len(b["content"])) else (b, a)
            if drop["fact_id"] in seen or keep["fact_id"] in seen: continue
            s.archive(drop["fact_id"], reason=f"hygiene: near-duplicate of {keep['fact_id']}", audit=True)
            archived.append(drop["fact_id"]); seen.add(drop["fact_id"]); seen.add(keep["fact_id"])
        # dead_candidates are report-only: auto-archiving them proved too broad
        report["applied"] = {"backup": f"memory-hygiene-{stamp}.db",
                             "conflict_flags_cleared": report["conflict_flags"],
                             "archived": archived}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    con.close(); s.close()

def cmd_status(args):
    s = store()
    print(json.dumps({"db": str(DB), "db_bytes": DB.stat().st_size if DB.exists() else 0,
                      "profile": PROFILE, "active": s.active_count(),
                      "status_counts": s.status_counts()}, ensure_ascii=False, indent=2))
    s.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Agent intelligent memory (memory.db)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recall"); r.add_argument("query"); r.add_argument("--limit", type=int, default=6); r.set_defaults(fn=cmd_recall)
    m = sub.add_parser("remember"); m.add_argument("content")
    m.add_argument("--kind", default="fact"); m.add_argument("--scope", default="global")
    m.add_argument("--source-ref", default="conversation"); m.add_argument("--quote", default="")
    m.add_argument("--importance", type=float, default=0.7); m.set_defaults(fn=cmd_remember)
    v = sub.add_parser("revise"); v.add_argument("fact_id", type=int); v.add_argument("content")
    v.add_argument("--kind", default="fact"); v.add_argument("--scope", default="global")
    v.add_argument("--source-ref", default="conversation"); v.add_argument("--quote", default="")
    v.add_argument("--importance", type=float, default=0.7); v.set_defaults(fn=cmd_revise)
    f = sub.add_parser("forget"); f.add_argument("fact_id", type=int)
    f.add_argument("--mode", choices=["archive", "revoke", "restore"], default="archive")
    f.add_argument("--reason", default=""); f.set_defaults(fn=cmd_forget)
    st = sub.add_parser("status"); st.set_defaults(fn=cmd_status)
    h = sub.add_parser("hygiene"); h.add_argument("--apply", action="store_true"); h.set_defaults(fn=cmd_hygiene)
    tg = sub.add_parser("tag"); tg.set_defaults(fn=cmd_tag)
    a = p.parse_args(); a.fn(a)
