# 0006. Retrieval function and fail-closed rules

- Status: Proposed
- Date: 2026-12-15
- Owner: Vault (Indra)
- Reviewers: Shield + Proof (Kartick), Keystone (Rajesh), Lens (Narashimha), leads (Madhan)

## Context

Invariant I-5: permissions are enforced in the retrieval SQL, never by the model. The previous
attempt filtered results in Python after search. A bug in that filter leaked documents, and the
leak was hard to test because the filter ran in many places. Plan 03 (KN-17, section 5 "Vault")
asks for **one door to document chunks**: a single SQL function that applies audience, status and
validity to both the BM25 and the dense leg before fusion. The API role must not be able to read
chunk tables directly. P0's exit gate is 0 leaks in 120 cross-group probes, and a restore from
backup must pass the same suite.

## Decision

1. **One function.** `retrieval.search_chunks(p_org uuid, p_groups text[], p_query text,
   p_dense vector, p_as_of timestamptz, p_k int)` is the only way to read chunks. It is
   `SECURITY DEFINER`, owned by `utinix_retrieval_owner` (a role that cannot log in), with
   `SET search_path = pg_catalog, knowledge, retrieval` pinned in the definition.
2. **Filter inside each leg, before fusion.** Both the BM25 leg and the dense (HNSW) leg run the
   same predicate:

   ```sql
   c.org_id = p_org
   AND c.audience && p_groups          -- at least one group in common
   AND c.status = 'effective'
   AND c.valid @> p_as_of              -- the version in force at the as-of time
   ```

   `status` and `valid` are copied onto each chunk from its clause (or document version) in the
   same transaction that publishes or supersedes it, so the filter needs no join and can run
   inside the HNSW and BM25 index scans. A test checks that no chunk's copy disagrees with its
   clause.

   Reciprocal-rank fusion (k = 60) then combines the two ranked lists. Filtering after fusion is
   forbidden: a top-k list filtered later can return documents a user may not see if any later
   code path forgets the filter, and it also silently shrinks recall.
3. **Grants.** `utinix_api` gets `EXECUTE` on the function and `USAGE` on schema `retrieval`
   only. It has no `SELECT` on any table in `knowledge`. Lens and Relay write chunks through
   `utinix_worker`, which has `INSERT`/`UPDATE` on the knowledge tables but no `EXECUTE` on the
   function (writers do not read through the user door).
4. **RLS backstop.** Every knowledge table has `FORCE ROW LEVEL SECURITY` with a policy on
   `org_id = current_setting('app.org_id')::uuid` and
   `audience && string_to_array(current_setting('app.user_groups'), ',')`. If someone later grants
   `SELECT` by mistake, the policy still filters. Settings are set with `SET LOCAL` per
   transaction, never per session, so a pooled connection cannot carry another user's groups.
5. **Fail closed.**
   - Groups come only from the verified session (I-2). Vault receives them as a typed
     `RetrievalScope`; it never reads groups from a request body.
   - An empty group list returns no rows (`'{}' && anything` is false). An unknown group matches
     nothing because no chunk carries it.
   - A missing `p_as_of` is an error in Python before SQL is sent; the function never defaults it.
   - Any database error, timeout (statement_timeout 2 s inside the function) or type error makes
     `RetrievalPort.retrieve` return `[]` and emit a `vault.retrieval.failed` metric with the
     error class (no query text, I-1). Weave then answers with a typed refusal (I-4).
   - There is no semantic or result cache in front of the function. A cache keyed on question
     text would serve one group's answer to another.
6. **Supersession.** A clause has at most one effective version at any instant. This is a
   database constraint, not application logic:
   `EXCLUDE USING gist (clause_id WITH =, valid WITH &&) WHERE (status = 'effective')`.
   Superseding a clause closes the old `valid` range and opens the new one in one transaction.
7. **Proof.** The leak suite (`tests/leak/`, co-owned with Shield + Proof) runs the 120 probes
   against a Testcontainers Postgres built by the same migrations. It also runs after a
   backup-and-restore cycle in staging.

### Words in every scheduled language (ADR 0034, #612; migration 0026)

The lexical leg is `to_tsvector('simple', knowledge.lexical_text(content))`, and the query goes
through the same `knowledge.lexical_text()`. `simple` keeps every script and stems nothing.
Postgres's word parser takes letters from the database's `LC_CTYPE`: with `en_US.UTF-8` all 22
scheduled languages and English split correctly, but with `C` (CloudNativePG's default) every
non-ASCII mark counts as a letter, so `बिल।धन्यवाद` or `بل۔شکریہ` stays one word and neither half
is found. `lexical_text()` turns the danda, double danda, Urdu and Arabic marks, Ol Chiki and
Meetei Mayek stops, the no-break space and the General Punctuation block into spaces by code
point, so the result does not depend on the locale. ZWNJ and ZWJ stay: they sit inside words.

Checked by `tests/integration/test_lexical_languages.py`: one sentence per language is found by
one of its words through `search_chunks()` with the dense leg off; each mark separates words;
and a `C`-locale database splits the same way. No language fails today, so none needs a plan.
Still open, not a splitting fault: no stemming or matra-insensitive match in any Indic language
(`बिल` does not find `बिलों`); the dense leg covers those until a BM25 engine is chosen.

## Alternatives considered

| Option | Why not |
|---|---|
| Filter in Python after search | The failure we are fixing; untestable in one place |
| Filter only after RRF fusion | Recall loss and a second place where a forgotten filter leaks |
| RLS alone, API role reads tables | RLS depends on a session setting; one missed `SET LOCAL` leaks. Kept as backstop only |
| Separate index per group | Thousands of groups (O&M-Field alone has 3,420 members across sub-divisions); index explosion; ACL changes need re-indexing |
| Vector database with metadata filter (Qdrant, Milvus) | Second store to keep consistent with versions and ACLs; transactions across ACL, version and audit are lost |

## Switch trigger

- Fused retrieval p95 above 150 ms at P1 corpus size, after HNSW `ef_search` and iterative scan
  tuning: consider partitioning chunks by collection.
- HNSW with the audience filter drops fused recall@150 below the Proof gate: enable pgvector
  iterative index scans (`hnsw.iterative_scan = relaxed_order`) or a pre-filtered exact scan for
  small audiences.

## Consequences

- Easier: one function to review, one place to test, grants prove the API cannot bypass it.
- Harder: every new retrieval feature (filters by collection, by date) is a change to the
  function and a migration, reviewed by Vault.
- Must verify: the leak suite, a grants test (`utinix_api` `SELECT` on `knowledge.chunk` fails),
  the exclusion-constraint test, and the empty-groups test, all on Testcontainers.
