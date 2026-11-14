"""
prepare_nltk_data.py
Copies the NLTK data this project needs into ./nltk_data so it ships with the
deployment (Vercel's file system is read-only, so nothing can be downloaded there).
Run once locally:  python prepare_nltk_data.py
"""
import os
import shutil
from pathlib import Path

import nltk

ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "nltk_data"

# English only where a package holds many languages, to keep the bundle small.
RESOURCES = [
    "tokenizers/punkt_tab/english",
    "corpora/stopwords",
    "corpora/wordnet",
    "corpora/omw-1.4",
]


def folder_mb(path):
    total = sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())
    return total / (1024 * 1024)


def copy_resource(resource):
    for base in nltk.data.path:
        folder = Path(base) / resource
        archive = Path(base) / (resource + ".zip")
        if folder.is_dir():
            dest = TARGET / resource
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(folder, dest)
            return f"copied    {resource}  ({folder_mb(dest):.1f} MB)"
        if archive.is_file():
            dest = TARGET / (resource + ".zip")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(archive, dest)
            return f"copied    {resource}.zip  ({dest.stat().st_size / (1024 * 1024):.1f} MB)"
    return f"MISSING   {resource}  (searched {len(nltk.data.path)} folders; run python setup_nltk.py first)"

def verify():
    """Reload NLTK using ONLY the local folder, the way Vercel will."""
    nltk.data.path[:] = [str(TARGET)]
    from nltk.corpus import stopwords
    from nltk.stem import WordNetLemmatizer
    from nltk.tokenize import word_tokenize

    assert word_tokenize("Where is my order?") == ["Where", "is", "my", "order", "?"]
    assert len(stopwords.words("english")) > 100
    assert WordNetLemmatizer().lemmatize("orders", pos="n") == "order"


if __name__ == "__main__":
    TARGET.mkdir(exist_ok=True)
    for resource in RESOURCES:
        print(copy_resource(resource))
    try:
        verify()
        print(f"\nVerified using only ./nltk_data. Total size: {folder_mb(TARGET):.1f} MB")
    except Exception as exc:
        print("\nVERIFY FAILED:", repr(exc))