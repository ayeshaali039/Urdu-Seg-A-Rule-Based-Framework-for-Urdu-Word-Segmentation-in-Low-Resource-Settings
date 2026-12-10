"""Intrinsic evaluation of Urdu word segmentation against the cleaned gold standard.

Metrics (micro-averaged over all sentences of the chosen split):
  * Boundary P/R/F1 - a boundary is a word-internal cut point (character offset in the
    sentence with all whitespace removed). The sentence end is not counted, so a sentence
    of n tokens has n-1 boundaries. Spaces inside a multi-word token are not boundaries.
  * Token P/R/F1   - a predicted token is correct only if both its start and end match a gold
    token (stricter: one wrong cut costs two tokens).
  * Exact match    - share of sentences segmented exactly like the gold standard.
95% confidence intervals come from a sentence-level bootstrap (B resamples). With --ref, a
paired bootstrap gives a two-sided p-value for the boundary-F1 difference of every system
against the reference system.

Both gold and predicted tokens pass through the same normalisation (NFC, zero-width and
diacritic removal, Arabic->Urdu letter variants) before offsets are computed, so systems are
not penalised for normalising characters. Sentences whose normalised character strings still
differ are reported as alignment failures and scored as all-wrong for that system.

Prediction files: CSV with columns id,tokens where tokens is a JSON list.
Usage:
  python evaluate.py --gold gold_clean.csv --split test \
      --pred Urdu-Seg=pred_urduseg.csv --pred Whitespace=pred_whitespace.csv \
      --ref Whitespace --out results_test.json
"""
import argparse, csv, json, random, re, sys, unicodedata

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
ZW = dict.fromkeys(map(ord, "​‌‍‎‏⁠﻿­ـ"), None)
DIA = re.compile("[ً-ٰٟۖ-ۭ]")
MAP = str.maketrans({"ك": "ک", "ي": "ی", "ى": "ی", "ه": "ہ"})


def norm(s):
    return DIA.sub("", unicodedata.normalize("NFC", s).translate(ZW).translate(MAP))


def cuts(tokens):
    """Return (string, boundary set, span set) for a token list."""
    pieces = ["".join(norm(t).split()) for t in tokens]
    pieces = [p for p in pieces if p]
    b, spans, pos = set(), set(), 0
    for p in pieces:
        spans.add((pos, pos + len(p)))
        pos += len(p)
        b.add(pos)
    b.discard(pos)
    return "".join(pieces), b, spans


def load_gold(path, split):
    out = {}
    with open(path, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if split == "all" or r["split"] == split:
                out[r["id"]] = json.loads(r["tokens"])
    return out


def load_pred(path):
    out = {}
    with open(path, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            out[r["id"]] = json.loads(r["tokens"])
    return out


def per_sentence(gold, pred):
    """Per-sentence counts: (btp, bfp, bfn, ttp, tfp, tfn, exact, aligned)."""
    rows = []
    for sid, g in gold.items():
        gs, gb, gt = cuts(g)
        p = pred.get(sid)
        if p is None:
            rows.append((0, 0, len(gb), 0, 0, len(gt), 0, 0))
            continue
        ps, pb, pt = cuts(p)
        if ps != gs:
            rows.append((0, len(pb), len(gb), 0, len(pt), len(gt), 0, 0))
            continue
        rows.append((len(pb & gb), len(pb - gb), len(gb - pb),
                     len(pt & gt), len(pt - gt), len(gt - pt), int(pb == gb), 1))
    return rows


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def summarise(rows):
    s = [sum(c) for c in zip(*rows)]
    bp, br, bf = prf(s[0], s[1], s[2])
    tp_, tr, tf = prf(s[3], s[4], s[5])
    return {"boundary_TP": s[0], "boundary_FP": s[1], "boundary_FN": s[2],
            "boundary_P": bp, "boundary_R": br, "boundary_F1": bf,
            "token_P": tp_, "token_R": tr, "token_F1": tf,
            "exact_match": s[6] / len(rows), "alignment_failures": len(rows) - s[7],
            "sentences": len(rows)}


def bootstrap(all_rows, B, seed, ref):
    names = list(all_rows)
    n = len(next(iter(all_rows.values())))
    rng = random.Random(seed)
    samples = {k: {"boundary_F1": [], "boundary_P": [], "boundary_R": [], "token_F1": [], "exact_match": []}
               for k in names}
    diffs = {k: [] for k in names}
    for _ in range(B):
        idx = [rng.randrange(n) for _ in range(n)]
        cur = {}
        for k in names:
            m = summarise([all_rows[k][i] for i in idx])
            cur[k] = m
            for key in samples[k]:
                samples[k][key].append(m[key])
        if ref:
            for k in names:
                diffs[k].append(cur[k]["boundary_F1"] - cur[ref]["boundary_F1"])
    ci = {}
    for k in names:
        ci[k] = {}
        for key, v in samples[k].items():
            v = sorted(v)
            ci[k][key] = [v[int(0.025 * B)], v[int(0.975 * B) - 1]]
    pvals = {}
    if ref:
        for k in names:
            if k == ref:
                continue
            d = diffs[k]
            # two-sided p: how often the bootstrap difference crosses zero
            pos = sum(x <= 0 for x in d) / B
            neg = sum(x >= 0 for x in d) / B
            pvals[k] = min(1.0, 2 * min(pos, neg))
    return ci, pvals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", required=True)
    ap.add_argument("--split", default="test", choices=["dev", "test", "all"])
    ap.add_argument("--pred", action="append", required=True, help="Name=path.csv")
    ap.add_argument("--ref", default=None, help="system name to test the others against")
    ap.add_argument("--bootstrap", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    gold = load_gold(a.gold, a.split)
    all_rows, results = {}, {}
    for spec in a.pred:
        name, path = spec.split("=", 1)
        all_rows[name] = per_sentence(gold, load_pred(path))
        results[name] = summarise(all_rows[name])
    if a.bootstrap:
        ci, pv = bootstrap(all_rows, a.bootstrap, a.seed, a.ref)
        for k in results:
            results[k]["ci95"] = ci[k]
            if k in pv:
                results[k][f"p_vs_{a.ref}"] = pv[k]

    hdr = "| System | Boundary P | Boundary R | Boundary F1 (95% CI) | Token F1 | Exact match | FP | FN |"
    print(hdr)
    print("|" + "---|" * 8)
    for k, m in sorted(results.items(), key=lambda kv: -kv[1]["boundary_F1"]):
        ci = m.get("ci95", {}).get("boundary_F1")
        cis = f" ({ci[0]:.4f}–{ci[1]:.4f})" if ci else ""
        print(f"| {k} | {m['boundary_P']:.4f} | {m['boundary_R']:.4f} | {m['boundary_F1']:.4f}{cis} | "
              f"{m['token_F1']:.4f} | {m['exact_match']:.4f} | {m['boundary_FP']} | {m['boundary_FN']} |")
    if a.ref:
        for k, m in results.items():
            if f"p_vs_{a.ref}" in m:
                print(f"paired bootstrap, boundary F1 {k} vs {a.ref}: p = {m[f'p_vs_{a.ref}']:.4f}")
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump({"split": a.split, "gold": a.gold, "results": results}, fh, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
