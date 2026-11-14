
import sys
import fastapi
import uvicorn
import sklearn
import nltk
import numpy

from nltk.corpus import stopwords, wordnet
from nltk.tokenize import word_tokenize

print("Python:", sys.version.split()[0])
print("FastAPI:", fastapi.__version__)
print("Uvicorn:", uvicorn.__version__)
print("Scikit-learn:", sklearn.__version__)
print("NLTK:", nltk.__version__)
print("NumPy:", numpy.__version__)

print("Tokenize test:", word_tokenize("Where is my order?"))
print("Stopwords loaded:", len(stopwords.words("english")))
print("WordNet test:", wordnet.synsets("order")[0].name())

print("\nAll good!")
