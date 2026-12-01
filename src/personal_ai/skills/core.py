"""Registro, politica, confirmacao por turno e auditoria sem parametros privados."""
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import sqlite3
import time
from typing import Callable

from ..config import ROOT
from ..web import ResearchRequest


class Permission(str, Enum):
    READ_ONLY = "READ_ONLY"
    SAFE_ACTION = "SAFE_ACTION"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    BLOCKED = "BLOCKED"


class Status(str, Enum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    UNAVAILABLE = "UNAVAILABLE"
    BLOCKED = "BLOCKED"
    PENDING = "PENDING"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


@dataclass(frozen=True)
class Result:
    status: Status
    skill_id: str
    message: str
    data: dict = field(default_factory=dict)
    reason: str = ""


@dataclass(frozen=True)
class Request:
    skill_id: str
    args: dict


@dataclass(frozen=True)
class Skill:
    identifier: str
    name: str
    description: str
    category: str
    risk: str
    permission: Permission
    parameters: dict[str, str]
    dependencies: tuple[str, ...]
    timeout: float
    available: Callable[[], tuple[bool, str]]
    validate: Callable[[dict], dict]
    execute: Callable[[dict], Result]
    preview: Callable[[dict], str]


class Registry:
    def __init__(self):
        self._skills: dict[str, Skill] = {}

    def register(self, skill: Skill) -> None:
        if skill.identifier in self._skills:
            raise ValueError("Habilidade duplicada")
        self._skills[skill.identifier] = skill

    def get(self, identifier: str) -> Skill | None:
        return self._skills.get(identifier)

    def list(self) -> list[Skill]:
        return list(self._skills.values())


class PermissionManager:
    """Politica fixa de capacidades, independente do modelo e do catalogo local."""
    POLICY = {
        "site.known": Permission.SAFE_ACTION,
        "site.url": Permission.CONFIRMATION_REQUIRED,
        "site.search": Permission.SAFE_ACTION,
        "music.youtube": Permission.SAFE_ACTION,
        "app.open": Permission.SAFE_ACTION,
        "folder.open": Permission.SAFE_ACTION,
        "system.info": Permission.READ_ONLY,
        "volume.control": Permission.SAFE_ACTION,
    }

    def decision(self, skill: Skill) -> Permission:
        expected = self.POLICY.get(skill.identifier, Permission.BLOCKED)
        return expected if skill.permission == expected else Permission.BLOCKED


class ActivityLog:
    def __init__(self, path: Path = ROOT / "data" / "luffy" / "activity.sqlite3"):
        self.path = Path(path)

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY, "
                   "occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, skill_id TEXT NOT NULL, "
                   "status TEXT NOT NULL, duration_ms INTEGER NOT NULL, reason TEXT NOT NULL, "
                   "confirmed INTEGER NOT NULL)")
        return db

    def record(self, result: Result, duration_ms: int, *, reason: str = "", confirmed: bool = False):
        # Nunca grava parametros, URL, termo de busca, titulo, historico ou texto do usuario.
        db = self._connect()
        try:
            with db:
                db.execute("INSERT INTO activity(skill_id,status,duration_ms,reason,confirmed) "
                           "VALUES(?,?,?,?,?)", (result.skill_id, result.status.value,
                                                 max(0, int(duration_ms)), reason[:80], int(confirmed)))
        finally:
            db.close()

    def list(self, limit: int = 20) -> list[tuple]:
        db = self._connect()
        try:
            return db.execute("SELECT occurred_at,skill_id,status,duration_ms,reason,confirmed "
                              "FROM activity ORDER BY id DESC LIMIT ?", (min(max(limit, 1), 100),)).fetchall()
        finally:
            db.close()


