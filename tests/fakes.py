"""Peças falsas e determinísticas para testar sem baixar modelos nem chamar a rede."""

import hashlib

import numpy as np
from chromadb.api.types import EmbeddingFunction

from app.services.knowledge import Chunk
from app.services.nli import NLIResult
from app.services.nutrition import tokens

DIM = 64


class WordEmbedding(EmbeddingFunction):
    """Vetor de palavras: textos com palavras em comum ficam perto (no lugar do BERT)."""

    def __init__(self):
        pass

    def __call__(self, input):
        vectors = []
        for text in input:
            vector = np.zeros(DIM, dtype=np.float32)
            for word in tokens(text):
                vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
            vector[0] += 0.01  # nunca o vetor zero
            vectors.append(vector)
        return vectors

    @staticmethod
    def name():
        return "fake-words"

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return WordEmbedding()


class FakeKnowledge:
    """Base que devolve sempre os mesmos trechos (a distância decide o que passa)."""

    def __init__(self, chunks: list[Chunk] | None = None):
        self.chunks = chunks or []
        self.queries: list[str] = []

    def search(self, text: str, k: int = 5) -> list[Chunk]:
        self.queries.append(text)
        return self.chunks[:k]

    def document(self, food_id: int) -> str | None:
        return next((c.text for c in self.chunks if c.food_id == food_id), None)


class FakeJudge:
    """Camada 2 falsa: recusa os textos que contêm uma das palavras proibidas."""

    def __init__(self, refuse_words=("piada", "imposto")):
        self.refuse_words = refuse_words
        self.calls: list[str] = []

    def is_in_domain(self, text: str) -> bool:
        self.calls.append(text)
        return not any(word in text.lower() for word in self.refuse_words)


class FakeNLI:
    """NLI falso: a palavra "menos" é sustentada, "mais" é contradita, o resto é neutro."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def predict(self, premise: str, hypothesis: str) -> NLIResult:
        self.calls.append((premise, hypothesis))
        text = hypothesis.lower()
        if "menos" in text:
            return NLIResult(0.9, 0.05, 0.05)
        if "mais" in text:
            return NLIResult(0.05, 0.05, 0.9)
        return NLIResult(0.1, 0.8, 0.1)


def near(name: str, distance: float, food_id: int = 1) -> Chunk:
    return Chunk(food_id=food_id, name=name, text=f"{name}. Categoria: teste.", distance=distance)
