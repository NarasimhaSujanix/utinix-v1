# 0042. Employees send files in for a collection; a knowledge owner decides

- Status: Proposed
- Date: 2026-12-30
- Owner: Lens (Narasimha) + Vault (Indra)
- Reviewers: leads, Converse chat (Ajith)

## Context

The chat app's Knowledge section shows the collections a person can read (migration 0033). Its
"Suggest a document" button had only a mock behind it. Files enter a collection today through the
admin console, by a knowledge owner or platform admin, and are read at once.

Adding to a library changes what every reader is answered from. The review of PR #635 asked for
two people on it: whoever adds a file is not the one who approves it.

## Decision

1. **Anyone who can open a collection may send a file for it**, with an optional reason. The file
   passes the same checks as a console upload and is stored. It becomes a row in
   `knowledge.suggestion`, not an ingestion job, so Lens does not read it and no search can find it.
2. **A knowledge owner who can open the collection, and did not send the file, approves or refuses
   it.** An owner's own file needs another owner. The rule is in the SQL function and in a table
   constraint, so no caller can go round it.
3. **Approving queues the file for Lens in the same transaction.** From there it is an ordinary
   ingestion: same virus scan, masking, held tables and versions. A decision is final.
4. **The owner reads the file itself before deciding.** It can be downloaded, as an attachment
   only, by the owner who decides and by its sender, once the virus scan has passed it. The card
   makes no claim about the content, because nothing has read it yet.
5. **The list says when a name is taken.** A file with the name of a document becomes its next
   version, as in the console. The owner is told when that name is in force, being read, or
   waiting too.
6. **The collection's own rules hold.** File types, leave-out patterns, size, duplicates and the
   effective date (AD-KN-02) are checked when the owner approves, as for a console upload. A file
   they do not admit stays waiting. A collection that dates files by their upload dates this one
   from the day it is approved, because nobody could find it before.

Limits: one person can have 20 files waiting and sends one at a time. These uploads have their own
two slots, so they never hold up the console. A refused file is shown to its sender for 30 days.

## Consequences

- With one knowledge owner in an organisation, that owner's own files wait for ever. Give the role
  to a second person first.
- Any knowledge owner who can open the collection may decide, not only its named owner.
- The console still publishes with one person. Bringing it under the same rule is a separate
  decision for the leads.
- A waiting file has no expiry, and nobody is notified. The Knowledge section shows the count.
- A collection that needs an effective date for each file cannot approve one sent in: the review
  has no date field yet. The owner downloads it and adds it in the console.
- A refused file stays in storage. Removing it belongs with the retention work.
- Suggesting, approving and refusing each leave an `ops.outbox` row of ids and codes (I-1). The
  relay that copies outbox rows to `utinix_audit` is not built yet.
- Downgrading 0037 drops the waiting files' rows. Approved files are ordinary jobs and stay.
