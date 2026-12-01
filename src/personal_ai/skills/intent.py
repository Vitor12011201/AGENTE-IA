"""Roteamento determinístico conservador do pedido atual."""
import re
import unicodedata

from .core import Request, Result, Status


def _ascii(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))


APP_NAMES = {"steam": "steam", "visual studio code": "vscode", "vs code": "vscode",
             "vscode": "vscode", "calculadora": "calculator", "bloco de notas": "notepad",
             "explorador de arquivos": "explorer", "explorador": "explorer",
             "lm studio": "lmstudio", "navegador": "browser"}
FOLDER_NAMES = {"downloads": "downloads", "documentos": "documents",
                "pasta do projeto": "project", "projeto": "project"}
BLOCKED = re.compile(r"\b(?:apagar|apaga|apague|excluir|exclui|exclua|deletar|deleta|delete|"
                     r"remover|remove|remova)\s+(?:um |uma |o |a )?(?:arquivos?|pastas?)|"
                     r"\b(?:instalar|instala|instale|desinstalar|desinstala|desinstale)\s+"
                     r"(?:um |uma |o |a )?(?:programa|aplicativo)|"
                     r"\b(?:executar|executa|execute|rodar|roda|rode)\s+"
                     r"(?:um |uma |o |a )?(?:comando|script|powershell)|"
                     r"\b(?:desligar|desliga|desligue|reiniciar|reinicia|reinicie)\s+"
                     r"(?:o )?computador|"
                     r"\b(?:enviar|envia|envie|mandar|manda|mande)\s+"
                     r"(?:uma |um |a |o )?(?:mensagem|email)|"
                     r"\b(?:desativar|desativa|desative|desligar|desliga|desligue)\s+"
                     r"(?:o |a )?(?:antivirus|firewall|seguranca|windows defender)|"
                     r"\b(?:alterar|altera|editar|edita)\s+(?:o )?registro|"
                     r"\b(?:acessar|acessa|mostrar|mostra)\s+(?:minhas? |meus? )?"
                     r"(?:senhas?|credenciais|chaves? privadas?)|"
                     r"\b(?:comprar|compra|pagar|paga|transferir|transfere)\b", re.I)
_ACTION = re.compile(r"\b(?:abre|abrir|abra|abrisse|abri|inicie|iniciar|inicia|lance|lancar|"
                     r"acessa|acessar|acesse|"
                     r"entra|entrar|entre|coloca|colocar|coloque|ponha|toca|toque|procura|"
                     r"pesquisa|mostra|mostrar|consulta|consultar|aumenta|diminui|"
                     r"silencia|muta|define|ajusta|restaura)\b")
_INFO = re.compile(r"^(?:o que (?:e|significa)|para que serve|como (?:funciona|eu faco|faco)|me (?:diga|explique) como|"
                   r"qual (?:e )?a diferenca|voce (?:abriu|ja abriu)|quando (?:voce )?abriu|"
                   r"voce (?:consegue|pode|poderia) (?:me )?(?:explicar|dizer|contar|falar))\b")
_NEGATION = re.compile(r"\b(?:nao|nunca|jamais)\s+(?:me\s+)?(?:abra|abre|abrir|"
                       r"acessa|acesse|entre|entra|coloca|coloque|toque|toca|procura|"
                       r"pesquisa|execute|executar)\b")
_METRICS = (("cpu", ("cpu", "processador")), ("ram", ("ram", "memoria")),
            ("disk", ("disco", "espaco livre", "armazenamento")),
            ("gpu", ("gpu", "placa de video", "vram")),
            ("all", ("sistema", "computador")))


