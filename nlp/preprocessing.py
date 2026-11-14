"""
nlp/preprocessing.py

Text preprocessing for the ShopEase FAQ chatbot.

Pipeline: entity extraction -> cleaning -> tokenization
          -> stopword removal -> lemmatization / stemming
"""

import re
from pathlib import Path

import nltk
from nltk.corpus import stopwords
from nltk.stem import PorterStemmer, WordNetLemmatizer
from nltk.tokenize import word_tokenize

# Use the NLTK data shipped inside the project (needed on read-only hosts like Vercel).
_LOCAL_NLTK_DATA = Path(__file__).resolve().parent.parent / "nltk_data"
if _LOCAL_NLTK_DATA.is_dir():
    nltk.data.path.insert(0, str(_LOCAL_NLTK_DATA))


def _ensure_nltk_data():
    """Download any missing NLTK resource (runs once at import)."""
    checks = [
        (lambda: word_tokenize("test"), ["punkt", "punkt_tab"]),
        (lambda: stopwords.words("english"), ["stopwords"]),
        (lambda: WordNetLemmatizer().lemmatize("tests"), ["wordnet", "omw-1.4"]),
    ]
    for test, packages in checks:
        try:
            test()
        except LookupError:
            for pkg in packages:
                nltk.download(pkg, quiet=True)


_ensure_nltk_data()


_lemmatizer = WordNetLemmatizer()
_stemmer = PorterStemmer()


# ---------------------------------------------------------------- entities
EMAIL_RE = re.compile(r"[\w.\-+]+@[\w\-]+(?:\.[\w\-]+)+")
ORDER_ID_RE = re.compile(r"(?:\bse-?\d{4,10}\b|#\d{4,10}\b)", re.IGNORECASE)


# ---------------------------------------------------------------- stopwords
# Keep words that change meaning ("not received", "out of stock", "10% off").
KEEP_WORDS = {"not", "no", "nor", "before", "after", "off", "out"}
# Chatty filler that carries no FAQ meaning.
EXTRA_STOPWORDS = {
    "please", "pls", "plz", "hi", "hello", "hey", "thanks", "thank",
    "kindly", "want", "need", "tell", "know", "help", "would", "could",
}
STOP_WORDS = (set(stopwords.words("english")) - KEEP_WORDS) | EXTRA_STOPWORDS


# ---------------------------------------------------------------- normalization
# Multi-word patterns (applied first, on raw lowercase text)
PHRASE_NORMALIZATION = [
    (r"\be-?mail\b", "email"),
    (r"\blog[\s-]?in\b", "login"),
    (r"\bsign[\s-]?in\b", "login"),
    (r"\bsign[\s-]?up\b", "signup"),
    (r"\bcheck[\s-]?out\b", "checkout"),
]

CONTRACTIONS = [
    (r"\bwon't\b", "will not"),
    (r"\bcan't\b", "cannot"),
    (r"\bshan't\b", "shall not"),
    (r"n't\b", " not"),

    (r"'re\b", " are"),
    (r"'ve\b", " have"),
    (r"'ll\b", " will"),
    (r"'d\b", " would"),
    (r"'m\b", " am"),
    (r"'s\b", ""),
]


# Single-word fixes: apostrophe-less contractions, slang, spelling variants,
# and domain synonyms. Values may contain spaces.
WORD_NORMALIZATION = {
    "cant": "cannot", "dont": "do not", "wont": "will not",
    "didnt": "did not", "doesnt": "does not", "isnt": "is not",
    "wasnt": "was not", "havent": "have not", "hasnt": "has not",
    "arent": "are not", "couldnt": "could not", "wouldnt": "would not",
    "im": "i am",
    "cancelled": "cancel", "canceled": "cancel", "cancelling": "cancel",
    "colour": "color", "colours": "color",
    "parcel": "package", "parcels": "package", "pkg": "package",
    "cod": "cash delivery",
    "acct": "account", "pwd": "password",
    "register": "signup", "registration": "signup",
    "ur": "your", "msg": "message", "asap": "urgent",
}


# ---------------------------------------------------------------- functions
def extract_entities(text):
    """Pull structured entities (order IDs, emails) from the raw message."""
    text = text or ""
    return {
        "order_ids": ORDER_ID_RE.findall(text),

        "emails": EMAIL_RE.findall(text),
    }


def clean_text(text):
    """Lowercase, mask entities, normalize phrases/contractions, strip punctuation."""
    if not text or not str(text).strip():
        return ""
    text = str(text).replace("\u2019", "'").replace("\u2018", "'").lower()

    # Entities are extracted separately, so mask them out of the text
    text = EMAIL_RE.sub(" ", text)
    text = ORDER_ID_RE.sub(" ", text)

    for pattern, repl in PHRASE_NORMALIZATION:
        text = re.sub(pattern, repl, text)
    for pattern, repl in CONTRACTIONS:
        text = re.sub(pattern, repl, text)

    text = re.sub(r"[^a-z0-9\s]", " ", text)
    words = [WORD_NORMALIZATION.get(w, w) for w in text.split()]
    return " ".join(" ".join(words).split())


def tokenize(text):
    """Split cleaned text into word tokens (NLTK)."""
    return word_tokenize(text) if text else []


def remove_stopwords(tokens):
    """Drop stopwords and single letters (digits are kept)."""
    return [t for t in tokens if t not in STOP_WORDS and (len(t) > 1 or t.isdigit())]


def lemmatize_tokens(tokens):
    """Reduce words to dictionary form. Verb pass first, then noun pass,
    so 'shipping'->'ship', 'orders'->'order', 'delivered'->'deliver'."""
    out = []
    for t in tokens:
        lemma = _lemmatizer.lemmatize(t, pos="v")
        out.append(_lemmatizer.lemmatize(lemma, pos="n"))
    return out


def stem_tokens(tokens):
    """Porter stemming (kept for the stemming-vs-lemmatization comparison)."""
    return [_stemmer.stem(t) for t in tokens]


def preprocess(text, mode="lemma"):
    """Full pipeline. mode: 'lemma' (default), 'stem' or 'none'. Returns a token list."""
    tokens = remove_stopwords(tokenize(clean_text(text)))
    if mode == "lemma":
        return lemmatize_tokens(tokens)
    if mode == "stem":
        return stem_tokens(tokens)
    if mode == "none":
        return tokens
    raise ValueError("mode must be 'lemma', 'stem' or 'none'")


def preprocess_to_string(text, mode="lemma"):
    """Same as preprocess() but returns one space-joined string (what TF-IDF needs)."""
    return " ".join(preprocess(text, mode))