"""Character-level BiLSTM-CRF baseline for Urdu word segmentation (5-fold cross-validation).

The neural counterpart of crf_baseline.py. Everything except the model is shared with the CRF
baseline, so the two are directly comparable:
  * the same labels (B = a token boundary comes before this character, I = no boundary),
  * the same five folds (same seed, same fold assignment by clean text, copies of a comment in
    the same fold), each predicted by a model trained on the other four folds plus the dev set,
  * the same treatment of the independent 341-comment set,
  * the same input signals: the character, its script class, whether the user typed a space
    before it, and whether the previous character is a right-non-joining letter.

Model: character embedding (64) + script-class embedding (8) + two binary flags -> one
bidirectional LSTM layer (128 units per direction) -> dropout 0.3 -> linear -> linear-chain CRF.
Training: Adam (lr 0.002), batches of 32 comments of similar length, gradient clipping at 5,
a fixed number of epochs (default 15). Like the CRF, the settings are fixed in advance, not tuned.
Runs on a CPU; roughly 5-15 minutes per model on a laptop (10 models: clean and noisy x 5 folds).

Usage:
  python src/bilstm_crf_baseline.py data results/bilstm                # full run
  python src/bilstm_crf_baseline.py data results/bilstm_smoke --smoke  # 2-minute test run
  python src/bilstm_crf_baseline.py data results/bilstm --check-data   # data/folds only, no torch
Writes OUT_DIR/pred_bilstm_clean.csv, OUT_DIR/pred_bilstm_noisy.csv, OUT_DIR/bilstm_info.json
"""
import argparse, csv, json, os, random, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from evaluate import norm  # noqa: E402
import unicodedata

# ---- copied unchanged from crf_baseline.py, so that this script does not depend on it ----
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
NON_JOINERS = set("اآأإدڈذرڑزژوۓےؤ")


def rd(p):
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def cls(ch):
    if "؀" <= ch <= "ۿ" or "ﭐ" <= ch <= "﷿" or "ﹰ" <= ch <= "﻿":
        return "U"
    if ch.isdigit():
        return "D"
    if ch.isalpha():
        return "L"
    cat = unicodedata.category(ch)
    return "P" if cat.startswith("P") else ("S" if cat.startswith("S") else "O")


def chars_and_spaces(text):
    """Normalised non-space characters and, for each, whether whitespace preceded it in the input."""
    chars, space = [], []
    prev_space = False
    for ch in norm(text):
        if ch.isspace():
            prev_space = True
            continue
        chars.append(ch); space.append(prev_space); prev_space = False
    return chars, space


def labels_from_tokens(tokens, n):
    lab, pos = ["I"] * n, 0
    for t in tokens:
        t = "".join(norm(t).split())
        if not t:
            continue
        if pos < n:
            lab[pos] = "B"
        pos += len(t)
    return lab if pos == n else None


def tokens_from_labels(chars, lab):
    toks, cur = [], ""
    for ch, l in zip(chars, lab):
        if l == "B" and cur:
            toks.append(cur); cur = ""
        cur += ch
    if cur:
        toks.append(cur)
    return toks



CLASSES = ["<pad>", "U", "D", "L", "P", "S", "O"]
TAGS = ["B", "I"]


# ----------------------------------------------------------------- data and folds (as in crf_baseline.py)
def make_folds(clean_rows, k, seed):
    key = lambda t: "".join(norm(t).split())
    test_keys = sorted({key(r["text"]) for r in clean_rows if r["split"] == "test"})
    rng = random.Random(seed)
    rng.shuffle(test_keys)
    return {kk: i % k for i, kk in enumerate(test_keys)}, key


def encode_rows(rows):
    data, skipped = {}, 0
    for r in rows:
        chars, space = chars_and_spaces(r["text"])
        lab = labels_from_tokens(json.loads(r["tokens"]), len(chars))
        if lab is None or not chars:
            skipped += 1
            continue
        data[r["id"]] = (chars, space, lab, r["split"], r["key"])
    return data, skipped


def signals(chars, space):
    """Per character: class id, space-before flag, previous-is-non-joiner flag."""
    c = [CLASSES.index(cls(ch)) for ch in chars]
    sp = [1.0 if s else 0.0 for s in space]
    nj = [0.0] + [1.0 if chars[i - 1] in NON_JOINERS else 0.0 for i in range(1, len(chars))]
    return c, sp, nj


