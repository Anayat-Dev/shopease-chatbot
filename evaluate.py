"""
evaluate.py
Measured evaluation of the ShopEase FAQ engine on data/eval_set.json.
Run from the project root:  python evaluate.py
Every number printed is computed from the engine's real output.

Definitions
  correct answer : status == 'answer' AND the matched FAQ is the expected one
  precision      : correct answers / all queries the bot answered
                   (an answer to an out-of-scope query counts as wrong)
  recall         : correct answers / in-scope queries
  top-1 / top-3  : expected FAQ is the best / among the best 3 by score
                   (ignores thresholds, so it isolates retrieval quality)
  helpful        : correct answer, or 'Did you mean' list containing the right FAQ
  oos rejected   : out-of-scope queries that got the fallback reply
"""
import functools
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

from nlp.engine import FAQEngine, HIGH_THRESHOLD, LOW_THRESHOLD, MIN_MARGIN
from nlp.preprocessing import clean_text

EVAL_PATH = Path(__file__).parent / "data" / "eval_set.json"
OOS = "OUT_OF_SCOPE"
TYPE_ORDER = ["exact", "paraphrase", "typo", "short", "long", "out-of-scope"]


def pct(x):
    return f"{100 * x:5.1f}%"


def ratio(n, d):
    return n / d if d else 0.0


def load_items():
    with open(EVAL_PATH, encoding="utf-8") as f:
        return json.load(f)["queries"]


def check_eval_set(engine, items):
    """Sanity checks: expected ids exist, and non-'exact' queries are held out."""
    known = {faq["id"] for faq in engine.faqs}
    seen = {clean_text(t) for faq in engine.faqs
            for t in [faq["question"]] + faq["variants"]}
    problems = 0
    for it in items:
        if it["expect"] != OOS and it["expect"] not in known:
            print("  PROBLEM: unknown FAQ id", it["expect"], "for", repr(it["q"]))
            problems += 1
        if it["type"] != "exact" and clean_text(it["q"]) in seen:
            print("  PROBLEM: not held out (copy of an FAQ phrasing):", repr(it["q"]))
            problems += 1
    print(f"Eval set: {len(items)} queries, {problems} problems")


# ------------------------------------------------------------ running + scoring
def run(engine, items):
    rows = []
    for it in items:
        start = time.perf_counter()
        r = engine.match(it["q"])
        ms = (time.perf_counter() - start) * 1000
        scores = engine._faq_scores(it["q"], None)
        top3 = [engine.faqs[i]["id"] for i in np.argsort(scores)[::-1][:3]]
        rows.append({"it": it, "r": r, "ms": ms, "top3": top3})
    return rows


def is_correct(x):
    r = x["r"]
    return r["status"] == "answer" and r["matched"]["id"] == x["it"]["expect"]


def metrics(rows):
    ins = [x for x in rows if x["it"]["expect"] != OOS]
    oos = [x for x in rows if x["it"]["expect"] == OOS]
    tp = sum(is_correct(x) for x in ins)
    answered = sum(x["r"]["status"] == "answer" for x in rows)
    precision, recall = ratio(tp, answered), ratio(tp, len(ins))
    helpful = sum(
        is_correct(x) or (x["r"]["status"] == "suggest" and
                          x["it"]["expect"] in [s["id"] for s in x["r"]["suggestions"]])
        for x in ins)
    return {
        "n_in": len(ins), "n_oos": len(oos),
        "precision": precision, "recall": recall,
        "f1": ratio(2 * precision * recall, precision + recall),
        "hit1": ratio(sum(x["top3"][0] == x["it"]["expect"] for x in ins), len(ins)),
        "hit3": ratio(sum(x["it"]["expect"] in x["top3"] for x in ins), len(ins)),
        "helpful": ratio(helpful, len(ins)),
        "oos_reject": ratio(sum(x["r"]["status"] == "fallback" for x in oos), len(oos)),
        "wrong_answers": answered - tp,
    }


