"""Reproduce every number in the paper's results tables from the files in this repository.

    python reproduce.py            # Urdu-Seg/whitespace/ablation predictions + all metrics (a few minutes)
    python reproduce.py --quick    # skip the bootstrap (no confidence intervals or p-values, much faster)

Step 1 re-runs Urdu-Seg, the whitespace baseline and the six ablations on both corpora and checks
that the output is identical to the prediction files shipped in results/.
Step 2 scores all systems on the three test sets and writes results/final/*.json.
The toolkit baselines (spaCy, NLTK, Stanza, Indic NLP) and the CRF are scored from their shipped
prediction files; to regenerate those, run notebook/run_baselines.ipynb and notebook/run_crf.ipynb.
"""
import argparse, filecmp, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
PY = sys.executable
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
CORPUS = {"clean": "data/inputs/preprocessed_5000.csv", "noisy": "data/inputs/noisy_raw_5000.csv"}
RULES = ["repair_broken", "split_fused", "split_omission", "mwe", "separate", "normalize"]
TOOLKITS = ["spaCy", "NLTK-word", "NLTK-wordpunct", "Stanza", "IndicNLP"]


def run(cmd):
    r = subprocess.run([PY] + cmd, env=ENV, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    return r.stdout


def regenerate_predictions():
    print("1) Re-running Urdu-Seg, whitespace and ablations ...")
    tmp = tempfile.mkdtemp()
    bad = []
    for v, corpus in CORPUS.items():
        out = os.path.join(tmp, v)
        run(["src/predict.py", "run", corpus, out, "--name", "urduseg", "--whitespace"])
        for r in RULES:
            run(["src/predict.py", "run", corpus, out, "--name", "no_" + r, "--disable", r])
        for f in sorted(os.listdir(out)):
            if not filecmp.cmp(os.path.join(out, f), os.path.join("results", v, f), shallow=False):
                bad.append(f"{v}/{f}")
    shutil.rmtree(tmp)
    print("   identical to the shipped predictions" if not bad else f"   DIFFERENT: {bad}")


def evaluate(gold, out, preds, ref, quick):
    cmd = ["src/evaluate.py", "--gold", gold, "--split", "test", "--out", out]
    if ref:
        cmd += ["--ref", ref]
    if quick:
        cmd += ["--bootstrap", "0"]
    for name, path in preds:
        cmd += ["--pred", f"{name}={path}"]
    return run(cmd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--skip-predict", action="store_true")
    a = ap.parse_args()
    if not a.skip_predict:
        regenerate_predictions()
    os.makedirs("results/final", exist_ok=True)
    sets = {"clean_v2dedup_revised": ("clean", "data/v3/v2dedup_revised.csv"),     # Table 4 (independent set)
            "clean_v2dedup_original": ("clean", "data/v3/v2dedup_original.csv"),   # independent set, original annotation
            "clean_gold_v3": ("clean", "data/v3/gold_v3.csv"),                     # Table 5 (full clean test set)
            "noisy_gold_v3": ("noisy", "data/v3/gold_v3_noisy.csv")}               # Table 6 (original noisy comments)
    crf_names = {"clean_v2dedup_revised": "independent", "clean_v2dedup_original": "independent_original",
                 "clean_gold_v3": "full_clean", "noisy_gold_v3": "full_noisy"}
    print("2) Scoring ...")
    for key, (v, gold) in sets.items():
        base = [("Urdu-Seg", f"results/{v}/pred_urduseg.csv"), ("Whitespace", f"results/{v}/pred_whitespace.csv")]
        tk = [(t, f"results/{v}/baseline_{t}.csv") for t in TOOLKITS if os.path.exists(f"results/{v}/baseline_{t}.csv")]
        print(f"\n== {key}: Urdu-Seg vs. toolkits"); print(evaluate(gold, f"results/final/metrics_{key}.json", base + tk, "Whitespace", a.quick))
        crf = [("CRF", f"results/crf/pred_crf_{v}.csv")]
        print(f"== {key}: Urdu-Seg vs. CRF (Table 11)")
        print(evaluate(gold, f"results/final/metrics_crf_{crf_names[key]}.json", base + crf, "CRF", a.quick))
    for v, gold in (("clean", "data/v3/gold_v3.csv"), ("noisy", "data/v3/gold_v3_noisy.csv")):
        abl = [("Urdu-Seg", f"results/{v}/pred_urduseg.csv"), ("Whitespace", f"results/{v}/pred_whitespace.csv")]
        abl += [("no_" + r, f"results/{v}/pred_no_{r}.csv") for r in RULES]
        print(f"== ablation ({v}, Table 7)")
        print(evaluate(gold, f"results/final/metrics_ablation_{v}.json", abl, None, True))


if __name__ == "__main__":
    main()
