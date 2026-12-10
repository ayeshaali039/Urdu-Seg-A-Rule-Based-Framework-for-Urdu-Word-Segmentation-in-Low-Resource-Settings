"""Urdu-Seg: a rule-based, spaCy-compatible word segmenter for noisy Urdu text.

Pipeline (each stage can be switched off in UrduSegConfig, which is what the ablation uses):
  R1  normalize        Unicode cleanup: NFC, zero-width/BOM/tatweel removal, optional diacritic
                       removal, Arabic-to-Urdu letter variants (ك→ک, ي/ى→ی, ه→ہ when
                       map_heh is on).
  R2  separate         Split punctuation, symbols/emoji, digits and Latin script away from Urdu
                       letters (handles "é دیکھی", "کیا؟", "پاکستان،بھارت").
  R3  repair_broken    Re-join a word broken by a spurious space ("الل ہ" → "اللہ", "کھل ی" →
                       "کھلی") when the joined form is attested in the lexicon and at least one
                       fragment is not a word on its own.
  R4  split_fused      Split a closed list of fused light-verb/auxiliary forms written without a
                       space ("کردیا" → "کر دیا"). Whole-token match only: it never strips an
                       ending from an arbitrary word.
  R5  split_omission   Split a space-omission error ("ڈرامہخدا" → "ڈرامہ خدا") only when the token
                       is unattested, both halves are frequent words, and the first half ends in
                       a right-non-joining letter (so the missing space is invisible on screen).
  R6  mwe              Keep listed multi-word units as one token ("ٹی وی", "اسلام آباد").

The core is pure Python (no dependencies). `make_spacy_tokenizer` wraps it as a spaCy
tokenizer so it can replace `nlp.tokenizer` in any spaCy pipeline.
"""
from __future__ import annotations

import csv
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, List, Optional

# ----------------------------------------------------------------- character classes
ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍‎‏⁠﻿­ـ"), None)
DIACRITICS = re.compile("[ً-ٰٟۖ-ۭ]")
LETTER_MAP = str.maketrans({"ك": "ک",   # Arabic kaf -> keheh
                            "ي": "ی",   # Arabic yeh -> Farsi yeh
                            "ى": "ی"})  # alef maksura -> Farsi yeh
HEH_MAP = str.maketrans({"ه": "ہ"})     # Arabic heh -> heh goal

URDU_LETTER = r"ء-غف-يٮ-ۓەۺ-ۿﭐ-﷿ﹰ-﻿"
URDU_RUN = re.compile(f"[{URDU_LETTER}ً-ٰٟۖ-ۭ]+")
DIGIT_RUN = re.compile(r"[0-9٠-٩۰-۹]+(?:[.,:/][0-9٠-٩۰-۹]+)*")
LATIN_RUN = re.compile(r"[A-Za-zÀ-ɏ]+(?:['’][A-Za-z]+)*")
URL = re.compile(r"(?:https?://|www\.)\S+")
MENTION = re.compile(r"[@#][\w؀-ۿ]+")

# Letters that never connect to the following letter. When a word ends in one of these, a
# missing space is invisible on screen, which is why space omission concentrates there.
NON_JOINERS = set("اآأإدڈذرڑزژوۓےؤ")

# Closed list of verb stems and light verbs / auxiliaries that are written fused.
FUSED_STEMS = ["کر", "ہو", "دے", "لے", "جا", "رہ", "ہوا", "آ"]
FUSED_AUX = ["کے", "گا", "گی", "گے", "گیا", "گئی", "گئے", "دیا", "دی", "دیے", "دیں", "لیا",
             "لی", "لیے", "ہے", "ہیں", "تھا", "تھی", "تھے", "رہا", "رہی", "رہے", "سکتا",
             "سکتی", "سکتے", "چکا", "چکی", "چکے", "لیں", "لو", "دو"]

# Pronoun + postposition written without a space ("آپکو" -> "آپ کو"). Closed lists, whole-token
# match only, so e.g. "اسکول" (school) or "انکار" (refusal) are never touched.
CLITIC_HOSTS = ["آپ", "اس", "ان", "جس", "جن", "کس", "کن", "تم", "ہم"]
CLITIC_POST = ["کو", "کا", "کی", "کے", "سے", "نے", "پر", "میں"]

FUTURE_AUX = ("گا", "گی", "گے")   # subjunctive + future marker written fused ("دوںگی")


def _read_gazetteer(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as fh:
        return [ln.strip() for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]


GAZETTEER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "mwe_gazetteer.txt")
DEFAULT_MWES = _read_gazetteer(GAZETTEER_PATH)


