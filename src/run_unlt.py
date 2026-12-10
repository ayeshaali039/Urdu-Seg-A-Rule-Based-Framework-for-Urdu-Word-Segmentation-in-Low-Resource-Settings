"""Run the UNLT word tokenizer (Shafi et al., 2023; https://github.com/UCREL/UNLT) on the benchmark.

UNLT is a Java program, so this script works in three steps around it:

  1) export: write every comment, one per line, to a plain UTF-8 text file
       python src/run_unlt.py export data results/unlt
     -> results/unlt/unlt_in_clean.txt, unlt_in_noisy.txt (+ *_ids.txt with the matching ids)

  2) run UNLT with the batch driver unlt/UNLTBatch.java (see unlt/HOW_TO_RUN_UNLT.md):
       java -cp "build;lib/*" UNLTBatch <...>/unlt_in_clean.txt <...>/unlt_out_clean.txt
       java -cp "build;lib/*" UNLTBatch <...>/unlt_in_noisy.txt <...>/unlt_out_noisy.txt
     Output: one line per comment, tokens separated by TAB.

  3) import: turn UNLT's output into prediction files that src/evaluate.py can score
       python src/run_unlt.py import data results/unlt
     -> results/unlt/pred_unlt_clean.csv, pred_unlt_noisy.csv, unlt_import_stats.json

UNLT appends a full stop (U+06D4) to every sentence that lacks one, and it deletes punctuation and
emoji. Neither is a segmentation decision, so the import step projects UNLT's token boundaries back
onto the original characters of the comment: characters UNLT added are dropped, and characters it
removed are restored as separate tokens (so UNLT is not penalised for them). On some inputs UNLT
also drops whole words; these are restored and split at the original spaces, i.e. UNLT receives
whitespace segmentation for them. unlt_import_stats.json counts how often each case occurs. The numbers of added and
removed characters are written to unlt_import_stats.json and should be reported.
"""
import argparse, csv, difflib, json, os, sys, unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from evaluate import norm  # noqa: E402
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def read_input(path):
    """Same as read_input() in predict.py."""
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    col = "text" if "text" in rows[0] else ("preprocessed" if "preprocessed" in rows[0] else "raw")
    return [(r["id"], r[col]) for r in rows]

CORPUS = {"clean": os.path.join("inputs", "preprocessed_5000.csv"),
          "noisy": os.path.join("inputs", "noisy_raw_5000.csv")}


