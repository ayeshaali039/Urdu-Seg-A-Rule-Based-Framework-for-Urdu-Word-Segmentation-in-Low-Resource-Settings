"""Audit annotated batches and write one review workbook per batch.

Usage: python audit_batches.py OUT_DIR batch_no=path.xlsx [batch_no=path.xlsx ...]
Private outputs (not for annotators): OUT_DIR/_summary.json, OUT_DIR/_bias_check.txt
"""
import csv, json, os, re, sys, collections, difflib
sys.path.insert(0, "/home/claude/pkg/urduseg/src")
from evaluate import cuts, norm
from urduseg import FUSED_STEMS, FUSED_AUX, CLITIC_HOSTS, CLITIC_POST, NON_JOINERS
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.formatting.rule import FormulaRule

PKG = "/home/claude/pkg/urduseg"
ORIG = PKG + "/annotation/urduseg_annotation_batch_%02d.xlsx"
KEY = "/home/claude/pkg/bias_check_key_DO_NOT_SHARE.csv"
GOLD = PKG + "/data/v2/gold_v2.csv"
LEX = collections.Counter()
for row in csv.reader(open(PKG + "/src/resources/lexicon.tsv", encoding="utf-8-sig"), delimiter="\t"):
    if len(row) == 2:
        LEX[row[0]] = int(row[1])
lex = lambda w: LEX.get(norm(w), 0)
S = lambda s: [t.strip() for t in s.split("|")]

# ---- proposals for known letter-spelled passages (all verified letter-for-letter)
KNOWN = [
 ("و | لا | ت | سب | وا | ال | ذ | ی | نی | د | ع | ون | مند | ون | اللہ | فیس | ب | وا | اللہ | ع | دو | اب | غ | ی | ر | ع | ل | م | ک | ذ | ل | ک | ز | ی | نال | کل | ا | م | ۃ | ع | مل | ہم | ثم | ال | ی | رب | ہمم | ر | ج | ع | ہم | فین | ب | ئ | ہم | ب | ما | ک | ان | وا | ی | ع | مل | ون",
  "ولا | تسبوا | الذین | یدعون | من | دون | اللہ | فیسبوا | اللہ | عدوا | بغیر | علم | کذلک | زینا | لکل | امۃ | عملہم | ثم | الی | ربہم | مرجعہم | فینبئہم | بما | کانوا | یعملون", "Quran 6:108 spelled letter by letter (rules 2-3)"),
 ("کل | ن | ف | س | ذ | آئ | ق | ة | ال | م | و | ت | إ | نال | لہ | و | إ | نا | إ | لی | هر | اج | ع | ون",
  "کل | نفس | ذآئقة | الموت | إنا | للہ | وإنا | إلیه | راجعون", "Quran 3:185 and 2:156 spelled letter by letter (rules 2-3)"),
 ("ل | ق | د | خ | ل | ق | نا | ال | إ | نس | ان | فی | أ | حسن | ت | ق | و | یم", "لقد | خلقنا | الإنسان | فی | أحسن | تقویم", "Quran 95:4 spelled letter by letter (rules 2-3)"),
 ("لقد خلق نا | ال | إ | نس | ان | فی | أ | حسن | ت | ق | و | یم", "لقد | خلقنا | الإنسان | فی | أحسن | تقویم", "Quran 95:4 spelled letter by letter (rules 2-3)"),
 ("و | ر | ف | ع | نال | ک | ذ | کر | ک", "ورفعنا | لک | ذکرک", "Quran 94:4 spelled letter by letter (rules 2-3)"),
 ("ان | ب | ط | شر | بک | ل | ش | دی | د", "ان | بطش | ربک | لشدید", "Quran 85:12 spelled letter by letter (rules 2-3)"),
 ("و | امت | از | وا | ال | یو | ما | یه | ا | ال | م | ج | ر | م | ون", "وامتازوا | الیوم | ایها | المجرمون", "Quran 36:59 spelled letter by letter (rules 2-3)"),
 ("ت | ع | ز | منت | شاء | و | ت | ذ | ل | منت | شاء", "تعز | من | تشاء | وتذل | من | تشاء", "Quran 3:26 spelled letter by letter (rules 2-3)"),
 ("أ | س | ت | غ | فر | الله", "أستغفر الله", "Religious formula spelled out: one token (rules 3, 7)"),
 ("ص | لی | الله | ع | لی | هو | س | ل | م", "صلی الله علیه وسلم", "Durood spelled out: one token, the guideline's rule 3 example"),
 ("ر | ح | م | ۃ | اللہ | ع | لی | ہ", "رحمۃ اللہ علیہ", "Honorific formula: one token (rules 2, 7)"),
 ("سی | د | نا", "سیدنا", "Broken word (rule 2)"),
 ("الح | م | د | اللہ", "الحمد اللہ", "Religious formula: one token (rules 2, 7)"),
 ("م | ح | م | د", "محمد", "Broken word (rule 2)"),
 ("ا | ئس | کریم", "ائس کریم", "Fixed compound (rules 2, 7)"),
]
KNOWN = [(S(a), S(b), w) for a, b, w in KNOWN]
for a, b, _ in KNOWN:
    assert "".join(a).replace(" ", "") == "".join(b).replace(" ", ""), a

