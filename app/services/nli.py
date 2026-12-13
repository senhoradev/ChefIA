"""NLI (inferência em linguagem natural): a resposta se sustenta na base de conhecimento?

Um modelo NLI recebe uma premissa e uma hipótese e diz se a premissa
- sustenta a hipótese (entailment),
- contradiz a hipótese (contradiction), ou
- não diz nada sobre ela (neutral).

No ChefIA a premissa são as linhas da TACO dos alimentos de uma substituição, como estão no
ChromaDB, e a hipótese é o motivo que o modelo escreveu para essa substituição.
"""

from dataclasses import dataclass
from typing import Protocol

LABELS = ("entailment", "neutral", "contradiction")


@dataclass(frozen=True)
class NLIResult:
    entailment: float
    neutral: float
    contradiction: float

    @property
    def label(self) -> str:
        return max(LABELS, key=lambda name: getattr(self, name))


class NLIModel(Protocol):
    def predict(self, premise: str, hypothesis: str) -> NLIResult: ...


class TransformersNLI:
    """Modelo NLI do Hugging Face. Carregado só na primeira avaliação."""

    def __init__(self, model_name: str, pipeline_factory=None):
        self.model_name = model_name
        self._factory = pipeline_factory or _default_pipeline
        self._pipe = None

    def predict(self, premise: str, hypothesis: str) -> NLIResult:
        if self._pipe is None:
            self._pipe = self._factory(self.model_name)
        output = self._pipe({"text": premise, "text_pair": hypothesis}, top_k=None)
        scores = {item["label"].lower(): float(item["score"]) for item in output}
        return NLIResult(*(round(scores.get(name, 0.0), 4) for name in LABELS))


def _default_pipeline(model_name: str):
    import torch
    from transformers import pipeline

    # o modelo é publicado em float16; em CPU isso é ~10x mais lento que float32, com a mesma resposta
    return pipeline("text-classification", model=model_name, dtype=torch.float32)