# ----------------------------------------------------------------- model
def build_model(torch, n_chars, args):
    nn = torch.nn

    class CRF(nn.Module):
        def __init__(self, n):
            super().__init__()
            self.trans = nn.Parameter(torch.zeros(n, n))   # trans[i, j]: score of tag i -> tag j
            self.start = nn.Parameter(torch.zeros(n))
            self.end = nn.Parameter(torch.zeros(n))

        def nll(self, em, tags, mask):
            B, T, K = em.shape
            score = self.start[tags[:, 0]] + em[:, 0].gather(1, tags[:, :1]).squeeze(1)
            for t in range(1, T):
                step = self.trans[tags[:, t - 1], tags[:, t]] + em[:, t].gather(1, tags[:, t:t + 1]).squeeze(1)
                score = score + step * mask[:, t]
            last = tags.gather(1, (mask.sum(1).long() - 1).unsqueeze(1)).squeeze(1)
            score = score + self.end[last]
            alpha = self.start.unsqueeze(0) + em[:, 0]
            for t in range(1, T):
                nxt = torch.logsumexp(alpha.unsqueeze(2) + self.trans.unsqueeze(0) + em[:, t].unsqueeze(1), dim=1)
                alpha = torch.where(mask[:, t].unsqueeze(1).bool(), nxt, alpha)
            logz = torch.logsumexp(alpha + self.end.unsqueeze(0), dim=1)
            return (logz - score).sum()

        def decode(self, em, mask):
            B, T, K = em.shape
            score = self.start.unsqueeze(0) + em[:, 0]
            hist = []
            for t in range(1, T):
                best, idx = (score.unsqueeze(2) + self.trans.unsqueeze(0)).max(dim=1)
                nxt = best + em[:, t]
                score = torch.where(mask[:, t].unsqueeze(1).bool(), nxt, score)
                hist.append(idx)
            score = score + self.end.unsqueeze(0)
            lengths = mask.sum(1).long().tolist()
            paths = []
            for b in range(B):
                L = lengths[b]
                cur = int(score[b].argmax())
                path = [cur]
                for t in range(L - 1, 0, -1):
                    cur = int(hist[t - 1][b, cur])
                    path.append(cur)
                paths.append(path[::-1])
            return paths

    class Tagger(nn.Module):
        def __init__(self):
            super().__init__()
            self.char = nn.Embedding(n_chars, args.char_dim, padding_idx=0)
            self.cls = nn.Embedding(len(CLASSES), 8, padding_idx=0)
            self.lstm = nn.LSTM(args.char_dim + 8 + 2, args.hidden, batch_first=True, bidirectional=True)
            self.drop = nn.Dropout(args.dropout)
            self.out = nn.Linear(2 * args.hidden, len(TAGS))
            self.crf = CRF(len(TAGS))

        def emissions(self, ch, cl, fl, lengths):
            x = torch.cat([self.char(ch), self.cls(cl), fl], dim=-1)
            x = self.drop(x)
            packed = nn.utils.rnn.pack_padded_sequence(x, lengths.cpu(), batch_first=True, enforce_sorted=False)
            h, _ = self.lstm(packed)
            h, _ = nn.utils.rnn.pad_packed_sequence(h, batch_first=True, total_length=ch.shape[1])
            return self.out(self.drop(h))

    return Tagger()


def batches(items, size, shuffle, rng):
    """Group comments of similar length so that little padding is needed."""
    order = sorted(range(len(items)), key=lambda i: len(items[i][0]))
    groups = [order[i:i + size] for i in range(0, len(order), size)]
    if shuffle:
        rng.shuffle(groups)
    return groups


def tensorize(torch, items, idx, vocab, with_tags=True):
    T = max(len(items[i][0]) for i in idx)
    B = len(idx)
    ch = torch.zeros(B, T, dtype=torch.long)
    cl = torch.zeros(B, T, dtype=torch.long)
    fl = torch.zeros(B, T, 2)
    tg = torch.zeros(B, T, dtype=torch.long)
    mk = torch.zeros(B, T)
    for b, i in enumerate(idx):
        chars, space, lab = items[i][0], items[i][1], items[i][2]
        c, sp, nj = signals(chars, space)
        n = len(chars)
        ch[b, :n] = torch.tensor([vocab.get(x, 1) for x in chars])
        cl[b, :n] = torch.tensor(c)
        fl[b, :n, 0] = torch.tensor(sp)
        fl[b, :n, 1] = torch.tensor(nj)
        if with_tags:
            tg[b, :n] = torch.tensor([TAGS.index(x) for x in lab])
        mk[b, :n] = 1.0
    return ch, cl, fl, tg, mk, mk.sum(1).long()


