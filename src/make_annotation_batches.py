"""Create pre-filled Excel annotation batches for the sentences not yet in the gold standard.

Contents of each batch (rows shuffled with a fixed seed):
  * every corpus sentence that was not double-annotated;
  * the sentences whose earlier annotation was incomplete (annotation_problems.csv), re-annotated in full;
  * a hidden bias-check subset: N sentences that already have a gold annotation (made without
    suggestions). Comparing the new, suggestion-assisted annotation of these with the gold shows
    whether the pre-filled suggestions influenced the annotator. They are NOT marked in the sheets;
    the key is written to bias_check_key.csv, which must not be given to annotators.

The suggestion is Urdu-Seg's output, mapped back onto the ORIGINAL characters of the sentence (the
tokenizer normalises letters internally; annotators must see and keep the text exactly as written).

Usage: python make_annotation_batches.py CORPUS.csv GOLD_DIR OUT_DIR [--batch 500] [--bias 100] [--seed 29]
"""
import argparse, csv, os, random, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from urduseg import load_default  # noqa: E402
from evaluate import norm  # noqa: E402

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation  # noqa: F401  (kept for easy extension)

FONT = "Arial"
GREY = PatternFill("solid", fgColor="EFEFEF")
YELLOW = PatternFill("solid", fgColor="FFF4C2")
HEAD = PatternFill("solid", fgColor="DDE7F3")
RED = PatternFill("solid", fgColor="F4B6B6")

# (rule, explanation, [(as written in the text, how to annotate it), ...])
GUIDELINE = [
    ("Your task", "Column E already contains a suggested segmentation. Correct it so that every token follows the "
     "rules below. Separate tokens with  |  . Write a multi-word unit (rule 7) with a normal space inside it.", []),
    ("Never change letters", "Do not correct spelling, add or delete letters. Column F must show TRUE. If it shows "
     "FALSE (red), a letter was added, removed or changed by mistake.", []),
    ("1. Default", "Each word written between spaces is one token.", [("میں نے فلم دیکھی", "میں | نے | فلم | دیکھی")]),
    ("2. Broken word", "A word broken by a stray space is joined.",
     [("الل ہ", "اللہ"), ("بچ ی", "بچی"), ("ت م", "تم")]),
    ("3. Letter-by-letter spelling", "Letters spelled out with spaces are joined into the intended word(s).",
     [("ص ل ی الل ہ ع ل ی ہ و س ل م", "صلی اللہ علیہ و سلم")]),
    ("4. Missing space", "Two words written together by mistake are split.",
     [("ہےان", "ہے | ان"), ("پکچراپلوڈ", "پکچر | اپلوڈ")]),
    ("5. Verb + helper verb", "A verb written together with a helper or auxiliary verb is split.",
     [("ہوگا", "ہو | گا"), ("کردیا", "کر | دیا"), ("کرلیں", "کر | لیں"), ("دوںگی", "دوں | گی")]),
    ("6. Pronoun + postposition", "Split when written together.",
     [("آپکو", "آپ | کو"), ("اسکا", "اس | کا"), ("انکے", "ان | کے"), ("جنکو", "جن | کو")]),
    ("7. Multi-word units", "Keep as ONE token with a normal space inside: person names, place names, religious "
     "formulae, acronyms spelled as letters, fixed expressions.",
     [("عمران خان نے کہا", "عمران خان | نے | کہا"), ("اسلام آباد میں", "اسلام آباد | میں"),
      ("ماشاء اللہ بہت خوب", "ماشاء اللہ | بہت | خوب"), ("اللہ تعالی", "اللہ تعالی"), ("اللہ پاک", "اللہ پاک"),
      ("ٹی وی پر", "ٹی وی | پر"), ("پی ٹی آئی", "پی ٹی آئی"), ("کم از کم", "کم از کم")]),
    ("8. Prefixes", "Prefix + word is ONE token, whether written together or apart.",
     [("بےایمان", "بےایمان"), ("بے شرمی", "بے شرمی"), ("بدتمیز", "بدتمیز"), ("غیر قانونی", "غیر قانونی")]),
    ("9. Latin script and numbers", "English words, numbers and codes are separate tokens.",
     [("فلم 2023 HD", "فلم | 2023 | HD")]),
    ("Unsure?", "Make your best choice and write a short note in column G. Do not leave column E empty.", []),
    ("When done", "Write your name and the date below, save the file and return it.", []),
    ("Annotator name", "", []),
    ("Date finished", "", []),
]


