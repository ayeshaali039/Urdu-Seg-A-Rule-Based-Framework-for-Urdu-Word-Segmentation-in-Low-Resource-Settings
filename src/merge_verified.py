"""Merge annotator-verified corrections into the final single-annotated set (data/v3/new_annotations.csv)."""
import csv, json, sys, collections
sys.path.insert(0, "/home/claude/pkg/urduseg/src")
from evaluate import cuts
from openpyxl import load_workbook
A = "/mnt/user-data/attachments/8e9ce38c-4eb8-500d-b729-384428fde79c/"
VER = {1: A + "f55bd55a-verify_annotator_1_batches_01-05.xlsx", 2: A + "2f399d21-verify_annotator_2_batches_06-09.xlsx"}
rows = json.load(open("/home/claude/pkg/review/candidates.json", encoding="utf-8"))
sp = lambda s: [" ".join(t.split()) for t in str(s or "").split("|") if t.strip()]
bkey = lambda t: tuple(sorted(cuts(t)[1]))

final, source = {}, {}
for i, r in rows.items():
    final[i], source[i] = r["annotator"], "annotator"
human_edit = set()
for ann, p in VER.items():
    for r in load_workbook(p, read_only=True)["Verify"].iter_rows(min_row=2, values_only=True):
        if not r[1]:
            continue
        i, tok, verdict = r[1], sp(r[4]), str(r[6] or "").strip().lower()
        assert verdict in ("ok", "edited"), (i, verdict)
        assert "".join(tok).replace(" ", "") == rows[i]["text"].replace(" ", ""), i
        final[i] = tok
        source[i] = "proposal verified by annotator" if bkey(tok) == bkey(rows[i]["proposed"]) else "edited by annotator"
        if source[i] == "edited by annotator":
            human_edit.add(i)

# an annotator's explicit edit wins for every copy of the same comment
groups = collections.defaultdict(list)
for i, r in rows.items():
    groups[r["text"]].append(i)
propagated = []
for text, ids in groups.items():
    edits = [i for i in ids if i in human_edit]
    if edits and len(ids) > 1:
        for j in ids:
            if j not in human_edit and bkey(final[j]) != bkey(final[edits[0]]):
                final[j], source[j] = list(final[edits[0]]), f"duplicate of annotator edit {edits[0]}"
                propagated.append(j)
# the same annotator decision applied to the same fused form elsewhere (s001036: بھروگے)
for i in list(final):
    if "بھروگے" in final[i]:
        k = final[i].index("بھروگے"); final[i] = final[i][:k] + ["بھرو", "گے"] + final[i][k + 1:]
        source[i] = "rule 5 decision of annotator (s001036) applied"; propagated.append(i)

incons = [t for t, ids in groups.items() if len(ids) > 1 and len({bkey(final[i]) for i in ids}) > 1]
with open("/home/claude/pkg/urduseg/data/v3/new_annotations.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.writer(fh); w.writerow(["id", "batch", "annotator", "text", "tokens", "source"])
    for i in sorted(final):
        b = rows[i]["batch"]
        w.writerow([i, b, 1 if b <= 5 else 2, rows[i]["text"], json.dumps(final[i], ensure_ascii=False), source[i]])
print("rows", len(final), collections.Counter(source.values()))
print("propagated:", propagated, "| duplicate groups still inconsistent:", len(incons))