class Coordinator:
    def __init__(self, registry: Registry, route: Callable[[str], Request | Result | None],
                 audit: ActivityLog, *, clock=time.monotonic, confirmation_seconds: float = 90,
                 on_executing=None, trace=None):
        self.registry, self.route, self.audit = registry, route, audit
        self.permissions = PermissionManager()
        self.clock = clock
        self.confirmation_seconds = confirmation_seconds
        self.on_executing = on_executing or (lambda: None)
        self.trace = trace or (lambda event, details: None)
        self.pending: tuple[Skill, dict, float] | None = None
        self.last_request: Request | None = None

    def _record(self, result: Result, started: float, *, reason: str = "", confirmed=False,
                executed=False) -> Result:
        try:
            self.audit.record(result, int((self.clock() - started) * 1000), reason=reason,
                              confirmed=confirmed)
        except (OSError, sqlite3.Error):
            if executed:
                result = Result(Status.FAILURE, result.skill_id,
                                "Não consegui registrar o resultado. A ação pode ter ocorrido; confira antes de repetir.")
            else:
                result = Result(Status.UNAVAILABLE, result.skill_id,
                                "Auditoria indisponível; nenhuma ação foi executada.")
        self.trace("result", {"skill": result.skill_id, "status": result.status.value,
                              "reason": result.reason or reason, "executed": executed})
        return result

    def _execute(self, skill: Skill, args: dict, started: float, *, confirmed: bool) -> Result:
        try:
            self.audit.record(Result(Status.PENDING, skill.identifier, ""), 0,
                              reason="execution_started", confirmed=confirmed)
        except (OSError, sqlite3.Error):
            self.trace("result", {"skill": skill.identifier, "status": Status.UNAVAILABLE.value,
                                  "reason": "audit_unavailable", "executed": False})
            return Result(Status.UNAVAILABLE, skill.identifier,
                          "Auditoria indisponível; ação não executada.")
        self.on_executing()
        self.trace("execution", {"skill": skill.identifier, "confirmed": confirmed})
        try:
            result = skill.execute(args)
            if not isinstance(result, Result) or result.skill_id != skill.identifier:
                raise RuntimeError("Resultado de habilidade invalido")
        except TimeoutError:
            result = Result(Status.TIMEOUT, skill.identifier, "A operacao excedeu o tempo limite.")
        except Exception as exc:
            result = Result(Status.FAILURE, skill.identifier, "Nao consegui concluir a acao.")
            return self._record(result, started, reason=type(exc).__name__, confirmed=confirmed,
                                executed=True)
        return self._record(result, started, reason=result.reason or (
                            result.status.value if result.status != Status.SUCCESS else ""),
                            confirmed=confirmed, executed=True)

    def handle(self, message: str, *, semantic=None, contextual: Request | Result | None = None,
               plan_on_none: bool = False,
               review_action=None) -> Result | ResearchRequest | None:
        started = self.clock()
        self.last_request = None
        if self.pending:
            self.trace("confirmation", {"state": "pending_response"})
            skill, args, expires = self.pending
            self.last_request = Request(skill.identifier, dict(args))
            self.pending = None
            if started >= expires:
                return self._record(Result(Status.TIMEOUT, skill.identifier,
                                           "A confirmacao expirou. Repita o pedido para tentar de novo."),
                                    started, reason="confirmation_expired")
            answer = message.casefold().strip(" .!?")
            if answer in ("confirmar acao", "confirmar ação", "confirmar a acao", "confirmar a ação",
                          "luffy, confirmar ação", "luffy, confirmar acao"):
                return self._execute(skill, args, started, confirmed=True)
            return self._record(Result(Status.CANCELLED, skill.identifier,
                                       "Acao cancelada. Repita o pedido se quiser tentar novamente."),
                                started, reason="confirmation_cancelled")
        routed = contextual if contextual is not None else self.route(message)
        self.trace("contextual" if contextual is not None else "deterministic",
                   {"decision": repr(routed)})
        should_plan = (
            isinstance(routed, Request) and review_action is not None and review_action(routed)
            or isinstance(routed, Result) and (
                routed.skill_id == "intent.unknown"
                or plan_on_none and routed.reason == "prefix_unresolved")
            or routed is None and plan_on_none)
        if semantic is not None and should_plan:
            self.trace("semantic", {"state": "started"})
            routed = semantic(message, self.registry)
            self.trace("semantic", {"decision": repr(routed)})
        if routed is None:
            self.trace("conventional_chat", {"reason": "no_action_intent"})
            return None
        if isinstance(routed, ResearchRequest):
            self.trace("research_selected", {"topic": routed.topic})
            return routed
        if isinstance(routed, Result):
            self.trace("action_unresolved", {"skill": routed.skill_id,
                                             "reason": routed.reason})
            return self._record(routed, started, reason=routed.reason or routed.status.value)
        skill = self.registry.get(routed.skill_id)
        self.trace("skill_selected", {"skill": routed.skill_id})
        if skill is None:
            return self._record(Result(Status.BLOCKED, routed.skill_id,
                                       "Habilidade nao autorizada."), started, reason="unknown_skill")
        permission = self.permissions.decision(skill)
        self.trace("permission", {"skill": skill.identifier, "decision": permission.value})
        if permission == Permission.BLOCKED:
            return self._record(Result(Status.BLOCKED, skill.identifier,
                                       "Essa acao nao e permitida."), started, reason="policy_blocked")
        try:
            args = skill.validate(routed.args)
            self.last_request = Request(skill.identifier, dict(args))
            self.trace("validation", {"skill": skill.identifier, "valid": True,
                                      "arguments": args})
        except (ValueError, TypeError) as exc:
            self.trace("validation", {"skill": skill.identifier, "valid": False,
                                      "reason": type(exc).__name__})
            return self._record(Result(Status.BLOCKED, skill.identifier,
                                       "Parametros invalidos ou fora da politica."),
                                started, reason=type(exc).__name__)
        try:
            available, reason = skill.available()
        except (OSError, ValueError):
            available, reason = False, "nao foi possivel verificar a dependencia"
        if not available:
            return self._record(Result(Status.UNAVAILABLE, skill.identifier,
                                       f"Habilidade indisponivel: {reason}"),
                                started, reason="dependency_unavailable")
        if permission == Permission.CONFIRMATION_REQUIRED:
            self.pending = (skill, args, started + self.confirmation_seconds)
            result = self._record(Result(Status.PENDING, skill.identifier,
                                         f"Confirme a acao: {skill.preview(args)}. "
                                         "Diga 'confirmar acao' em um novo turno ou 'cancelar'."),
                                  started, reason="awaiting_confirmation")
            if result.status != Status.PENDING:
                self.pending = None
            return result
        return self._execute(skill, args, started, confirmed=False)