def rd(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def to_original(text, tokens):
    """Map tokenizer output (normalised characters) back to slices of the original text."""
    orig = [(i, ch) for i, ch in enumerate(text) if not ch.isspace()]
    out, k = [], 0
    for t in tokens:
        target = "".join(t.split())
        start = k
        acc = ""
        while k < len(orig) and len(acc) < len(target):
            acc += norm(orig[k][1])
            k += 1
        while k < len(orig) and norm(orig[k][1]) == "":     # trailing diacritics / zero-width marks
            k += 1
        if acc != target or start == k:
            return None
        piece = text[orig[start][0]: orig[k - 1][0] + 1]
        piece = " ".join(piece.split()) if " " in t else "".join(piece.split())
        out.append(piece)
    return out if k == len(orig) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus"); ap.add_argument("gold_dir"); ap.add_argument("out")
    ap.add_argument("--annotated", required=True, help="annotator file listing already double-annotated ids")
    ap.add_argument("--batch", type=int, default=500)
    ap.add_argument("--bias", type=int, default=100)
    ap.add_argument("--seed", type=int, default=29)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    corpus = {r["id"]: r["preprocessed"] for r in rd(a.corpus)}
    annotated = {r["id"] for r in rd(a.annotated)}
    problems = {r["id"] for r in rd(os.path.join(a.gold_dir, "annotation_problems.csv"))}
    gold_ids = sorted(r["id"] for r in rd(os.path.join(a.gold_dir, "gold_v2.csv")))

    rng = random.Random(a.seed)
    bias = set(rng.sample(gold_ids, a.bias))
    todo = [i for i in corpus if i not in annotated] + sorted(problems & set(corpus)) + sorted(bias)
    rng.shuffle(todo)

    seg = load_default(split_clitic=True)          # suggestions follow guideline rule 6
    fallback = 0
    rows = []
    for sid in todo:
        text = " ".join(corpus[sid].split())
        sug = to_original(text, seg.tokenize(text))
        if sug is None:
            sug, fallback = text.split(), fallback + 1
        rows.append((sid, text, " | ".join(sug)))

    with open(os.path.join(a.out, "bias_check_key.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh); w.writerow(["id", "purpose"])
        for sid in sorted(bias):
            w.writerow([sid, "bias check: already in gold standard"])
        for sid in sorted(problems & set(corpus)):
            w.writerow([sid, "re-annotation: earlier annotation incomplete"])

    manifest = []
    for b in range(0, len(rows), a.batch):
        part = rows[b: b + a.batch]
        n = b // a.batch + 1
        name = f"urduseg_annotation_batch_{n:02d}.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Annotate"
        ws.sheet_view.rightToLeft = True
        ws.append(["#", "id", "sentence", "suggestion (do not edit)", "tokens (edit here)", "check", "notes"])
        for j, (sid, text, sug) in enumerate(part, start=2):
            ws.append([j - 1, sid, text, sug, sug, None, None])
            ws.cell(j, 6).value = (f'=SUBSTITUTE(SUBSTITUTE(E{j},"|","")," ","")'
                                   f'=SUBSTITUTE(C{j}," ","")')
        for col, wd in zip("ABCDEFG", (6, 10, 55, 55, 55, 8, 25)):
            ws.column_dimensions[col].width = wd
        for row in ws.iter_rows():
            for c in row:
                c.font = Font(name=FONT, size=13, bold=c.row == 1)
                c.alignment = Alignment(wrap_text=True, vertical="top", horizontal="right", readingOrder=2)
                if c.row == 1:
                    c.fill = HEAD
                elif c.column in (3, 4):
                    c.fill = GREY
                elif c.column == 5:
                    c.fill = YELLOW
        last = len(part) + 1
        ws.conditional_formatting.add(f"F2:F{last}", FormulaRule(formula=[f"F2=FALSE"], fill=RED))
        ws.freeze_panes = "C2"

        g = wb.create_sheet("Guideline")
        g.append(["Rule", "Explanation", "Written in the text", "Annotate as"])
        for rule, expl, examples in GUIDELINE:
            first = True
            for ex in (examples or [("", "")]):
                g.append([rule if first else "", expl if first else "", ex[0], ex[1]])
                first = False
            if rule in ("Annotator name", "Date finished"):
                g.cell(g.max_row, 2).fill = YELLOW
        for row in g.iter_rows():
            for c in row:
                urdu = c.column >= 3
                c.font = Font(name=FONT, size=13 if urdu else 11, bold=(c.row == 1 or c.column == 1))
                c.alignment = Alignment(wrap_text=True, vertical="top",
                                        horizontal="right" if urdu else "left", readingOrder=2 if urdu else 1)
                if c.row == 1:
                    c.fill = HEAD
        for col, wd in zip("ABCD", (26, 70, 32, 32)):
            g.column_dimensions[col].width = wd
        g.freeze_panes = "A2"
        wb.move_sheet("Guideline", offset=-1)
        wb.active = 0
        wb.save(os.path.join(a.out, name))
        manifest.append((name, len(part)))

    with open(os.path.join(a.out, "manifest.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh); w.writerow(["file", "sentences"]); w.writerows(manifest)
    print(f"{len(rows)} sentences in {len(manifest)} batches "
          f"({len(todo) - len(bias) - len(problems & set(corpus))} new, {len(problems & set(corpus))} re-annotation, "
          f"{len(bias)} hidden bias-check); suggestion fell back to whitespace for {fallback}")


if __name__ == "__main__":
    main()
