from nlp.preprocessing import clean_text, preprocess, extract_entities

SAMPLES = [
    "Where is my order?",
    "How can I track my order SE-123456?",
    "I can't log in!!",
    "Can you please tell me how long refunds take?",
    "Is COD available?",
    "I didn't get my parcel!",
]

for s in SAMPLES:
    print("Original :", s)
    print("Cleaned  :", clean_text(s))
    print("Lemma    :", preprocess(s))
    print("Stem     :", preprocess(s, mode="stem"))
    print()

print("Entities :", extract_entities("My order SE-123456 hasn't arrived, mail me at john@mail.com"))
print("Empty    :", preprocess(""), preprocess(None), preprocess("   ???   "))