# ----------------------------------------------------------------- configuration
@dataclass
class UrduSegConfig:
    normalize: bool = True
    strip_diacritics: bool = True
    map_heh: bool = True
    separate: bool = True
    repair_broken: bool = True
    split_fused: bool = True
    split_clitic: bool = False    # optional: annotators keep "اسکو", "انکا" joined
    split_omission: bool = True
    mwe: bool = True
    # lexicon thresholds
    min_join_freq: int = 2        # joined form must be seen at least this often (R3)
    max_fragment_freq: int = 1    # a fragment rarer than this is "not a word on its own" (R3)
    max_unattested_freq: int = 1  # token seen at most this often counts as unattested (R5)
    min_half_freq: int = 20       # each half must be at least this frequent (R5)
    min_half_len: int = 2
    mwes: List[str] = field(default_factory=lambda: list(DEFAULT_MWES))
    single_letter_words: frozenset = frozenset({"و"})


# ----------------------------------------------------------------- lexicon
class Lexicon:
    """Word frequencies induced from *unlabeled* text (no gold segmentation is used)."""

    def __init__(self, freq: Optional[Counter] = None):
        self.freq = freq or Counter()

    @classmethod
    def from_texts(cls, texts: Iterable[str], cfg: Optional[UrduSegConfig] = None):
        cfg = cfg or UrduSegConfig()
        c = Counter()
        for t in texts:
            c.update(_normalize(t, cfg).split())
        return cls(c)

    @classmethod
    def load(cls, path: str):
        c = Counter()
        with open(path, encoding="utf-8-sig") as fh:
            for row in csv.reader(fh, delimiter="\t"):
                if len(row) == 2:
                    c[row[0]] = int(row[1])
        return cls(c)

    def save(self, path: str):
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh, delimiter="\t")
            for k, v in self.freq.most_common():
                w.writerow([k, v])

    def __getitem__(self, w):
        return self.freq.get(w, 0)


# ----------------------------------------------------------------- stages
def _normalize(text: str, cfg: UrduSegConfig) -> str:
    if not cfg.normalize:
        return text
    text = unicodedata.normalize("NFC", text).translate(ZERO_WIDTH).translate(LETTER_MAP)
    if cfg.map_heh:
        text = text.translate(HEH_MAP)
    if cfg.strip_diacritics:
        text = DIACRITICS.sub("", text)
    return text


EMOJI_GLUE = "\ufe0f\u200d\U0001f3fb\U0001f3fc\U0001f3fd\U0001f3fe\U0001f3ff"


def _is_ri(ch: str) -> bool:   # regional indicator: two of them form one flag
    return "\U0001f1e6" <= ch <= "\U0001f1ff"


def _separate(chunk: str) -> List[str]:
    """Split one whitespace chunk into Urdu runs, digit runs, Latin runs, URLs and symbols.

    A run of the same symbol ("!!!", "؟؟", "...") stays one token; an emoji keeps its
    variation selector, skin tone and ZWJ sequence; two regional indicators form one flag.
    "#" and "@" are separated from the word they precede.
    """
    if URL.fullmatch(chunk):
        return [chunk]
    out, i = [], 0
    while i < len(chunk):
        m = URL.match(chunk, i)
        if m:
            out.append(m.group()); i = m.end(); continue
        for pat in (URDU_RUN, DIGIT_RUN, LATIN_RUN):
            m = pat.match(chunk, i)
            if m:
                out.append(m.group()); i = m.end()
                break
        else:
            j = i + 1
            while j < len(chunk):
                c = chunk[j]
                if c == chunk[j - 1] and not _is_ri(c):
                    j += 1
                elif c in EMOJI_GLUE or chunk[j - 1] in EMOJI_GLUE or unicodedata.category(c) in ("Mn", "Me", "Sk"):
                    j += 1
                elif _is_ri(c) and _is_ri(chunk[j - 1]) and (j - i) % 2 == 1:
                    j += 1
                else:
                    break
            out.append(chunk[i:j]); i = j
    return out


def _is_urdu_word(t: str) -> bool:
    return bool(URDU_RUN.fullmatch(t))


