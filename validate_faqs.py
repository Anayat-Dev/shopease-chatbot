import json
from collections import Counter
from pathlib import Path

DATA_PATH = Path(__file__).parent / "data" / "faqs.json"
REQUIRED = ["id", "category", "question", "answer", "variants"]

with open(DATA_PATH, encoding="utf-8") as f:
    data = json.load(f)

faqs = data["faqs"]
errors, warnings = [], []
seen_ids = set()
variant_owner = {}

for faq in faqs:
    for key in REQUIRED:
        if key not in faq or not faq[key]:
            errors.append(f"{faq.get('id', '?')}: missing or empty '{key}'")
    if faq["id"] in seen_ids:
        errors.append(f"{faq['id']}: duplicate id")
    seen_ids.add(faq["id"])
    if len(faq["variants"]) < 3:
        warnings.append(f"{faq['id']}: fewer than 3 variants")
    for v in faq["variants"]:
        key = v.lower().strip()
        if key in variant_owner and variant_owner[key] != faq["id"]:
            warnings.append(f"Variant '{v}' used in {variant_owner[key]} and {faq['id']}")
        variant_owner[key] = faq["id"]

print(f"Store: {data['store']}")
print(f"Total FAQs: {len(faqs)}")

print(f"Total phrasings (questions + variants): {sum(1 + len(f['variants']) for f in faqs)}")
print("\nFAQs per category:")
for cat, n in Counter(f["category"] for f in faqs).items():
    print(f"  {cat}: {n}")

print(f"\nErrors: {len(errors)}")
for e in errors:
    print("  ERROR:", e)
print(f"Warnings: {len(warnings)}")
for w in warnings:
    print("  WARN:", w)

print("\nDataset OK." if not errors else "\nFix the errors above.")