# ---- rule 7: acronyms spelled as letters, and religious formulae from the guideline
ACRONYMS = ["بی بی سی", "پی سی بی", "بی جے پی", "ایف آئی آر", "جی ایچ کیو", "ای سی پی", "او آئی سی", "پی ڈی ایم", "پی ٹی آئی", "پی ٹی آئ", "پی ٹی ائی", "پی ٹی وی", "ٹی وی",
            "آئی ایم ایف", "پی ایس ایل", "اے آر وائی", "ایم کیو ایم", "جے یو آئی", "آئی ایس آئی",
            "پی پی پی", "این اے", "ڈی جی", "آئی جی", "ایس ایچ او", "سی ایم", "پی ایم"]
FORMULAE = ["ماشاء اللہ", "ماشا اللہ", "ان شاء اللہ", "انشاء اللہ", "اللہ تعالی", "اللہ تعالیٰ", "اللہ پاک",
            "جزاک اللہ", "سبحان اللہ", "الحمد للہ", "الحمد اللہ", "السلام علیکم", "وعلیکم السلام", "استغفر اللہ",
            "صلی اللہ علیہ وسلم", "رب العالمین", "رب العلمین", "رب العزت", "قرآن پاک", "قرآن مجید",
            "جنت الفردوس", "اللہ اکبر", "اللہ حافظ", "علیہ السلام", "رضی اللہ عنہ", "رحمۃ اللہ علیہ",
            "کم از کم", "آخر کار", "میک اپ"]
MWE = [(tuple(norm(x).split()), x, "Acronym spelled as letters: one token (rule 7)") for x in ACRONYMS] + \
      [(tuple(norm(x).split()), x, "Religious formula / fixed expression: one token (rule 7)") for x in FORMULAE]
MWE.sort(key=lambda m: -len(m[0]))

# real words that happen to look like stem + helper: never split these
NOT_FUSED = {"آلو", "آگے", "آگی", "جادو", "جاگا", "جاگی", "جاگے", "جالی", "جالے", "ہولی", "لیکے"}
FUSED = {s + a: (s, a) for s in FUSED_STEMS for a in FUSED_AUX if s + a not in NOT_FUSED}
CLITIC = {h + p: (h, p) for h in CLITIC_HOSTS for p in CLITIC_POST}
COMMON = set("و نے کو کی کا کے سے ہے ہی نہ تو یہ وہ ہم آپ اس ان جو پر کہ یا دو ہو کر گا گی گے میں تم اب جب سب کب".split())
URDU = re.compile(r"^[؀-ۿﭐ-﷿ﹰ-﻿]+$")


