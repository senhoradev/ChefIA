"""Base de conhecimento do ChefIA: a tabela TACO dentro do ChromaDB.

Cada alimento da TACO vira um documento curto (nome, categoria e valores por 100 g).
Um modelo da família BERT transforma cada documento em um vetor, e o ChromaDB guarda
esses vetores. Uma busca devolve os alimentos mais parecidos com um texto e a distância
de cada um (0 = mesmo sentido; quanto maior, mais longe).

A base é usada em três lugares:
1. guarda de domínio (camada 1): o texto do usuário está perto de algum alimento?
2. contexto do prompt: os alimentos da TACO mais próximos do pedido;
3. avaliação NLI: a linha da TACO de cada alimento citado numa substituição.

Os números da receita continuam vindo de `FoodTable` (cálculo determinístico).
A busca por vetor acha sentido parecido, não valor nutricional igual.
"""

import hashlib
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.services.nutrition import Food

COLLECTION = "taco"
BATCH = 128  # documentos enviados de uma vez ao ChromaDB


@dataclass(frozen=True)
class Chunk:
    food_id: int
    name: str
    text: str
    distance: float


class KnowledgeBase(Protocol):
    def search(self, text: str, k: int = 5) -> list[Chunk]: ...

    def document(self, food_id: int) -> str | None: ...


def food_document(food: Food) -> str:
    """O texto de um alimento como ele fica na base (e como entra no prompt)."""
    return (
        f"{food.name}. Categoria: {food.category}. Por 100 g: {food.kcal:g} kcal, "
        f"{food.protein:g} g de proteína, {food.fat:g} g de gordura, "
        f"{food.carbs:g} g de carboidratos, {food.fiber:g} g de fibra."
    )


NUTRIENTS = (
    ("protein", "proteína", "g"),
    ("fat", "gordura", "g"),
    ("kcal", "calorias", "kcal"),
    ("carbs", "carboidratos", "g"),
    ("fiber", "fibra", "g"),
)
SAME_RANGE = 0.10  # diferença de até 10% conta como "quantidade parecida"


def comparison_text(original: Food, replacement: Food) -> str:
    """As linhas da TACO de uma troca, escritas como comparações ("X tem menos gordura que Y").

    Modelos NLI pequenos não comparam números bem: com frases, eles só precisam comparar texto.
    """
    def plain(food: Food) -> str:
        return food.name.replace(",", "").lower()

    sentences = []
    for attr, word, unit in NUTRIENTS:
        before, after = getattr(original, attr), getattr(replacement, attr)
        if after < before * (1 - SAME_RANGE):
            relation = f"menos {word} que"
        elif after > before * (1 + SAME_RANGE):
            relation = f"mais {word} que"
        else:
            relation = f"quantidade parecida de {word} que"
        sentences.append(
            f"{plain(replacement).capitalize()} tem {relation} {plain(original)} "
            f"({after:g} {unit} contra {before:g} {unit} por 100 g)."
        )
    return " ".join(sentences)


def sentence_embedding(model_name: str):
    """Função de embedding do ChromaDB com um modelo sentence-transformers (família BERT)."""
    from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

    return SentenceTransformerEmbeddingFunction(model_name=model_name)


class ChromaKnowledgeBase:
    """TACO no ChromaDB. Nada é carregado até a primeira busca (o modelo leva alguns segundos)."""

    def __init__(
        self,
        foods: list[Food],
        embedding_factory,
        model_name: str,
        path: Path | None = None,
    ):
        self._foods = {f.id: f for f in foods}
        self._documents = {f.id: food_document(f) for f in foods}
        # muda quando qualquer alimento ou o texto dos documentos muda: aí a base é refeita
        self._fingerprint = hashlib.sha1("\n".join(self._documents.values()).encode()).hexdigest()[:16]
        self._embedding_factory = embedding_factory  # chamada só na primeira busca
        self._model_name = model_name
        self._path = Path(path) if path else None  # None: base só na memória (testes)
        self._collection = None
        self._lock = threading.Lock()

    def document(self, food_id: int) -> str | None:
        return self._documents.get(food_id)

    def search(self, text: str, k: int = 5) -> list[Chunk]:
        text = text.strip()
        if not text:
            return []
        result = self._ready().query(query_texts=[text], n_results=min(k, len(self._foods)))
        return [
            Chunk(
                food_id=int(food_id),
                name=self._foods[int(food_id)].name,
                text=document,
                distance=round(float(distance), 4),
            )
            for food_id, document, distance in zip(
                result["ids"][0], result["documents"][0], result["distances"][0]
            )
        ]

    def _ready(self):
        with self._lock:
            if self._collection is None:
                self._collection = self._open()
            return self._collection

    def _open(self):
        import chromadb

        if self._path:
            client = chromadb.PersistentClient(path=str(self._path))
            name = COLLECTION
        else:  # a base em memória do ChromaDB é compartilhada no processo: um nome por instância
            client = chromadb.EphemeralClient()
            name = f"{COLLECTION}-{uuid.uuid4().hex[:8]}"
        embedding = self._embedding_factory()
        metadata = {"hnsw:space": "cosine", "model": self._model_name, "fingerprint": self._fingerprint}
        collection = client.get_or_create_collection(name, embedding_function=embedding, metadata=metadata)
        stale = collection.count() != len(self._foods) or any(
            collection.metadata.get(key) != value for key, value in metadata.items()
        )
        if stale:  # base vazia, de outra versão da TACO ou de outro modelo: monta de novo
            client.delete_collection(name)
            collection = client.create_collection(name, embedding_function=embedding, metadata=metadata)
            ids = list(self._documents)
            for start in range(0, len(ids), BATCH):
                part = ids[start : start + BATCH]
                collection.add(
                    ids=[str(i) for i in part],
                    documents=[self._documents[i] for i in part],
                    metadatas=[{"name": self._foods[i].name} for i in part],
                )
        return collection
