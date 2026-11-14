"""
nlp/engine.py
Retrieval engine for the ShopEase FAQ chatbot.

Word TF-IDF (lemmatized)  +  char n-gram TF-IDF (typo tolerant)
-> cosine similarity against every FAQ phrasing
-> best score per FAQ -> optional context boost -> confidence + margin decision.
"""
import json
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from nlp.preprocessing import clean_text, extract_entities, preprocess_to_string

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "faqs.json"

# Starting values. They are tuned with real measurements in Phase 11.
WORD_WEIGHT = 0.6
CHAR_WEIGHT = 0.4
HIGH_THRESHOLD = 0.55    # at or above: confident answer
LOW_THRESHOLD = 0.25     # below: fallback
MIN_MARGIN = 0.05        # top score must beat the runner-up by this much
CONTEXT_BOOST = 0.12     # follow-ups only: bonus for the last topic's category
CONTEXT_FLOOR = 0.15     # ...and only for FAQs that already score at least this


class FAQEngine:
    def __init__(self, faq_path=DATA_PATH, word_weight=WORD_WEIGHT,
                 char_weight=CHAR_WEIGHT, high=HIGH_THRESHOLD,
                 low=LOW_THRESHOLD, margin=MIN_MARGIN,
                 context_boost=CONTEXT_BOOST, context_floor=CONTEXT_FLOOR,
mode="lemma"):
        with open(faq_path, encoding="utf-8") as f:
            self.faqs = json.load(f)["faqs"]

        self.word_weight, self.char_weight = word_weight, char_weight
        self.high, self.low, self.margin = high, low, margin
        self.context_boost, self.context_floor = context_boost, context_floor
        self.mode = mode

        self.index_of = {faq["id"]: i for i, faq in enumerate(self.faqs)}
        self.category_of = np.array([faq["category"] for faq in self.faqs])

        # One row per phrasing (question + variants), remembering its FAQ.
        phrases, owner = [], []
        for i, faq in enumerate(self.faqs):
            for text in [faq["question"]] + faq["variants"]:
                phrases.append(text)
                owner.append(i)
        self.owner = np.array(owner)

        self.word_vec = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
        self.char_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5),
                                        sublinear_tf=True)
        self.word_matrix = self.word_vec.fit_transform(
    [preprocess_to_string(p, self.mode) for p in phrases])
        self.char_matrix = self.char_vec.fit_transform(
            [clean_text(p) for p in phrases])
        

    # ------------------------------------------------------------ scoring
    def _faq_scores(self, query, context_id=None):
        """One combined similarity score per FAQ (best phrasing wins).
        If context_id is a known FAQ id, FAQs in its category that already
        show some similarity get a small bonus (used for follow-ups)."""
        w = cosine_similarity(
    self.word_vec.transform([preprocess_to_string(query, self.mode)]),
    self.word_matrix)[0]
        c = cosine_similarity(
            self.char_vec.transform([clean_text(query)]),
            self.char_matrix)[0]
        phrase_scores = self.word_weight * w + self.char_weight * c

        faq_scores = np.zeros(len(self.faqs))
        np.maximum.at(faq_scores, self.owner, phrase_scores)

        if context_id in self.index_of:
            category = self.category_of[self.index_of[context_id]]
            eligible = (self.category_of == category) & (faq_scores >= self.context_floor)
            faq_scores[eligible] += self.context_boost
            faq_scores = np.minimum(faq_scores, 1.0)
        return faq_scores

    def _summary(self, idx, score):
        faq = self.faqs[idx]
        return {"id": faq["id"], "question": faq["question"],
                "category": faq["category"], "score": round(float(score), 3)}

    # ------------------------------------------------------------ main API
    def match(self, query, top_k=3, context_id=None):
        """
        Returns a dict with:
          status          : 'answer' | 'suggest' | 'fallback' | 'empty'
          confidence      : top score (0-1)
          answer          : FAQ answer text (status == 'answer' only)
          matched         : the best FAQ (id, question, category, score)
          suggestions     : other likely questions
          entities        : order ids / emails found in the message
          context_applied : True if a valid context_id was used for boosting
        """
        entities = extract_entities(query)
        result = {"status": "empty", "confidence": 0.0, "answer": None,
                  "matched": None, "suggestions": [], "entities": entities,
                  "context_applied": False}

        if not clean_text(query):
            return result

        scores = self._faq_scores(query, context_id)
        result["context_applied"] = context_id in self.index_of
        order = np.argsort(scores)[::-1]
        best, second = order[0], order[1]
        top = float(scores[best])
        gap = top - float(scores[second])

        result["confidence"] = round(top, 3)
        result["matched"] = self._summary(best, top)

        if top >= self.high and gap >= self.margin:
            result["status"] = "answer"
            result["answer"] = self.faqs[best]["answer"]
            # related: same category first, ranked by score
            same_cat = [i for i in order[1:]
                        if self.faqs[i]["category"] == self.faqs[best]["category"]]
            result["suggestions"] = [self._summary(i, scores[i])
                                     for i in same_cat[:top_k]]
        elif top >= self.low:
            result["status"] = "suggest"      # "Did you mean...?"
            result["suggestions"] = [self._summary(i, scores[i])
                                     for i in order[:top_k]]
        else:
            result["status"] = "fallback"
        return result