def propose(tok):
    """Return (proposed tokens, [reasons], [flags without proposal])."""
    out, why, flags = [], [], []
    i = 0
    while i < len(tok):
        hit = None
        for a, b, w in KNOWN:
            if tok[i:i + len(a)] == a:
                hit = (len(a), b, w); break
        if not hit:
            for parts, written, w in MWE:
                n = len(parts)
                if n > 1 and tuple(norm(t) for t in tok[i:i + n]) == parts:
                    hit = (n, [" ".join(tok[i:i + n])], w); break
        if not hit and tok[i] in ("بے", "غیر") and i + 1 < len(tok) and URDU.match(tok[i + 1]) \
                and tok[i + 1] not in COMMON and not (i > 0 and tok[i - 1].endswith("ا") and tok[i] == "بے"):
            hit = (2, [tok[i] + " " + tok[i + 1]], "Prefix + word: one token (rule 8)")
        if not hit and tok[i] in FUSED:
            hit = (1, list(FUSED[tok[i]]), "Verb + helper verb written together: split (rule 5)")
        if not hit and tok[i] in CLITIC:
            hit = (1, list(CLITIC[tok[i]]), "Pronoun + postposition written together: split (rule 6)")
        if not hit and URDU.match(tok[i]) and len(tok[i]) > 3 and tok[i][-2:] in ("گا", "گی", "گے") \
                and tok[i][-3] in "ںوے" and lex(tok[i][:-2]) >= 3:
            hit = (1, [tok[i][:-2], tok[i][-2:]], "Verb + future marker written together: split (rule 5)")
        if not hit and URDU.match(tok[i]) and len(tok[i]) >= 5 and lex(tok[i]) <= 1 and " " not in tok[i]:
            best = None
            for k in range(2, len(tok[i]) - 1):
                a, b = tok[i][:k], tok[i][k:]
                if a[-1] in NON_JOINERS and lex(a) >= 20 and lex(b) >= 20:
                    s = min(lex(a), lex(b))
                    if not best or s > best[0]:
                        best = (s, a, b)
            if best:
                hit = (1, [best[1], best[2]], "Possibly two words written together: check (rule 4)")
        if hit:
            n, b, w = hit
            out += b; why.append(w); i += n
        else:
            out.append(tok[i]); i += 1
    # flags without a proposal
    run = 0
    for k, t in enumerate(out):
        short = len(t) <= 2 and URDU.match(t) and t not in COMMON and t not in ("ﷲ", "ﷺ", "ﷻ")
        run = run + 1 if short else 0
        if run == 3:
            flags.append("Letters spelled out with spaces: join into words (rules 2-3)")
        if len(t) == 1 and URDU.match(t) and t not in ("و", "آ", "ا", "ﷲ", "ﷺ", "ﷻ") and 0 < k < len(out) - 1 and run < 3:
            flags.append(f"Single letter '{t}' inside the sentence: broken word? (rule 2)")
        if " " in t:
            parts = t.split()
            if all(p in COMMON for p in parts):
                flags.append(f"'{t}' is one token but looks like separate words")
    return out, list(dict.fromkeys(why)), list(dict.fromkeys(flags))


def read(path):
    wb = load_workbook(path, read_only=True)
    return {r[1]: (str(r[2]), [t.strip() for t in str(r[4] or "").split("|") if t.strip()], r[6])
            for r in wb["Annotate"].iter_rows(min_row=2, values_only=True) if r[1]}


