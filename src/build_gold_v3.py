"""Build the final gold standard (v3) covering the whole corpus.

Sources
  * gold_v2.csv                 471 double-annotated sentences (independent, no suggestions)
  * gold_consistency_verified   annotator-verified updates of 27 of them to the final guideline
  * new_annotations.csv         4,439 single-annotated sentences (suggestion-assisted, then verified)
For the 100 hidden bias-check sentences both exist; the independent double annotation is used as gold
and the new annotation only for the bias check.

Splits
  * dev  = the frozen 100 development sentences (dev_ids.txt)
  * test = every other sentence, with duplicates removed: one copy per distinct comment text, and no
           test comment whose text also occurs in dev (prevents dev/test leakage)

Usage: python build_gold_v3.py DATA_DIR CONSISTENCY_JSON CORPUS_NOISY.csv
Writes DATA_DIR/v3/gold_v3.csv, gold_v3_test_dedup_ids.txt, gold_v3_stats.json
"""
import csv, json, os, sys, unicodedata, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from evaluate import norm  # noqa: E402

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main():
    data, cons_path, noisy_path = sys.argv[1], sys.argv[2], sys.argv[3]
    v2 = {r["id"]: r for r in rd(os.path.join(data, "v2", "gold_v2.csv"))}
    cons = json.load(open(cons_path, encoding="utf-8"))
    new = {r["id"]: r for r in rd(os.path.join(data, "v3", "new_annotations.csv"))}
    noisy = {r["id"]: r["raw"] for r in rd(noisy_path)}
    dev_ids = {ln.strip() for ln in open(os.path.join(data, "v2", "dev_ids.txt"), encoding="utf-8") if ln.strip()}

    gold = {}
    for i, r in v2.items():
        tok = cons.get(i, json.loads(r["tokens"]))
        gold[i] = {"text": r["text"], "tokens": tok, "source": "double-annotated" + (" (revised)" if i in cons else "")}
    for i, r in new.items():
        if i in gold:
            continue                      # bias-check sentence: keep the independent annotation
        gold[i] = {"text": r["text"], "tokens": json.loads(r["tokens"]), "source": f"single-annotated (annotator {r['annotator']})"}

    key = lambda t: "".join(norm(t).split())
    dev_texts = {key(gold[i]["text"]) for i in dev_ids}
    seen, test_dedup, dropped_dup, dropped_leak = set(), [], 0, 0
    for i in sorted(gold):
        if i in dev_ids:
            continue
        k = key(gold[i]["text"])
        if k in dev_texts:
            dropped_leak += 1; continue
        if k in seen:
            dropped_dup += 1; continue
        seen.add(k); test_dedup.append(i)
    out = os.path.join(data, "v3")
    with open(os.path.join(out, "gold_v3.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh); w.writerow(["id", "split", "source", "text", "noisy", "tokens"])
        tset = set(test_dedup)
        for i in sorted(gold):
            split = "dev" if i in dev_ids else ("test" if i in tset else "test_duplicate")
            w.writerow([i, split, gold[i]["source"], gold[i]["text"], noisy.get(i, ""),
                        json.dumps(gold[i]["tokens"], ensure_ascii=False)])
    stats = {"sentences": len(gold), "dev": len(dev_ids), "test_unique": len(test_dedup),
             "test_dropped_duplicates": dropped_dup, "test_dropped_dev_overlap": dropped_leak,
             "sources": collections.Counter(g["source"] for g in gold.values()),
             "tokens": sum(len(g["tokens"]) for g in gold.values())}
    json.dump(stats, open(os.path.join(out, "gold_v3_stats.json"), "w"), indent=1, default=dict)
    print(json.dumps(stats, indent=1, default=dict))


if __name__ == "__main__":
    main()
