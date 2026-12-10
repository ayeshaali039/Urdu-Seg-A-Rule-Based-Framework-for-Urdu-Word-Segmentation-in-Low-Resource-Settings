"""Project the clean gold segmentation onto the synthetic-noise version of each sentence.

The noisy corpus was produced by inserting punctuation, emoji, quotation marks and letter
elongation into the clean text. Its gold segmentation is therefore derived deterministically:
  * characters shared with the clean text keep the gold token they belong to;
  * an inserted letter (elongation such as "ہوئےےے") stays inside the current word;
  * inserted non-letters become separate tokens; a run of the same symbol ("!!!", "؟؟؟", "...")
    is one token, and an emoji keeps its variation selector / skin-tone modifier.
Sentences are skipped when the clean characters cannot be found in order inside the noisy string,
or when the projected tokens do not spell the noisy string exactly (e.g. punctuation inserted
inside a multi-word unit, or elongation that is ambiguous with the next word's first letter).

Usage: python make_noisy_gold.py gold_v2.csv gold_v2_noisy.csv
"""
import csv, json, re, sys, unicodedata

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from urduseg import URDU_RUN  # noqa: E402

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
URL = re.compile(r"(?:https?://|www\.)\S+")
JOINERS = "️‍\U0001f3fb\U0001f3fc\U0001f3fd\U0001f3fe\U0001f3ff"


def _ri(ch):                         # regional indicator (flag halves)
    return "\U0001f1e6" <= ch <= "\U0001f1ff"


def is_letter(ch):
    return bool(URDU_RUN.fullmatch(ch)) or ch.isalnum()


def project(tokens, noisy):
    # gold character stream with token index for each char
    chars, owner = [], []
    for k, t in enumerate(tokens):
        for ch in t.replace(" ", ""):
            chars.append(ch)
            owner.append(k)
    out = [[] for _ in tokens]       # pieces per gold token
    symbols = []                     # (position-after-gold-token k, symbol run)
    i = 0                            # pointer into gold chars
    cur = -1                         # last gold token touched
    run = ""
    def flush():
        nonlocal run
        if run:
            symbols.append((cur, run))
            run = ""
    pieces = []                      # split off URLs so each is one inserted token
    last = 0
    for m in URL.finditer(noisy):
        pieces.append(("text", noisy[last:m.start()]))
        pieces.append(("url", m.group()))
        last = m.end()
    pieces.append(("text", noisy[last:]))
    prev = ""
    for kind, seg in pieces:
        if kind == "url":
            flush()
            symbols.append((cur, seg))
            prev = ""
            continue
        for ch in seg:
            if ch.isspace():
                flush()
                prev = ""
                continue
            if i < len(chars) and ch == chars[i]:
                flush()
                cur = owner[i]
                out[cur].append(ch)
                i += 1
            elif is_letter(ch) and ch == prev and cur >= 0 and not run:
                out[cur].append(ch)    # elongation ("ہوئےےے") stays inside the word
            elif run and (ch == run[-1] or ch in JOINERS or run[-1] in JOINERS
                          or (_ri(ch) and _ri(run[-1]) and len(run) % 2 == 1) or unicodedata.category(ch) in ("Mn", "Sk")
                          or (is_letter(ch) and is_letter(run[-1]))):
                run += ch
            else:
                flush()
                run = ch
            prev = ch
    flush()
    if i != len(chars):
        return None
    # rebuild token list in order, keeping multi-word gold tokens' internal spaces
    result = []
    sym_after = {}
    for k, s in symbols:
        sym_after.setdefault(k, []).append(s)
    result.extend(sym_after.get(-1, []))
    for k, t in enumerate(tokens):
        surface = "".join(out[k])
        if " " in t:                     # restore spaces of a multi-word unit
            parts, pos, rebuilt = t.split(" "), 0, []
            for p in parts:
                # consume len(p) gold chars plus any inserted letters that follow them
                take, seen = "", 0
                while pos < len(surface) and seen < len(p):
                    take += surface[pos]
                    if surface[pos] == p[seen]:
                        seen += 1
                    pos += 1
                rebuilt.append(take)
            rebuilt[-1] += surface[pos:]
            surface = " ".join(rebuilt)
        result.append(surface)
        result.extend(sym_after.get(k, []))
    return result


def main():
    src, dst = sys.argv[1], sys.argv[2]
    kept = skipped = changed = 0
    with open(src, encoding="utf-8-sig") as fh, open(dst, "w", encoding="utf-8-sig", newline="") as oh:
        w = csv.writer(oh)
        w.writerow(["id", "split", "text", "tokens"])
        for r in csv.DictReader(fh):
            noisy = r["noisy"] or r["text"]
            toks = project(json.loads(r["tokens"]), noisy)
            # integrity check: the projected tokens must spell the noisy text exactly, in order
            if toks is not None and "".join("".join(toks).split()) != "".join(noisy.split()):
                toks = None
            if toks is None:
                skipped += 1
                continue
            kept += 1
            changed += noisy != r["text"]
            w.writerow([r["id"], r["split"], noisy, json.dumps(toks, ensure_ascii=False)])
    print(f"noisy gold: {kept} sentences ({changed} differ from clean text), {skipped} skipped")


if __name__ == "__main__":
    main()