def _entities(text: str, names: dict[str, str]) -> set[str]:
    return {value for alias, value in names.items()
            if re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", text)}


def _clarify(reason: str = "clarification_needed") -> Result:
    return Result(Status.UNAVAILABLE, "intent.ambiguous",
                  "Encontrei mais de uma interpretação. Qual ação e alvo você quer?",
                  reason=reason)


def _split_clauses(raw: str) -> list[str]:
    """Separa frases sem tratar pontos de siglas soletradas como fim de pedido."""
    clauses = []
    start = 0
    for boundary in re.finditer(r"(?<=[.!?;])\s+", raw):
        prefix = raw[start:boundary.start()]
        if (raw[boundary.start() - 1] == "." and
                re.search(r"(?:\b[^\W\d_]\.\s*){2,}$", prefix)):
            continue
        clauses.append(prefix)
        start = boundary.end()
    clauses.append(raw[start:])
    return clauses


def _current_clause(raw: str) -> str:
    """Analisa o último trecho que contém uma ação; cumprimentos prévios não viram alvo."""
    clauses = _split_clauses(raw)
    for clause in reversed(clauses):
        if _ACTION.search(_ascii(clause)):
            return clause
    return raw


def _direct_request(prefix: str) -> bool:
    """Reconhece a forma do pedido, independente dos cumprimentos anteriores."""
    prefix = re.sub(r"^(?:(?:luffy|lufi|mano|cara|por favor|agora)\s+)+", "", prefix)
    if not prefix:
        return True
    if re.search(r"\bvoce\s+(?:ja\s+)?(?:consegue|pode|poderia)\b", prefix):
        return True
    return bool(re.search(r"\b(?:eu queria que voce|eu gostaria que voce|"
                          r"quero que voce|preciso que voce|voce faria (?:o favor|a gentileza) de|"
                          r"seria possivel|poderia|consegue)\b", prefix))


def has_second_goal(message: str, routed: Request) -> bool:
    """Um alvo seguido de outra oração substancial precisa de planejamento conjunto."""
    if routed.skill_id not in {"site.known", "app.open", "folder.open"}:
        return False
    target = _ascii(str(next(iter(routed.args.values()), "")))
    normalized = _ascii(message)
    match = re.search(r"(?<!\w)" + re.escape(target) + r"(?!\w)", normalized)
    if not match:
        return False
    tail = normalized[match.end():]
    second = re.search(r"\be\s+(.+)", tail)
    return bool(second and len(re.findall(r"\w+", second.group(1))) >= 3)


def make_router(site_names: set[str]):
    sites = {_ascii(name): name for name in site_names}

    def route(message: str) -> Request | Result | None:
        raw = message.strip()
        clauses = _split_clauses(raw)
        full = re.sub(r"\s+", " ", re.sub(r"[.,!?;:]+", " ", _ascii(raw))).strip()
        plain = re.sub(r"\s+", " ", re.sub(r"[.,!?;:]+", " ",
                                             _ascii(_current_clause(raw)))).strip()
        plain = re.sub(r"^(?:(?:luffy|lufi|mano|cara|e e man|por favor)\s+)+", "", plain)
        if len(clauses) > 1 and (_INFO.match(_ascii(clauses[0]).strip()) or
                                 _NEGATION.search(_ascii(clauses[0]))):
            if any(_ACTION.search(_ascii(clause)) and
                   not _INFO.match(_ascii(clause).strip()) and
                   not _NEGATION.search(_ascii(clause)) for clause in clauses[1:]):
                return _clarify()
        if (_NEGATION.search(full) or _INFO.match(full) or _INFO.match(plain)
                or re.search(r'["“”]', raw) or re.match(
                    r"^(?:ele|ela|meu amigo|minha amiga|alguem)\s+(?:disse|falou|queria)\b", full)):
            return None
        if BLOCKED.search(full):
            return Result(Status.BLOCKED, "policy.blocked",
                          "Essa ação não é permitida pelo Luffy.", reason="prohibited_intent")
        if re.search(r"\b(?:execute|executar|rode|rodar)\b", full):
            return Result(Status.BLOCKED, "policy.blocked",
                          "Execução de comandos não é permitida.", reason="prohibited_intent")
        if sum(bool(_ACTION.search(_ascii(clause))) for clause in clauses) > 1:
            return _clarify()
        action = _ACTION.search(plain)
        if action and re.search(r"\be\s+(?:abre|abrir|abra|inicie|iniciar|lance|mostra|"
                                r"consulta|toca|pesquisa|procura|apaga|exclui)\b",
                                plain[action.end():]):
            return _clarify()
        metric = next((key for key, words in _METRICS if any(re.search(
            r"(?<!\w)" + re.escape(w) + r"(?!\w)", plain) for w in words)), None)
        if metric and ((action and action.group() in ("mostra", "mostrar", "consulta", "consultar"))
                       or re.match(r"^(?:qual|quanto|quanta|uso de|como esta)\b", plain)):
            return Request("system.info", {"metric": metric})
        if not action:
            if (_direct_request(plain) and (_entities(plain, sites) or
                                            _entities(plain, APP_NAMES) or
                                            _entities(plain, FOLDER_NAMES) or
                                            re.search(r"https?://", raw, re.I))):
                return Result(Status.UNAVAILABLE, "intent.unknown",
                              "Não identifiquei a ação com segurança. Pode especificar?",
                              reason="unrecognized_action")
            return None
        prefix = plain[:action.start()].strip()
        verb = action.group()
        after = plain[action.end():].strip()
        if not (_direct_request(prefix) or (verb == "abri" and "voce" in prefix
                                            and re.search(r"\b(?:pra|para) mim\b", after))):
            return _clarify("prefix_unresolved")
        if verb == "abri" and not re.search(r"\b(?:pra|para) mim\b", after):
            return None
        if re.search(r"\b(?:ou|e)\b", after) and sum(len(_entities(after, d)) for d in
                (sites, APP_NAMES, FOLDER_NAMES)) > 1:
            return _clarify()
        if verb in ("toca", "toque", "procura", "pesquisa", "coloca", "colocar", "coloque", "ponha", "abre"):
            music = re.search(r"\bmusica\b", after)
            if music or (verb in ("toca", "toque") and not _entities(after, sites)):
                term = after[music.end():].strip() if music else after
                term = re.sub(r"^(?:(?:do|da|de|o|a|uma|um)\s+)+", "", term)
                term = re.sub(r"\s+(?:por favor|pra mim|para mim|agora)$", "", term).strip()
                if not term or term in ("artista que eu indicar", "musica", "dele", "dela",
                                        "outra", "outra musica", "outro", "outro video"):
                    return _clarify()
                match = re.search(r"[\s,;.!?]+".join(re.escape(word) for word in term.split()),
                                  _ascii(raw))
                original = raw[match.start():match.end()] if match else term
                return Request("music.youtube", {"term": original})
        search = re.search(r"\bpesquisa\s+(?:no\s+)?youtube\s+por\s+(.+)", after)
        if search:
            return Request("site.search", {"term": search.group(1).strip()})
        if verb in ("abre", "abrir", "abra", "abrisse", "abri", "inicie", "iniciar", "inicia", "lance", "lancar", "acessa", "acessar",
                    "acesse", "entra", "entrar", "entre", "coloca", "colocar", "coloque", "ponha"):
            url = re.search(r"\b(?:https?://|[a-z][a-z0-9+.-]*://)\S+", raw, re.I)
            if url:
                return Request("site.url", {"url": url.group().rstrip(".!?,")})
            matches = [Request("site.known", {"site": site}) for site in _entities(after, sites)]
            matches += [Request("app.open", {"app": app}) for app in _entities(after, APP_NAMES)]
            matches += [Request("folder.open", {"folder": folder}) for folder in _entities(after, FOLDER_NAMES)]
            unique = {(m.skill_id, tuple(m.args.items())): m for m in matches}
            if len(unique) == 1:
                return next(iter(unique.values()))
            if len(unique) > 1:
                return _clarify()
            return Result(Status.UNAVAILABLE, "intent.unknown",
                          "Não reconheci um site, aplicativo ou pasta autorizada com esse nome.",
                          reason="unknown_target")
        if any(word in plain for word in ("volume", "silencia", "mudo", "desmuta", "som", "audio")):
            number = re.search(r"\b(\d{1,3})\s*%?", plain)
            return Request("volume.control", {"command": verb,
                                              "percent": int(number.group(1)) if number else None})
        return Result(Status.UNAVAILABLE, "intent.unknown",
                      "Não identifiquei uma habilidade segura para esse pedido. Pode especificar?",
                      reason="unrecognized_action")

    return route
