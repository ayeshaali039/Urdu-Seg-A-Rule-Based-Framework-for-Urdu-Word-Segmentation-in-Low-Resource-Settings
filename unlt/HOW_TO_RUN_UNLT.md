# Running UNLT on the Urdu-Seg benchmark

UNLT (Shafi et al., *Natural Language Engineering* 29, 2023) is a Java toolkit:
https://github.com/UCREL/UNLT. We do not redistribute UNLT; this folder contains only what is
needed to run it on the benchmark:

| File | Purpose |
|---|---|
| `UNLTBatch.java` | Batch driver: tokenizes a file with one comment per line (UNLT's own `Main.java` tokenizes one hard-coded sentence). UNLT itself is not changed. |
| `build_unlt_jar.sh` | Builds `unlt_batch.jar` from UNLT's source, the driver and UNLT's released resources. |

## Setup used in the paper

* **Resources.** The UNLT code on GitHub ships with small placeholder resources (a 305-entry
  morpheme list and nearly empty n-gram files). We used the full resources released with the toolkit
  in `Resources/UNLT-WT/`: the morpheme dictionary (12,478 entries), the multi-word dictionary and the
  1-, 2- and 3-gram training data. `build_unlt_jar.sh` places them where UNLT loads them from.
* **Nine single-letter morphemes left out.** UNLT's loader (`Dictionary.loadMorphemsDictionary`)
  cannot read entries shorter than two characters, so the 9 single-letter entries of the released
  morpheme dictionary are skipped. All other entries are unchanged.
* **Driver behaviour.** Output is one line per comment, tokens separated by TAB (multi-word tokens
  contain spaces). Halves of emoji that UNLT splits with `charAt()` are removed (they cannot be
  written as UTF-8); `src/run_unlt.py` restores them. A comment that takes longer than 60 s or raises
  an error falls back to whitespace tokens and is logged (in the paper's run: 0 errors, 0 time-outs).
  An interrupted run resumes where it stopped.
* **Scoring.** UNLT appends a full stop to sentences that lack one, deletes punctuation and emoji,
  and occasionally drops words (251 of 4810 clean and 422 of 4810 noisy comments).
  `src/run_unlt.py import` maps UNLT's token boundaries back onto the original characters: added
  characters are removed, deleted symbols are restored as separate tokens and dropped words are
  restored with their original spacing. Counts are written to `results/unlt/unlt_import_stats.json`.

## Steps

1. **Java 8 or newer.** With conda: `conda install -c conda-forge openjdk=17`.
2. **Build the jar** (Linux, macOS or WSL; the resource file names contain backslashes, which
   Windows file systems cannot hold):
   ```
   git clone https://github.com/UCREL/UNLT /tmp/UNLT
   bash unlt/build_unlt_jar.sh /tmp/UNLT /tmp/unlt_build
   cp /tmp/unlt_build/unlt_batch.jar unlt/
   ```
3. **Run** (from the repository folder; on Windows use `\` in the paths):
   ```
   python src/run_unlt.py export data results/unlt
   java -Xmx3g -Dfile.encoding=UTF-8 -jar unlt/unlt_batch.jar results/unlt/unlt_in_clean.txt results/unlt/unlt_out_clean.txt
   java -Xmx3g -Dfile.encoding=UTF-8 -jar unlt/unlt_batch.jar results/unlt/unlt_in_noisy.txt results/unlt/unlt_out_noisy.txt
   python src/run_unlt.py import data results/unlt
   python src/evaluate_new.py
   ```
   Or run `notebook/run_unlt_and_score.ipynb`. UNLT needs about 4 minutes per corpus on a laptop.

UNLT's raw output for the paper is included in `results/unlt/unlt_out_clean.txt` and
`results/unlt/unlt_out_noisy.txt`, so the scores can be checked without running UNLT.
