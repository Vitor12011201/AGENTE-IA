"""Sonda opcional e sem acao para saida estruturada do modelo local."""
import json
import uuid

from personal_ai.cli import _no_tools
from personal_ai.config import load_settings
from personal_ai.hermes import HermesClient, read_profile_key
from personal_ai.models import LMStudioCatalog


def main() -> int:
    settings = load_settings()
    model = LMStudioCatalog(settings.lmstudio_url).select(settings.model_preference, settings.model_id)
    client = HermesClient(settings.hermes_url, read_profile_key(settings.profile_home))
    _no_tools(settings, client)
    answer = client.ask("Selecione a habilidade para: abre o YouTube.", model.identifier,
                        session_id="luffy-skill-probe-" + uuid.uuid4().hex,
                        system_prompt='Responda somente JSON: {"skill_id":"site.known","site":"youtube"}. '
                                      "Nao execute ferramentas nem afirme que abriu algo.")
    try:
        parsed = json.loads(answer)
    except ValueError:
        print("Sonda de selecao estruturada: JSON invalido; nenhuma acao executada.")
        return 0
    valid = (isinstance(parsed, dict) and set(parsed) == {"skill_id", "site"}
             and parsed["skill_id"] == "site.known" and parsed["site"] == "youtube")
    print(f"Sonda de selecao estruturada: {'valida' if valid else 'schema ou valores invalidos'}; "
          "nenhuma acao executada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