class UrduSeg:
    def __init__(self, lexicon: Optional[Lexicon] = None, config: Optional[UrduSegConfig] = None):
        self.cfg = config or UrduSegConfig()
        self.lex = lexicon or Lexicon()
        self.fused = {s + a: (s, a) for s in FUSED_STEMS for a in FUSED_AUX}
        self.clitic = {h + p: (h, p) for h in CLITIC_HOSTS for p in CLITIC_POST}
        mw = {}
        for m in self.cfg.mwes:
            parts = tuple(_normalize(m, self.cfg).split())
            if len(parts) > 1:
                mw[parts] = True
        self.mwes = mw
        self.max_mwe = max((len(k) for k in mw), default=1)

    # R3
    def _fragment(self, t: str) -> bool:
        if not _is_urdu_word(t):
            return False
        if len(t) == 1:
            return t not in self.cfg.single_letter_words
        return self.lex[t] < self.cfg.max_fragment_freq

    def _repair(self, toks: List[str]) -> List[str]:
        out: List[str] = []
        for t in toks:
            if out and _is_urdu_word(out[-1]) and _is_urdu_word(t):
                joined = out[-1] + t
                if (self.lex[joined] >= self.cfg.min_join_freq
                        and (self._fragment(out[-1]) or self._fragment(t))):
                    out[-1] = joined
                    continue
            out.append(t)
        return out

    # R4
    def _split_fused(self, toks: List[str]) -> List[str]:
        out = []
        for t in toks:
            if t in self.fused:
                out.extend(self.fused[t])
                continue
            # subjunctive verb ending in nasal noon + fused future marker: "دوںگی" -> "دوں گی"
            if (_is_urdu_word(t) and t.endswith(FUTURE_AUX) and len(t) > 3 and t[-3] == "ں"
                    and self.lex[t[:-2]] >= 2):
                out.extend((t[:-2], t[-2:]))
                continue
            out.append(t)
        return out

    # R4b
    def _split_clitic(self, toks: List[str]) -> List[str]:
        out = []
        for t in toks:
            out.extend(self.clitic[t] if t in self.clitic else (t,))
        return out

    # R5
    def _split_omission(self, toks: List[str]) -> List[str]:
        c = self.cfg
        out = []
        for t in toks:
            best = None
            if _is_urdu_word(t) and self.lex[t] <= c.max_unattested_freq and len(t) >= 2 * c.min_half_len:
                for k in range(c.min_half_len, len(t) - c.min_half_len + 1):
                    a, b = t[:k], t[k:]
                    if a[-1] not in NON_JOINERS:
                        continue
                    fa, fb = self.lex[a], self.lex[b]
                    if fa >= c.min_half_freq and fb >= c.min_half_freq:
                        score = min(fa, fb)
                        if best is None or score > best[0]:
                            best = (score, a, b)
            out.extend((best[1], best[2]) if best else (t,))
        return out

    # R6
    def _mwe(self, toks: List[str]) -> List[str]:
        out, i = [], 0
        while i < len(toks):
            for n in range(min(self.max_mwe, len(toks) - i), 1, -1):
                if tuple(toks[i:i + n]) in self.mwes:
                    out.append(" ".join(toks[i:i + n]))
                    i += n
                    break
            else:
                out.append(toks[i])
                i += 1
        return out

    def tokenize(self, text: str) -> List[str]:
        c = self.cfg
        text = _normalize(text, c)
        toks: List[str] = []
        for chunk in text.split():
            toks.extend(_separate(chunk) if c.separate else [chunk])
        if c.repair_broken:
            toks = self._repair(toks)
        if c.split_fused:
            toks = self._split_fused(toks)
        if c.split_clitic:
            toks = self._split_clitic(toks)
        if c.split_omission:
            toks = self._split_omission(toks)
        if c.mwe:
            toks = self._mwe(toks)
        return toks

    __call__ = tokenize


# ----------------------------------------------------------------- spaCy integration
def make_spacy_tokenizer(nlp, segmenter: UrduSeg):
    """Return a callable usable as `nlp.tokenizer = make_spacy_tokenizer(nlp, seg)`."""
    from spacy.tokens import Doc

    class _UrduSegSpacyTokenizer:
        def __init__(self, vocab, seg):
            self.vocab, self.seg = vocab, seg

        def __call__(self, text):
            words = self.seg.tokenize(text)
            return Doc(self.vocab, words=words, spaces=[True] * (len(words) - 1) + [False] if words else [])

        def to_bytes(self, **kw):
            return b""

        def from_bytes(self, _b, **kw):
            return self

        def to_disk(self, _p, **kw):
            pass

        def from_disk(self, _p, **kw):
            return self

    return _UrduSegSpacyTokenizer(nlp.vocab, segmenter)


def load_default(lexicon_path: Optional[str] = None, **cfg_overrides) -> UrduSeg:
    here = os.path.dirname(os.path.abspath(__file__))
    path = lexicon_path or os.path.join(here, "resources", "lexicon.tsv")
    lex = Lexicon.load(path) if os.path.exists(path) else Lexicon()
    return UrduSeg(lex, UrduSegConfig(**cfg_overrides))


if __name__ == "__main__":
    seg = load_default()
    import sys
    for line in sys.stdin:
        print(" | ".join(seg.tokenize(line)))