# ------------------------------------------------------------ reporting
def print_summary(title, m):
    print(title)
    print(f"  Top-1 / Top-3 retrieval accuracy : {pct(m['hit1'])} / {pct(m['hit3'])}   (in-scope n={m['n_in']})")
    print(f"  Answer precision / recall / F1   : {pct(m['precision'])} / {pct(m['recall'])} / {pct(m['f1'])}")
    print(f"  Helpful (right answer or right suggestion): {pct(m['helpful'])}")
    print(f"  Out-of-scope rejected            : {pct(m['oos_reject'])}   (n={m['n_oos']})")
    print(f"  Wrong answers given              : {m['wrong_answers']}")


def print_by_type(rows):
    groups = defaultdict(list)
    for x in rows:
        groups[x["it"]["type"]].append(x)
    print(f"  {'type':14}{'n':>4}  {'answered ok':>12}  {'top-1':>7}")
    for t in TYPE_ORDER:
        g = groups.get(t)
        if not g:
            continue
        if t == "out-of-scope":
            ok = sum(x["r"]["status"] == "fallback" for x in g)
            print(f"  {t:14}{len(g):4}  {pct(ratio(ok, len(g))):>12}  {'(rejected)':>7}")
        else:
            ok = sum(is_correct(x) for x in g)
            top1 = sum(x["top3"][0] == x["it"]["expect"] for x in g)
            print(f"  {t:14}{len(g):4}  {pct(ratio(ok, len(g))):>12}  {pct(ratio(top1, len(g))):>7}")


def print_failures(rows):
    bad = [x for x in rows
           if (x["it"]["expect"] != OOS and not is_correct(x))
           or (x["it"]["expect"] == OOS and x["r"]["status"] == "answer")]
    print(f"\nMisses and wrong answers ({len(bad)}):")
    for x in bad:
        r, it = x["r"], x["it"]
        best = r["matched"]["id"] if r["matched"] else "-"
        print(f"  [{it['type']}] {it['q']!r}")
        print(f"      expected {it['expect']} | got status={r['status']}, "
              f"best={best}, conf={r['confidence']}")


def print_timing(rows):
    ms = sorted(x["ms"] for x in rows)
    p95 = ms[int(0.95 * (len(ms) - 1))]
    print(f"  Response time per query: mean {statistics.mean(ms):.1f} ms, "
          f"median {statistics.median(ms):.1f} ms, p95 {p95:.1f} ms, max {ms[-1]:.1f} ms")


def edge_cases(engine):
    print("\n== Edge cases (must not crash) ==")
    cases = ["", "   ", "???", "a", "!!!!!!", "x" * 500, "asdkjh qwezxc",
             "12345", "\U0001F600\U0001F600", "<script>alert(1)</script>"]
    for q in cases:
        try:
            r = engine.match(q)
            print(f"  {ascii(q[:30]):34} -> status={r['status']}, conf={r['confidence']}")
        except Exception as exc:                      # report, never hide
            print(f"  {ascii(q[:30]):34} -> CRASH: {exc!r}")


# ------------------------------------------------------------ experiments
def compare_preprocessing(items):
    print("\n== Lemmatization vs stemming (default thresholds, all queries) ==")
    print(f"  {'mode':8}{'top-1':>8}{'top-3':>8}{'precision':>11}{'recall':>9}{'F1':>8}{'oos rej.':>10}")
    for mode in ("lemma", "stem"):
        m = metrics(run(FAQEngine(mode=mode), items))
        print(f"  {mode:8}{pct(m['hit1']):>8}{pct(m['hit3']):>8}{pct(m['precision']):>11}"
              f"{pct(m['recall']):>9}{pct(m['f1']):>8}{pct(m['oos_reject']):>10}")