def train_and_predict(torch, train, to_predict, args, log):
    """train: list of (chars, space, lab); to_predict: dict id -> (chars, space). Returns id -> tokens."""
    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    vocab = {"<pad>": 0, "<unk>": 1}
    for chars, _, _ in train:
        for c in chars:
            vocab.setdefault(c, len(vocab))
    model = build_model(torch, len(vocab), args)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    for ep in range(args.epochs):
        model.train()
        t0, total = time.time(), 0.0
        for idx in batches(train, args.batch, True, rng):
            ch, cl, fl, tg, mk, ln = tensorize(torch, train, idx, vocab)
            loss = model.crf.nll(model.emissions(ch, cl, fl, ln), tg, mk) / len(idx)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            opt.step()
            total += float(loss.detach()) * len(idx)
        log(f"    epoch {ep + 1}/{args.epochs}: loss {total / len(train):.4f} ({time.time() - t0:.0f}s)")
    model.eval()
    ids = list(to_predict)
    items = [(to_predict[i][0], to_predict[i][1], None) for i in ids]
    preds = {}
    with torch.no_grad():
        for idx in batches(items, 64, False, rng):
            ch, cl, fl, tg, mk, ln = tensorize(torch, items, idx, vocab, with_tags=False)
            paths = model.crf.decode(model.emissions(ch, cl, fl, ln), mk)
            for b, i in enumerate(idx):
                chars = items[i][0]
                preds[ids[i]] = tokens_from_labels(chars, [TAGS[t] for t in paths[b]])
    return preds


