"""Build candidate corrections for batches 1-9 and the list of rows needing a decision.

Pass 1: rule-based proposals (audit_batches.propose) on every row.
Pass 2: duplicate groups (same comment text) are harmonised by word boundaries:
        a batch-1 copy that has no remaining flag wins (batch 1 was corrected by the annotator);
        otherwise the copy with no remaining flag that most copies agree on; otherwise flagged.
Pass 3: MANUAL overrides (hand-checked, letter-verified) for rows the rules cannot decide.
Outputs: candidates.json  {id: {"batch", "text", "annotator", "proposed", "why"}}
         needs_decision.txt (rows still flagged after all passes)
"""
import json, sys, collections
sys.path.insert(0, "/home/claude/pkg/review")
import audit_batches as ab
from evaluate import cuts

A = "/mnt/user-data/attachments/8e9ce38c-4eb8-500d-b729-384428fde79c/"
LATEST = {1: "3a2682cf", 2: "7d7e2d6a", 3: "2f7c35e2", 4: "cff91be2", 5: "9fb70a4e",
          6: "5d0f996f", 7: "eb2336fd", 8: "f1be8133", 9: "3f4d7994"}
MANUAL = json.load(open("/home/claude/pkg/review/manual_fixes.json", encoding="utf-8")) \
    if __import__("os").path.exists("/home/claude/pkg/review/manual_fixes.json") else {}

bkey = lambda tok: tuple(sorted(cuts(tok)[1]))

rows = {}
for b, p in LATEST.items():
    for i, (t, tok, note) in ab.read(f"{A}{p}-urduseg_annotation_batch_{b:02d}.xlsx").items():
        prop, why, flags = ab.propose(tok)
        rows[i] = {"batch": b, "text": " ".join(t.split()), "annotator": tok, "proposed": prop,
                   "why": why, "flags": [f for f in flags]}

# pass 2: duplicates
groups = collections.defaultdict(list)
for i, r in rows.items():
    groups[r["text"]].append(i)
dup_notes = {}
for text, ids in groups.items():
    if len(ids) < 2:
        continue
    if len({bkey(rows[i]["proposed"]) for i in ids}) == 1:
        continue
    clean = [i for i in ids if not rows[i]["flags"]]
    b1 = [i for i in clean if rows[i]["batch"] == 1]
    if b1:
        winner = b1[0]
    elif clean:
        votes = collections.Counter(bkey(rows[i]["proposed"]) for i in clean)
        best = votes.most_common(1)[0][0]
        winner = next(i for i in clean if bkey(rows[i]["proposed"]) == best)
    else:
        winner = None
    for i in ids:
        if winner and i != winner:
            if bkey(rows[i]["proposed"]) != bkey(rows[winner]["proposed"]):
                rows[i]["proposed"] = list(rows[winner]["proposed"])
                rows[i]["why"].append(f"Duplicate of {winner} (batch {rows[winner]['batch']}): made identical")
        elif not winner:
            rows[i]["flags"].append("Duplicate copies differ and none is clearly right: " + ", ".join(ids))

# pass 3: manual overrides
for i, m in MANUAL.items():
    r = rows[i]
    new = [t.strip() for t in m["tokens"].split("|")]
    assert "".join(new).replace(" ", "") == r["text"].replace(" ", ""), i
    r["proposed"], r["why"], r["flags"] = new, r["why"] + [m["why"]], []
    for j in groups[r["text"]]:                      # propagate to duplicates
        if j != i and j not in MANUAL:
            rows[j]["proposed"], rows[j]["flags"] = list(new), []
            rows[j]["why"].append(f"Duplicate of {i}: made identical")

for i, r in rows.items():
    assert "".join(r["proposed"]).replace(" ", "") == r["text"].replace(" ", ""), i
    # remove flags already resolved by a duplicate/manual decision
    _, _, again = ab.propose(r["proposed"])
    r["flags"] = [f for f in r["flags"] if f.startswith("Duplicate copies")] + again if i not in MANUAL else []

json.dump(rows, open("/home/claude/pkg/review/candidates.json", "w", encoding="utf-8"), ensure_ascii=False, indent=0)
need = [(r["batch"], i, r) for i, r in rows.items() if r["flags"]]
with open("/home/claude/pkg/review/needs_decision.txt", "w", encoding="utf-8") as fh:
    for b, i, r in sorted(need):
        fh.write(f"{b} {i} | {'; '.join(r['flags'])}\n    {' | '.join(r['proposed'])}\n")
changed = sum(1 for r in rows.values() if bkey(r["proposed"]) != bkey(r["annotator"]))
print(f"rows {len(rows)}; candidates changed vs annotators: {changed}; still need a decision: {len(need)}")
print(collections.Counter(r["batch"] for r in rows.values() if bkey(r["proposed"]) != bkey(r["annotator"])))
