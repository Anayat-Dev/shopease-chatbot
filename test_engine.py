import time
from nlp.engine import FAQEngine

engine = FAQEngine()
print(f"Loaded {len(engine.faqs)} FAQs, {len(engine.owner)} phrasings\n")

TESTS = [
    ("How can I track my order?", "exact"),
    ("where is my package", "paraphrase"),
    ("wher is my ordr", "typo"),
    ("how long do refunds take", "paraphrase"),
    ("is COD available?", "slang"),
    ("I can't log in!!", "paraphrase"),
    ("do you ship overseas", "paraphrase"),
    ("what is the capital of France", "out-of-scope"),
    ("tell me a joke", "out-of-scope"),
    ("???", "empty"),
    ("", "empty"),
]

for query, kind in TESTS:
    start = time.perf_counter()
    r = engine.match(query)
    ms = (time.perf_counter() - start) * 1000
    matched = r["matched"]["question"] if r["matched"] else "-"
    print(f"[{kind:12}] {query!r}")
    print(f"   status={r['status']:8} conf={r['confidence']:.3f}  ({ms:.1f} ms)")
    print(f"   best match: {matched}")
    if r["suggestions"]:
        print("   suggestions:", [s["question"] for s in r["suggestions"]])
    print()