def run_variant(torch, name, data, folds_of, extra, args, out_dir):
    preds, info = {}, {"folds": []}
    for f in range(args.folds):
        t0 = time.time()
        train = [(c, s, l) for i, (c, s, l, split, key) in data.items()
                 if split == "dev" or (split == "test" and folds_of[key] != f)]
        todo = {i: (c, s) for i, (c, s, l, split, key) in data.items() if split == "test" and folds_of[key] == f}
        todo.update({i: (c, s) for i, (c, s, key) in extra.items() if folds_of[key] == f})
        if args.smoke:
            train, todo = train[:200], dict(list(todo.items())[:50])
        print(f"[{name}] fold {f + 1}/{args.folds}: training on {len(train)} comments ...", flush=True)
        out = train_and_predict(torch, train, todo, args, lambda m: print(m, flush=True))
        preds.update(out)
        info["folds"].append({"fold": f, "train_comments": len(train), "predicted": len(out),
                              "seconds": round(time.time() - t0, 1)})
        print(f"[{name}] fold {f + 1}/{args.folds}: predicted {len(out)} ({time.time() - t0:.0f}s)", flush=True)
        if args.smoke:
            break
    with open(os.path.join(out_dir, f"pred_bilstm_{name}.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "tokens"])
        for i in sorted(preds):
            w.writerow([i, json.dumps(preds[i], ensure_ascii=False)])
    return info


def run_extra_only(data_c, folds_of, extra, a):
    """Add predictions for the extra independent-set comments to OUT/pred_bilstm_clean.csv.

    Each extra comment has the same letters as a test comment that the full run already predicted
    with the model of the same fold. If its input is identical to such a comment (same characters
    and same typed spaces), the model's output is identical too (deterministic decoding), so that
    prediction is copied. Only the remaining comments need a model: their fold models are retrained
    with the same seed, data and settings as the full run."""
    path = os.path.join(a.out, "pred_bilstm_clean.csv")
    if not os.path.exists(path):
        sys.exit(f"{path} not found: run the full training first")
    preds = {r["id"]: json.loads(r["tokens"]) for r in rd(path)}
    by_input = {}
    for i, (c, s, l, split, key) in data_c.items():
        if split == "test" and i in preds:
            by_input.setdefault((tuple(c), tuple(s)), i)
    copied, todo_all = 0, {}
    for i, (c, s, k) in extra.items():
        twin = by_input.get((tuple(c), tuple(s)))
        if twin is not None:
            preds[i] = preds[twin]
            copied += 1
        else:
            todo_all[i] = (c, s, k)
    print(f"{len(extra)} extra comments: {copied} identical to an already predicted test comment (copied), "
          f"{len(todo_all)} need a model", flush=True)
    t0 = time.time()
    folds = sorted({folds_of[k] for _, _, k in todo_all.values()})
    if folds:
        import torch
        if a.threads:
            torch.set_num_threads(a.threads)
        print(f"retraining clean fold models {[f + 1 for f in folds]} (about 25-30 min each)", flush=True)
        for f in folds:
            train = [(c, s, l) for i, (c, s, l, split, key) in data_c.items()
                     if split == "dev" or (split == "test" and folds_of[key] != f)]
            todo = {i: (c, s) for i, (c, s, key) in todo_all.items() if folds_of[key] == f}
            print(f"[clean] fold {f + 1}/{a.folds}: training on {len(train)} comments, predicting {len(todo)} ...", flush=True)
            preds.update(train_and_predict(torch, train, todo, a, lambda m: print(m, flush=True)))
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "tokens"])
        for i in sorted(preds):
            w.writerow([i, json.dumps(preds[i], ensure_ascii=False)])
    info_path = os.path.join(a.out, "bilstm_info.json")
    info = json.load(open(info_path, encoding="utf-8")) if os.path.exists(info_path) else {}
    info["independent_extra"] = {"comments": len(extra), "copied_from_identical_input": copied,
                                 "predicted_by_retrained_models": len(todo_all),
                                 "retrained_folds": [f + 1 for f in folds],
                                 "minutes": round((time.time() - t0) / 60, 1)}
    json.dump(info, open(info_path, "w", encoding="utf-8"), indent=1)
    print(f"added {len(extra)} predictions to {path} ({(time.time() - t0) / 60:.1f} min)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data"); ap.add_argument("out")
    ap.add_argument("--folds", type=int, default=5); ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--epochs", type=int, default=15); ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--lr", type=float, default=0.002); ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--char-dim", dest="char_dim", type=int, default=64)
    ap.add_argument("--dropout", type=float, default=0.3)
    ap.add_argument("--threads", type=int, default=0, help="CPU threads for torch (0 = torch default)")
    ap.add_argument("--extra-only", dest="extra_only", action="store_true",
                    help="only (re)predict the independent-set comments that are not in the deduplicated test set, "
                         "training just the clean fold models they need, and add them to OUT/pred_bilstm_clean.csv")
    ap.add_argument("--smoke", action="store_true", help="tiny run (1 fold, 200 comments, 2 epochs) to test the setup")
    ap.add_argument("--check-data", dest="check_data", action="store_true", help="only load data and folds; torch not needed")
    a = ap.parse_args()
    if a.smoke:
        a.epochs = 2
    os.makedirs(a.out, exist_ok=True)

    clean = rd(os.path.join(a.data, "v3", "gold_v3.csv"))
    noisy = rd(os.path.join(a.data, "v3", "gold_v3_noisy.csv"))
    folds_of, key = make_folds(clean, a.folds, a.seed)
    clean_text = {r["id"]: r["text"] for r in clean}
    for r in clean:
        r["key"] = key(r["text"])
    for r in noisy:                      # fold by the CLEAN text so both variants share folds
        r["key"] = key(clean_text[r["id"]])
    data_c, skip_c = encode_rows(clean)
    data_n, skip_n = encode_rows(noisy)
    # independent-set comments whose id is not in the deduplicated test set (see crf_baseline.py)
    extra = {}
    predicted = {i for i, v in data_c.items() if v[3] == "test"}     # ids that get a fold prediction
    for r in rd(os.path.join(a.data, "v3", "v2dedup_revised.csv")):
        k = key(r["text"])
        if r["split"] == "test" and r["id"] not in predicted and k in folds_of:
            c, s = chars_and_spaces(r["text"])
            extra[r["id"]] = (c, s, k)
    summary = {"clean_comments": len(data_c), "clean_skipped": skip_c, "noisy_comments": len(data_n),
               "noisy_skipped": skip_n, "test_texts_in_folds": len(folds_of), "independent_extra_ids": len(extra)}
    print("data:", json.dumps(summary))
    if a.check_data:
        return
    if a.extra_only:
        return run_extra_only(data_c, folds_of, extra, a)

    import torch
    if a.threads:
        torch.set_num_threads(a.threads)
    t0 = time.time()
    info_c = run_variant(torch, "clean", data_c, folds_of, extra, a, a.out)
    info_n = run_variant(torch, "noisy", data_n, folds_of, {}, a, a.out)
    json.dump({"clean": info_c, "noisy": info_n, "data": summary, "params": vars(a),
               "torch": torch.__version__, "total_minutes": round((time.time() - t0) / 60, 1)},
              open(os.path.join(a.out, "bilstm_info.json"), "w", encoding="utf-8"), indent=1)
    print(f"done in {(time.time() - t0) / 60:.1f} min:", a.out)


if __name__ == "__main__":
    main()
