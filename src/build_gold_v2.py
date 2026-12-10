"""Build the double-annotated gold standard (v2) and inter-annotator agreement statistics.

Inputs : annotator_1.csv, annotator_2.csv  (id, raw, tokens with '|' separators)
         preprocessed.csv, noisy_raw.csv    (id, preprocessed) / (id, raw)
Outputs: gold_v2.csv            id, split, text (clean), noisy (synthetic-noise version), tokens (JSON)
         adjudication.csv       sentences where the annotators disagree (for human adjudication)
         adjudicated.csv        OPTIONAL input: id, tokens  ('|' separated) - once filled in, these
                                sentences are added to the gold standard
         agreement.json         Cohen's kappa over all inter-character gaps and over "decision"
                                gaps (gaps where either annotator or the raw spacing places a cut)

Usage: python build_gold_v2.py A1.csv A2.csv PRE.csv NOISY.csv OUT_DIR [--dev 100] [--seed 13]
"""
import argparse, csv, json, os, random, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from evaluate import norm  # same character normalisation the evaluation uses  # noqa: E402

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def rd(path):
    if path.lower().endswith(".xlsx"):            # filled-in adjudication workbook
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True).worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [str(h) for h in next(it)]
        return [{k: ("" if v is None else str(v)) for k, v in zip(head, r)} for r in it if any(r)]
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def toks(cell):
    return [" ".join(t.split()) for t in cell.split("|") if t.strip()]


def gaps(tokens):
    tokens = [norm(t) for t in tokens]
    s = "".join("".join(t.split()) for t in tokens)
    b, p = set(), 0
    for t in tokens:
        p += len("".join(t.split()))
        b.add(p)
    b.discard(p)
    return s, b


def kappa(pairs):
    n = len(pairs)
    if not n:
        return None, None
    po = sum(u == v for u, v in pairs) / n
    p1 = sum(u for u, _ in pairs) / n
    p2 = sum(v for _, v in pairs) / n
    pe = p1 * p2 + (1 - p1) * (1 - p2)
    return po, (po - pe) / (1 - pe) if pe < 1 else 1.0


def main():
    ap = argparse.ArgumentParser()
    for x in ("a1", "a2", "pre", "noisy", "out"):
        ap.add_argument(x)
    ap.add_argument("--dev", type=int, default=100)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--adjudicated", default=None)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    A1, A2 = rd(a.a1), rd(a.a2)
    pre = {r["id"]: r["preprocessed"] for r in rd(a.pre)}
    noisy = {r["id"]: r["raw"] for r in rd(a.noisy)}
    assert [r["id"] for r in A1] == [r["id"] for r in A2], "annotator files must list the same ids in order"

    adjud = {}
    if a.adjudicated and not os.path.exists(a.adjudicated):
        alt = os.path.splitext(a.adjudicated)[0] + ".xlsx"
        a.adjudicated = alt if os.path.exists(alt) else a.adjudicated
    if a.adjudicated and os.path.exists(a.adjudicated):
        adjud = {r["id"]: toks(r["tokens"]) for r in rd(a.adjudicated) if r.get("tokens", "").strip()}

    all_pairs, dec_pairs = [], []
    gold, disagree, problems = [], [], []
    for x, y in zip(A1, A2):
        sid = x["id"]
        t1, t2 = toks(x["tokens"]), toks(y["tokens"])
        text = pre.get(sid)
        s1, b1 = gaps(t1)
        s2, b2 = gaps(t2)
        if text is None or s1 != s2 or s1 != "".join(norm(text).split()):
            problems.append({"id": sid, "reason": "annotation characters do not match preprocessed text"
                             if text is not None else "id not in preprocessed file",
                             "a1": " | ".join(t1), "a2": " | ".join(t2), "text": text or ""})
            if sid not in adjud:
                continue
        else:
            _, bw = gaps(text.split())
            for g in range(1, len(s1)):
                pair = (g in b1, g in b2)
                all_pairs.append(pair)
                if g in b1 or g in b2 or g in bw:
                    dec_pairs.append(pair)
        if sid in adjud:
            final = adjud[sid]
        elif t1 == t2:
            final = t1
        else:
            disagree.append({"id": sid, "text": text, "annotator_1": " | ".join(t1),
                             "annotator_2": " | ".join(t2), "tokens": ""})
            continue
        gold.append({"id": sid, "text": text, "noisy": noisy.get(sid, ""), "tokens": final})

    # The dev set is frozen in dev_ids.txt once created, so adding adjudicated sentences later can
    # never move a sentence the rules were developed on into the test set.
    dev_file = os.path.join(a.out, "dev_ids.txt")
    if os.path.exists(dev_file):
        dev = {ln.strip() for ln in open(dev_file, encoding="utf-8") if ln.strip()}
    else:
        rng = random.Random(a.seed)
        ids = sorted(r["id"] for r in gold)
        rng.shuffle(ids)
        dev = set(ids[: a.dev])
        with open(dev_file, "w", encoding="utf-8") as fh:
            fh.write("\n".join(sorted(dev)) + "\n")
    with open(os.path.join(a.out, "gold_v2.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "split", "text", "noisy", "tokens"])
        for r in sorted(gold, key=lambda r: r["id"]):
            w.writerow([r["id"], "dev" if r["id"] in dev else "test", r["text"], r["noisy"],
                        json.dumps(r["tokens"], ensure_ascii=False)])
    with open(os.path.join(a.out, "adjudication.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, ["id", "text", "annotator_1", "annotator_2", "tokens"])
        w.writeheader(); w.writerows(disagree)
    with open(os.path.join(a.out, "annotation_problems.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, ["id", "reason", "text", "a1", "a2"])
        w.writeheader(); w.writerows(problems)

    po_all, k_all = kappa(all_pairs)
    po_dec, k_dec = kappa(dec_pairs)
    same = sum(toks(x["tokens"]) == toks(y["tokens"]) for x, y in zip(A1, A2))
    stats = {"annotated_sentences": len(A1), "identical_annotations": same,
             "character_mismatch_or_missing": len(problems),
             "disagreements_pending_adjudication": len(disagree), "adjudicated": len(adjud),
             "gold_sentences": len(gold), "dev": len(dev), "test": len(gold) - len(dev),
             "gold_tokens": sum(len(r["tokens"]) for r in gold),
             "gaps_all": len(all_pairs), "observed_agreement_all": po_all, "kappa_all": k_all,
             "gaps_decision": len(dec_pairs), "observed_agreement_decision": po_dec, "kappa_decision": k_dec,
             "seed": a.seed}
    with open(os.path.join(a.out, "agreement.json"), "w", encoding="utf-8") as fh:
        json.dump(stats, fh, indent=2)
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