def export(data_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    for v, rel in CORPUS.items():
        rows = read_input(os.path.join(data_dir, rel))
        with open(os.path.join(out_dir, f"unlt_in_{v}.txt"), "w", encoding="utf-8", newline="\n") as fh:
            for _, text in rows:
                fh.write(" ".join(text.split()) + "\n")      # one comment per line, no inner newlines
        with open(os.path.join(out_dir, f"unlt_in_{v}_ids.txt"), "w", encoding="utf-8", newline="\n") as fh:
            for sid, _ in rows:
                fh.write(sid + "\n")
        print(f"{v}: wrote {len(rows)} comments to {out_dir}/unlt_in_{v}.txt")


ADDED_BY_UNLT = set("\u06d4\u06f0")     # full stop and chunk marker that UNLT inserts


def _align(hyp, src):
    """Character alignment of the tokenizer output (hyp) with the original characters (src).
    Fast path (linear): walk both strings, skipping characters UNLT adds (full stop, chunk marker)
    in hyp and non-letter characters it deletes (punctuation, emoji) in src. If that does not
    consume both strings, fall back to difflib (only for the rare comments where UNLT dropped words)."""
    pos, covered = [None] * len(hyp), [False] * len(src)
    i = j = 0
    while i < len(hyp) and j < len(src):
        if hyp[i] == src[j]:
            pos[i] = j; covered[j] = True; i += 1; j += 1
        elif hyp[i] in ADDED_BY_UNLT:
            i += 1
        elif not unicodedata.category(src[j]).startswith(("L", "N", "M")):
            j += 1
        else:
            break
    rest_ok = all(c in ADDED_BY_UNLT for c in hyp[i:]) and \
        all(not unicodedata.category(c).startswith(("L", "N", "M")) for c in src[j:])
    if (i == len(hyp) or rest_ok) and (j == len(src) or rest_ok):
        return pos, covered
    pos, covered = [None] * len(hyp), [False] * len(src)
    for a, b, size in difflib.SequenceMatcher(None, hyp, src, autojunk=False).get_matching_blocks():
        for k in range(size):
            pos[a + k] = b + k
            covered[b + k] = True
    return pos, covered


def project(tokens, text):
    """Map the token boundaries of `tokens` onto the characters of `text`.

    Characters the tokenizer added (e.g. the full stop UNLT appends) are dropped. Characters it
    removed (e.g. punctuation and emoji, which UNLT deletes) are restored as separate tokens, so
    that UNLT is not penalised for joining them to a neighbouring word. Spaces inside a token are
    kept as in the original text.
    Returns (tokens, number of added characters, number of removed characters)."""
    ntext = norm(text)
    src = "".join(ntext.split())
    pieces = [p for p in ("".join(norm(t).split()) for t in tokens) if p]
    hyp = "".join(pieces)
    if not src:
        return [], len(hyp), 0
    starts, k = [], 0
    for p in pieces:
        starts.append(k)
        k += len(p)
    pos, covered = _align(hyp, src)
    matched = sum(covered)
    project.removed_letters = sum(1 for i, c in enumerate(src) if not covered[i] and unicodedata.category(c).startswith("L"))
    cuts = set()
    for s0 in starts[1:]:
        j = s0
        while j < len(hyp) and pos[j] is None:      # token starts with an added character
            j += 1
        if j < len(hyp):
            cuts.add(pos[j])
    for i in range(len(src)):                      # removed characters become their own tokens
        if not covered[i] and (i == 0 or covered[i - 1]):
            cuts.add(i)
        if not covered[i] and (i + 1 == len(src) or covered[i + 1]):
            cuts.add(i + 1)
    cuts = {c for c in cuts if 0 < c < len(src)}
    out, cur, idx, after_space = [], "", 0, False
    for ch in ntext:
        if ch.isspace():
            if cur:
                cur += " "
            after_space = True
            continue
        # a typed space next to removed characters also separates them (e.g. "!! 😀")
        space_cut = after_space and idx > 0 and (not covered[idx - 1] or not covered[idx])
        after_space = False
        if (idx in cuts or space_cut) and cur.strip():
            out.append(cur.strip())
            cur = ""
        cur += ch
        idx += 1
    if cur.strip():
        out.append(cur.strip())
    return out, len(hyp) - matched, len(src) - matched


def import_(data_dir, out_dir, sep):
    stats = {}
    for v, rel in CORPUS.items():
        out_path = os.path.join(out_dir, f"unlt_out_{v}.txt")
        if not os.path.exists(out_path):
            print(f"{v}: {out_path} not found, skipped")
            continue
        texts = dict(read_input(os.path.join(data_dir, rel)))
        ids = [ln.rstrip("\n") for ln in open(os.path.join(out_dir, f"unlt_in_{v}_ids.txt"), encoding="utf-8")]
        lines = [ln.rstrip("\r\n") for ln in open(out_path, encoding="utf-8-sig")]
        while len(lines) > len(ids) and not lines[-1].strip():
            lines.pop()
        if len(lines) != len(ids):
            print(f"{v}: ERROR - UNLT output has {len(lines)} lines but the input had {len(ids)}; "
                  "the lines must correspond one to one. Skipped; please send this message back.")
            stats[v] = {"error": f"{len(lines)} output lines for {len(ids)} input lines"}
            continue
        added = removed = changed = letters = dropped_text = 0
        with open(os.path.join(out_dir, f"pred_unlt_{v}.csv"), "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "tokens"])
            for n, (sid, ln) in enumerate(zip(ids, lines), 1):
                if n % 500 == 0:
                    print(f"{v}: {n} / {len(ids)} comments", flush=True)
                raw = [t for t in (ln.split(sep) if sep else ln.split()) if t.strip()]
                toks, a, r = project(raw, texts[sid])
                added += a; removed += r; changed += int(a > 0 or r > 0)
                letters += project.removed_letters; dropped_text += int(project.removed_letters > 0)
                w.writerow([sid, json.dumps(toks, ensure_ascii=False)])
        log_path = out_path + ".log"
        log = [ln.split("\t") for ln in open(log_path, encoding="utf-8")] if os.path.exists(log_path) else []
        stats[v] = {"unlt_timeouts_whitespace_fallback": sum(1 for x in log if x[0] == "timeout"),
                    "unlt_errors_whitespace_fallback": sum(1 for x in log if x[0] == "error"),
                    "comments": len(ids), "chars_added_by_unlt_dropped": added,
                    "chars_removed_by_unlt_restored": removed, "comments_with_changed_characters": changed,
                    "letters_removed_by_unlt_restored": letters,
                    "comments_where_unlt_dropped_words": dropped_text}
        print(f"{v}: wrote {out_dir}/pred_unlt_{v}.csv  {json.dumps(stats[v])}")
    json.dump(stats, open(os.path.join(out_dir, "unlt_import_stats.json"), "w", encoding="utf-8"), indent=1)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export"); e.add_argument("data"); e.add_argument("out")
    i = sub.add_parser("import"); i.add_argument("data"); i.add_argument("out")
    i.add_argument("--sep", default="\t", help="token separator in UNLT's output (default: TAB, as written by UNLTBatch)")
    a = ap.parse_args()
    export(a.data, a.out) if a.cmd == "export" else import_(a.data, a.out, a.sep)


if __name__ == "__main__":
    main()
