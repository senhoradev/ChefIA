"""Guarda de domínio: decide se um texto livre do usuário é sobre receitas e alimentos.

Camada 1 (BERT + ChromaDB): o texto vira um vetor e é comparado com a TACO.
Se nem o alimento mais próximo está perto o bastante, o pedido é recusado sem chamar o modelo.
É rápida e local, e serve para barrar o que está claramente fora do assunto.

Camada 2 (Gemini): uma pergunta curta ao modelo, que responde só {"resposta": "sim"} ou
{"resposta": "não"}. Pega os casos que a camada 1 deixou passar.

Os ingredientes não passam por aqui: cada um já precisa existir na TACO.
"""

from collections import OrderedDict
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol

from app.services.knowledge import KnowledgeBase

REFUSAL = (
    "O ChefIA só trata de receitas, ingredientes e metas de proteína e calorias. "
    "Reescreva o pedido falando da receita que você quer adaptar."
)
CACHE_SIZE = 256  # textos já julgados pela camada 2


class DomainJudge(Protocol):
    def is_in_domain(self, text: str) -> bool: ...


@dataclass
class GuardResult:
    allowed: bool
    layer: str | None = None  # "bert" ou "gemini" quando recusado
    distance: float | None = None  # distância até o alimento mais próximo da TACO
    nearest: str | None = None
    elapsed_ms: float = 0.0


class DomainGuard:
    def __init__(self, knowledge: KnowledgeBase, judge: DomainJudge | None, max_distance: float):
        self.knowledge = knowledge
        self.judge = judge  # None: só a camada 1
        self.max_distance = max_distance
        self._verdicts: OrderedDict[str, bool] = OrderedDict()

    def check(self, text: str) -> GuardResult:
        start = perf_counter()
        result = self._check(text)
        result.elapsed_ms = round((perf_counter() - start) * 1000, 1)
        return result

    def _check(self, text: str) -> GuardResult:
        nearest = self.knowledge.search(text, k=1)
        distance = nearest[0].distance if nearest else None
        name = nearest[0].name if nearest else None
        if distance is None or distance > self.max_distance:
            return GuardResult(False, "bert", distance, name)
        if self.judge and not self._judge(text):
            return GuardResult(False, "gemini", distance, name)
        return GuardResult(True, None, distance, name)

    def _judge(self, text: str) -> bool:
        key = " ".join(text.lower().split())
        if key in self._verdicts:
            self._verdicts.move_to_end(key)
            return self._verdicts[key]
        verdict = self.judge.is_in_domain(text)
        self._verdicts[key] = verdict
        while len(self._verdicts) > CACHE_SIZE:
            self._verdicts.popitem(last=False)
        return verdict