def tune(items):
    print("\n== Threshold tuning (dev = even-numbered queries, test = odd-numbered) ==")
    engine = FAQEngine()
    # Scores don't depend on thresholds, so cache them to make the sweep fast.
    engine._faq_scores = functools.lru_cache(maxsize=None)(engine._faq_scores)
    dev, test = items[::2], items[1::2]

    def evaluate(subset, high, low, margin):
        engine.high, engine.low, engine.margin = high, low, margin
        return metrics(run(engine, subset))

    # Step 1: HIGH and MARGIN by answer F1 (ties: more out-of-scope rejected).
    grid = []
    for high in [round(0.40 + 0.05 * i, 2) for i in range(8)]:
        for margin in [0.0, 0.03, 0.05, 0.08, 0.10]:
            m = evaluate(dev, high, LOW_THRESHOLD, margin)
            grid.append((m, high, margin))
    grid.sort(key=lambda g: (-g[0]["f1"], -g[0]["oos_reject"],
                             abs(g[1] - HIGH_THRESHOLD), abs(g[2] - MIN_MARGIN)))
    print("  Step 1, best (HIGH, MARGIN) on dev by F1:")
    for m, high, margin in grid[:5]:
        print(f"    high={high:.2f} margin={margin:.2f}  F1={pct(m['f1'])} "
              f"precision={pct(m['precision'])} recall={pct(m['recall'])} oos rej.={pct(m['oos_reject'])}")
    best_high, best_margin = grid[0][1], grid[0][2]

    # Step 2: LOW by balance of 'helpful' (in-scope) and out-of-scope rejection.
    lows = []
    for low in [0.15, 0.20, 0.25, 0.30, 0.35, 0.40]:
        if low < best_high:
            m = evaluate(dev, best_high, low, best_margin)
            lows.append(((m["helpful"] + m["oos_reject"]) / 2, low, m))
    lows.sort(key=lambda g: (-g[0], abs(g[1] - LOW_THRESHOLD)))
    print("  Step 2, LOW on dev (balance = mean of helpful and oos rejected):")
    for score, low, m in sorted(lows, key=lambda g: g[1]):
        print(f"    low={low:.2f}  balance={pct(score)} helpful={pct(m['helpful'])} oos rej.={pct(m['oos_reject'])}")
    best_low = lows[0][1]

    d = evaluate(test, HIGH_THRESHOLD, LOW_THRESHOLD, MIN_MARGIN)
    t = evaluate(test, best_high, best_low, best_margin)
    print("\n  Held-out TEST half:")
    print(f"    {'':22}{'F1':>8}{'precision':>11}{'recall':>9}{'helpful':>9}{'oos rej.':>10}")
    for label, m in ((f"current {HIGH_THRESHOLD}/{LOW_THRESHOLD}/{MIN_MARGIN}", d),
                     (f"tuned {best_high}/{best_low}/{best_margin}", t)):
        print(f"    {label:22}{pct(m['f1']):>8}{pct(m['precision']):>11}{pct(m['recall']):>9}"
              f"{pct(m['helpful']):>9}{pct(m['oos_reject']):>10}")
    print("\n  Each half has only about 56 queries, so differences of a few points are noise.")
    print("  Adopt the tuned values only if the TEST half is clearly better.")


def main():
    items = load_items()
    engine = FAQEngine()
    print(f"Loaded {len(engine.faqs)} FAQs, {len(engine.owner)} phrasings")
    check_eval_set(engine, items)

    engine.match("warm up")                      # first call loads NLTK data; don't time it
    rows = run(engine, items)

    print("\n== Overall (default thresholds: "
          f"high={HIGH_THRESHOLD}, low={LOW_THRESHOLD}, margin={MIN_MARGIN}) ==")
    print_summary("All queries", metrics(rows))
    print_timing(rows)
    print("\nBy query type:")
    print_by_type(rows)
    print_failures(rows)

    edge_cases(engine)
    compare_preprocessing(items)
    tune(items)


if __name__ == "__main__":
    main()