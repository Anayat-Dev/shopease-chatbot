
import nltk

PACKAGES = ["punkt", "punkt_tab", "stopwords", "wordnet", "omw-1.4"]

for pkg in PACKAGES:
    nltk.download(pkg)

print("\nNLTK setup complete.")