def main():
    out = sys.argv[1]; os.makedirs(out, exist_ok=True)
    batches = {int(a.split("=")[0]): a.split("=", 1)[1] for a in sys.argv[2:]}
    key = {r["id"]: r["purpose"] for r in csv.DictReader(open(KEY, encoding="utf-8-sig"))}
    gold = {r["id"]: json.loads(r["tokens"]) for r in csv.DictReader(open(GOLD, encoding="utf-8-sig"))}
    data, summary = {}, {}
    for b, p in sorted(batches.items()):
        data[b] = (read(p), read(ORIG % b))
    # duplicates across all batches
    bytext = collections.defaultdict(list)
    for b, (rows, _) in data.items():
        for i, (t, tok, _) in rows.items():
            bytext[" ".join(t.split())].append((b, i, tuple(sorted(cuts(tok)[1]))))
    dup_flag = {}
    for t, occ in bytext.items():
        if len({o[2] for o in occ}) > 1:
            for b, i, _ in occ:
                others = ", ".join(f"{oi} (batch {ob})" for ob, oi, _ in occ if oi != i)
                dup_flag[i] = f"Same comment as {others}, but tokenized differently: make them identical"
    bias_lines = []
    for b, (rows, orig) in data.items():
        flagged = []
        cnt = collections.Counter()
        letter_fail = empty = edited = 0
        for i, (t, tok, note) in rows.items():
            if not tok:
                empty += 1; flagged.append((i, t, "", ["Tokens column is empty"], [], "")); continue
            if "".join(tok).replace(" ", "") != t.replace(" ", ""):
                letter_fail += 1
            if tok != orig[i][1]:
                edited += 1
            prop, why, flags = propose(tok)
            if i in dup_flag:
                flags.append(dup_flag[i])
            if "".join(prop).replace(" ", "") != t.replace(" ", ""):
                flags.append("Letter check fails: a letter was added, removed or changed")
                prop = tok
            if why or flags:
                for w in why + flags:
                    cnt[w.split(":")[0].split("'")[0].strip()] += 1
                flagged.append((i, t, " | ".join(tok), why, flags, " | ".join(prop)))
            if key.get(i, "").startswith("bias"):
                g = gold[i]
                bias_lines.append(f"batch {b} {i}: suggestion==gold {cuts(orig[i][1])[1]==cuts(g)[1]}, "
                                  f"returned==gold {cuts(tok)[1]==cuts(g)[1]}, returned==suggestion {cuts(tok)[1]==cuts(orig[i][1])[1]}")
        write_sheet(os.path.join(out, f"review_batch_{b:02d}.xlsx"), b, flagged)
        summary[b] = {"rows": len(rows), "edited_vs_suggestion": edited, "letter_fail": letter_fail,
                      "empty": empty, "flagged_rows": len(flagged),
                      "with_proposal": sum(1 for f in flagged if f[3]), "issue_counts": dict(cnt)}
    json.dump(summary, open(os.path.join(out, "_summary.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    open(os.path.join(out, "_bias_check.txt"), "w", encoding="utf-8").write("\n".join(bias_lines))
    for b, s in summary.items():
        print(b, {k: v for k, v in s.items() if k != "issue_counts"})
        print("   ", s["issue_counts"])


def write_sheet(path, b, flagged):
    wb = Workbook(); ws = wb.active; ws.title = f"Batch {b:02d} review"
    ws.append(["id", "sentence", "tokens now", "what to check", "corrected tokens (edit here)", "check"])
    Y = PatternFill("solid", fgColor="FFF4C2"); H = PatternFill("solid", fgColor="DDE7F3"); G = PatternFill("solid", fgColor="EFEFEF")
    for j, (i, t, now, why, flags, prop) in enumerate(flagged, start=2):
        msg = "\n".join([f"• {w} (proposal in column E)" for w in why] + [f"• {f}" for f in flags])
        ws.append([i, t, now, msg, prop or now, None])
        ws.cell(j, 6).value = f'=SUBSTITUTE(SUBSTITUTE(E{j},"|","")," ","")=SUBSTITUTE(B{j}," ","")'
    for row in ws.iter_rows():
        for c in row:
            urdu = c.column in (2, 3, 5)
            c.font = Font(name="Arial", size=13 if urdu else 11, bold=c.row == 1)
            c.alignment = Alignment(wrap_text=True, vertical="top", horizontal="right" if urdu else "left",
                                    readingOrder=2 if urdu else 1)
            if c.row == 1: c.fill = H
            elif c.column == 5: c.fill = Y
            elif c.column in (2, 3): c.fill = G
    for col, w in zip("ABCDEF", (10, 48, 48, 46, 48, 8)):
        ws.column_dimensions[col].width = w
    if flagged:
        ws.conditional_formatting.add(f"F2:F{len(flagged)+1}", FormulaRule(formula=["F2=FALSE"], fill=PatternFill("solid", fgColor="F4B6B6")))
    ws.freeze_panes = "B2"
    g = wb.create_sheet("How to use")
    for line in [f"These rows of batch {b:02d} may still break a guideline rule. Column D says what to check.",
                 "Where the fix is clear, column E already holds a proposal. Accept it, edit it, or put back the original if you disagree.",
                 "Rows with only a '•' note and no proposal need your own correction in column E.",
                 "Column F must stay TRUE (same letters, same order).",
                 f"When done, copy column E into the 'tokens' column of batch {b:02d} for each id, and send the batch file back."]:
        g.append([line])
    g.column_dimensions["A"].width = 120
    for r in g.iter_rows():
        for c in r:
            c.font = Font(name="Arial", size=12); c.alignment = Alignment(wrap_text=True)
    wb.save(path)


if __name__ == "__main__":
    main()
