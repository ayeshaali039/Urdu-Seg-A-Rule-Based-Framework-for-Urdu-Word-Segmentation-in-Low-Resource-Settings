"""Score the new systems (BiLSTM-CRF, UNLT, Urdu-Seg with the pronoun rule) next to Urdu-Seg,
the CRF and whitespace splitting on the paper's four test sets, with bootstrap CIs and paired
p-values against Urdu-Seg. Systems whose prediction file is missing are skipped.

    python src/evaluate_new.py            (from the repository folder)
Writes results/final/metrics_new_*.json and results/final/new_results_summary.txt
(send the summary file back for the paper).
"""
import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
SETS = [("independent_revised (Table IV)", "clean", "data/v3/v2dedup_revised.csv"),
        ("independent_original", "clean", "data/v3/v2dedup_original.csv"),
        ("full_clean (Table V)", "clean", "data/v3/gold_v3.csv"),
        ("full_noisy (Table VI)", "noisy", "data/v3/gold_v3_noisy.csv")]


def systems(v):
    return [("Urdu-Seg", f"results/{v}/pred_urduseg.csv"),
            ("Urdu-Seg+pronoun", f"results/{v}/pred_urduseg_pronoun.csv"),
            ("CRF", f"results/crf/pred_crf_{v}.csv"),
            ("BiLSTM-CRF", f"results/bilstm/pred_bilstm_{v}.csv"),
            ("UNLT", f"results/unlt/pred_unlt_{v}.csv"),
            ("Whitespace", f"results/{v}/pred_whitespace.csv")]


def main():
    os.makedirs("results/final", exist_ok=True)
    report = []
    for name, v, gold in SETS:
        preds = [(n, p) for n, p in systems(v) if os.path.exists(p)]
        missing = [n for n, p in systems(v) if not os.path.exists(p)]
        tag = name.split(" ")[0]
        cmd = [sys.executable, "src/evaluate.py", "--gold", gold, "--split", "test", "--ref", "Urdu-Seg",
               "--out", f"results/final/metrics_new_{tag}.json"]
        for n, p in preds:
            cmd += ["--pred", f"{n}={p}"]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=ENV)
        block = f"== {name}\n" + (f"(no prediction file for: {', '.join(missing)})\n" if missing else "") + r.stdout + r.stderr
        print(block)
        report.append(block)
    with open("results/final/new_results_summary.txt", "w", encoding="utf-8") as fh:
        fh.write("\n".join(report))
    print("written: results/final/new_results_summary.txt")


if __name__ == "__main__":
    main()
