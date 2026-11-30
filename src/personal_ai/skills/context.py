"""Referências a ações recentes, somente em memória e isoladas por sessão."""
from collections import OrderedDict
from dataclasses import dataclass
import re
import time
from urllib.parse import urlsplit, parse_qs

from .core import Request, Result, Status
from .intent import APP_NAMES, FOLDER_NAMES, _ascii, _entities


@dataclass(frozen=True)
class ActionContext:
    skill_id: str
    original_intent: str
    args: dict
    result: Result
    state: str
    at: float


def _clarify() -> Result:
    return Result(Status.UNAVAILABLE, "intent.ambiguous",
                  "A qual ação anterior você se refere? Diga a habilidade e o alvo.",
                  reason="context_missing_or_ambiguous")


def _video_id(result: Result) -> str | None:
    url = result.data.get("url") if isinstance(result.data, dict) else None
    if not isinstance(url, str) or urlsplit(url).hostname not in ("www.youtube.com", "youtube.com"):
        return None
    return (parse_qs(urlsplit(url).query).get("v") or [None])[0]


class SessionActionContexts:
    def __init__(self, *, ttl: float = 240, limit: int = 8, clock=time.monotonic):
        self.ttl, self.limit, self.clock = ttl, limit, clock
        self._items: OrderedDict[str, ActionContext] = OrderedDict()

    def get(self, session_id: str) -> ActionContext | None:
        context = self._items.get(session_id)
        if context and self.clock() - context.at <= self.ttl:
            return context
        self._items.pop(session_id, None)
        return None

    def clear(self, session_id: str) -> None:
        self._items.pop(session_id, None)

    def record(self, session_id: str, request: Request, result: Result,
               original_intent: str) -> None:
        self._items[session_id] = ActionContext(request.skill_id, original_intent,
                                                dict(request.args), result,
                                                result.status.value, self.clock())
        self._items.move_to_end(session_id)
        while len(self._items) > self.limit:
            self._items.popitem(last=False)

    def resolve(self, message: str, session_id: str,
                *, site_names: set[str]) -> Request | Result | None:
        plain = _ascii(message).strip().rstrip(".!? ")
        context = self.get(session_id)
        if re.search(r"\b(?:cancelar|deixa (?:pra|para) la)\b", plain):
            if context:
                self.clear(session_id)
                return Result(Status.CANCELLED, context.skill_id,
                              "Ação anterior cancelada; nenhuma nova ação foi executada.",
                              reason="user_cancelled_context")
            return None
        correction = re.search(r"\b(?:eu falei|eu quis dizer)\b", plain)
        another = bool(re.search(r"\b(?:outra|outro)\b", plain) and
                       re.search(r"\b(?:musica|procura|coloca|toca|essa nao)\b", plain))
        retry = bool(re.fullmatch(r"(?:luffy\s+)?(?:tenta|tente|tentar) novamente", plain))
        if not (correction or another or retry):
            return None
        if not context:
            return _clarify()
        if retry:
            return Request(context.skill_id, dict(context.args))
        if correction:
            tail = message[correction.end():].strip(" ,.!?")
            tail = re.split(r"[,;]|\b(?:alguma|uma)\s+música\b", tail, maxsplit=1,
                            flags=re.I)[0].strip(" ,.!?")
            tail = re.sub(r"^(?:o|a)\s+", "", tail, flags=re.I)
            repeated = re.match(r"^(.+?),\s*\1(?:\b|$)", message[correction.end():].strip(), re.I)
            if repeated:
                tail = repeated.group(1).strip()
            if context.skill_id == "music.youtube" and tail:
                return Request("music.youtube", {"term": tail})
            sites = {_ascii(name): name for name in site_names}
            matches = ([Request("site.known", {"site": x}) for x in _entities(_ascii(tail), sites)] +
                       [Request("app.open", {"app": x}) for x in _entities(_ascii(tail), APP_NAMES)] +
                       [Request("folder.open", {"folder": x}) for x in _entities(_ascii(tail), FOLDER_NAMES)])
            if len(matches) == 1:
                return matches[0]
            return _clarify()
        if another and context.skill_id == "music.youtube":
            args = {"term": context.args["term"]}
            previous = _video_id(context.result)
            if previous:
                args["exclude_video_id"] = previous
            return Request("music.youtube", args)
        return _clarify()
