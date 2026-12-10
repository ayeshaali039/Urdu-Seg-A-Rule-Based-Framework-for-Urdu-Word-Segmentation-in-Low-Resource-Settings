"""Run Urdu-Seg (and the whitespace baseline) over input_all.csv and write prediction CSVs.

Usage:
  python predict.py build-lexicon data/input_all.csv src/resources/lexicon.tsv
  python predict.py run data/input_all.csv results/ [--disable rule1,rule2] [--name Urdu-Seg]
"""
import argparse, csv, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from urduseg import Lexicon, UrduSeg, UrduSegConfig  # noqa: E402


def read_input(path):
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    col = "text" if "text" in rows[0] else ("preprocessed" if "preprocessed" in rows[0] else "raw")
    return [(r["id"], r[col]) for r in rows]


def write_pred(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "tokens"])
        for sid, toks in rows:
            w.writerow([sid, json.dumps(toks, ensure_ascii=False)])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-lexicon"); b.add_argument("input"); b.add_argument("out")
    r = sub.add_parser("run"); r.add_argument("input"); r.add_argument("outdir")
    r.add_argument("--lexicon", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                     "resources", "lexicon.tsv"))
    r.add_argument("--disable", default="", help="comma list of config flags to switch off")
    r.add_argument("--name", default="urduseg")
    r.add_argument("--whitespace", action="store_true", help="also write the whitespace baseline")
    a = ap.parse_args()

    if a.cmd == "build-lexicon":
        rows = read_input(a.input)
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        lex = Lexicon.from_texts(t for _, t in rows)
        lex.save(a.out)
        print(f"lexicon: {len(lex.freq)} types, {sum(lex.freq.values())} tokens -> {a.out}")
        return

    rows = read_input(a.input)
    cfg = UrduSegConfig(**{f: False for f in a.disable.split(",") if f})
    seg = UrduSeg(Lexicon.load(a.lexicon), cfg)
    os.makedirs(a.outdir, exist_ok=True)
    write_pred(os.path.join(a.outdir, f"pred_{a.name}.csv"), [(i, seg.tokenize(t)) for i, t in rows])
    if a.whitespace:
        write_pred(os.path.join(a.outdir, "pred_whitespace.csv"), [(i, t.split()) for i, t in rows])


if __name__ == "__main__":
    main()
