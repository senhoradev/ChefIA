import json
from pathlib import Path

from app.schemas.recipe import CookingGuideline, Equipment, EquipmentOut


class EquipmentCatalog:
    def __init__(self, data: dict):
        self._data = {k: v for k, v in data.items() if not k.startswith("_")}

    @classmethod
    def from_json(cls, path: Path) -> "EquipmentCatalog":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def label(self, equipment: Equipment) -> str:
        return self._data[equipment.value]["label"]

    def notes(self, equipment: Equipment) -> list[str]:
        return list(self._data[equipment.value]["notes"])

    def list_all(self) -> list[EquipmentOut]:
        return [
            EquipmentOut(
                id=Equipment(key),
                label=value["label"],
                notes=value["notes"],
                guidelines=[CookingGuideline(**g) for g in value["guidelines"]],
            )
            for key, value in self._data.items()
        ]

    def time_bounds(self, equipment: Equipment) -> tuple[int, int]:
        """Menor e maior tempo de cocção do manual, entre todos os alimentos do equipamento."""
        ranges = [g["minutes"] for g in self._data[equipment.value]["guidelines"]]
        return min(r[0] for r in ranges), max(r[1] for r in ranges)

    def temperature_bounds(self, equipment: Equipment) -> tuple[int, int] | None:
        """Faixa de temperatura do manual, ou None se o equipamento trabalha por pressão."""
        temps = [
            g["temperature_c"]
            for g in self._data[equipment.value]["guidelines"]
            if g.get("temperature_c")
        ]
        if not temps:
            return None
        return min(t[0] for t in temps), max(t[1] for t in temps)

    def as_prompt_text(self, equipment: Equipment) -> str:
        info = self._data[equipment.value]
        lines = [f"Equipamento: {info['label']}"]
        lines += [f"- {note}" for note in info["notes"]]
        for g in info["guidelines"]:
            low, high = g["minutes"]
            setting = (
                f"{g['temperature_c'][0]}-{g['temperature_c'][1]} °C"
                if g.get("temperature_c")
                else f"pressão {g.get('pressure', 'alta')}"
            )
            lines.append(
                f"- {g['food']}: {setting}, {low}-{high} min. {g['tips']}"
            )
        return "\n".join(lines)
