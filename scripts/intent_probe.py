"""Teste opcional do classificador real; nenhuma habilidade é executada."""
import json
from personal_ai.cli import _no_tools
from personal_ai.config import load_settings
from personal_ai.hermes import HermesClient, read_profile_key
from personal_ai.models import LMStudioCatalog
from personal_ai.skills.catalog import build_coordinator
from personal_ai.skills.core import Request
from personal_ai.skills.semantic import classify


def main() -> int:
    settings = load_settings()
    model = LMStudioCatalog(settings.lmstudio_url).select(settings.model_preference, settings.model_id)
    client = HermesClient(settings.hermes_url, read_profile_key(settings.profile_home))
    _no_tools(settings, client)
    coordinator = build_coordinator()
    class ShapeOnly:
        def ask(self, *args, **kwargs):
            response = client.ask(*args, **kwargs)
            try:
                value = json.loads(response)
                if isinstance(value, dict):
                    print("Formato do modelo: JSON objeto; campos:", sorted(value),
                          "; intent:", value.get("intent"))
                else:
                    print("Formato do modelo: JSON não objeto")
            except ValueError:
                print("Formato do modelo: JSON inválido")
            return response
    inspected = ShapeOnly()
    cases = (("Inicie o YouTube para mim", "site.known"),
             ("Lance o VS Code", "app.open"))
    for message, expected in cases:
        result = classify(message, model.identifier, inspected, coordinator.registry,
                          coordinator.site_names)
        valid = isinstance(result, Request) and result.skill_id == expected
        print(f"{expected}: {'classificação válida' if valid else 'não classificado'}; nenhuma ação executada")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
