"""Urdu-Seg with the optional pronoun + postposition rule switched on (split_clitic=True).

The evaluated configuration keeps this rule off because the rules were frozen on the development
annotations before the guideline revision (paper, Sections IV and VII). This script produces the
post-hoc variant with the rule on, for both corpora:
    python src/run_pronoun_rule.py data results
-> results/clean/pred_urduseg_pronoun.csv, results/noisy/pred_urduseg_pronoun.csv
"""
import csv, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from urduseg import Lexicon, UrduSeg, UrduSegConfig  # noqa: E402

def read_input(path):
    """Same as read_input() in predict.py."""
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    col = "text" if "text" in rows[0] else ("preprocessed" if "preprocessed" in rows[0] else "raw")
    return [(r["id"], r[col]) for r in rows]


def write_pred(path, rows):
    """Same as write_pred() in predict.py."""
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "tokens"])
        for sid, toks in rows:
            w.writerow([sid, json.dumps(toks, ensure_ascii=False)])


LEX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "lexicon.tsv")


def main():
    data, results = sys.argv[1], sys.argv[2]
    seg = UrduSeg(Lexicon.load(LEX), UrduSegConfig(split_clitic=True))
    for v, rel in (("clean", "preprocessed_5000.csv"), ("noisy", "noisy_raw_5000.csv")):
        rows = read_input(os.path.join(data, "inputs", rel))
        os.makedirs(os.path.join(results, v), exist_ok=True)
        out = os.path.join(results, v, "pred_urduseg_pronoun.csv")
        write_pred(out, [(i, seg.tokenize(t)) for i, t in rows])
        print(f"{v}: {len(rows)} comments -> {out}")


if __name__ == "__main__":
    main()
