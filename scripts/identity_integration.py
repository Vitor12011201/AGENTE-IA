"""Integracao opcional real com dois processos e banco sintetico isolado."""
import argparse
import sqlite3
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

from personal_ai.config import ROOT, load_settings
from personal_ai.conversation import LuffyConversation
from personal_ai.hermes import HermesClient, read_profile_key
from personal_ai.launcher import run_with_gateway
from personal_ai.memory import SQLiteMemoryStore
from personal_ai.models import LMStudioCatalog
from personal_ai.sessions import SQLiteSessionStore


def child(phase: str, db_path: Path, marker: str) -> int:
    memories = SQLiteMemoryStore(db_path)
    sessions = SQLiteSessionStore(db_path)
    if phase == "save":
        sessions.current()
        memories.add("fact", "marcador ficticio de teste", marker)
        return 0
    settings = load_settings()
    model = LMStudioCatalog(settings.lmstudio_url).select(settings.model_preference, settings.model_id)
    client = HermesClient(settings.hermes_url, read_profile_key(settings.profile_home))
    from personal_ai.cli import _no_tools
    _no_tools(settings, client)
    sid = sessions.new() if phase == "recover" else sessions.current()
    app = LuffyConversation(client, memories)
    if phase == "resume":
        ephemeral = "onda-" + marker.removeprefix("farol-")
        answer = app.ask("Qual e a palavra temporaria desta conversa? Responda apenas com ela.",
                         model.identifier, session_id=sid, timeout=180)
        if ephemeral.casefold() not in answer.casefold():
            state_db = settings.profile_home / "state.db"
            with sqlite3.connect(f"file:{state_db}?mode=ro", uri=True) as db:
                count = db.execute("SELECT COUNT(*) FROM messages WHERE session_id=?", (sid,)).fetchone()[0]
                source = db.execute("SELECT COUNT(*) FROM messages WHERE session_id=? AND role='user' "
                                    "AND content LIKE ?", (sid, f"%{ephemeral}%")).fetchone()[0]
            raise RuntimeError("Continuidade nao demonstrada: "
                               f"mensagens_na_sessao={count}, pedido_temporario_presente={bool(source)}, "
                               f"sufixo_na_resposta={marker[-8:].casefold() in answer.casefold()}, "
                               f"onda_na_resposta={'onda' in answer.casefold()}, "
                               f"farol_na_resposta={'farol' in answer.casefold()}")
        print("Integracao real: continuidade da sessao apos novo reinicio: OK")
        return 0
    identity = app.ask("Quem e voce? Responda em uma frase.", model.identifier,
                       session_id=sid, timeout=180)
    if "luffy" not in identity.casefold():
        raise RuntimeError("O modelo nao se apresentou como Luffy")
    answer = app.ask("Qual e o marcador ficticio de teste? Responda apenas com o valor.",
                     model.identifier, session_id=sid, timeout=180)
    if marker.casefold() not in answer.casefold():
        raise RuntimeError("O modelo nao recuperou o marcador da nova sessao")
    ephemeral = "onda-" + marker.removeprefix("farol-")
    app.ask(f"Nesta conversa, minha palavra temporaria e {ephemeral}. Apenas confirme.",
            model.identifier, session_id=sid, timeout=180)
    print("Integracao real: identidade Luffy e recuperacao em nova sessao apos reinicio: OK")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("save", "recover", "resume"))
    parser.add_argument("--db", type=Path)
    parser.add_argument("--marker")
    args = parser.parse_args()
    if args.phase:
        return child(args.phase, args.db, args.marker)
    settings = load_settings()
    test_dir = ROOT / "data" / "test-temp" / ("identity-" + uuid.uuid4().hex)
    test_dir.mkdir(parents=True)
    db_path = test_dir / "state.sqlite3"
    marker = "farol-" + uuid.uuid4().hex[:8]

    def run():
        try:
            for phase in ("save", "recover", "resume"):
                subprocess.run([sys.executable, str(Path(__file__).resolve()), "--phase", phase,
                                "--db", str(db_path), "--marker", marker],
                               cwd=ROOT, check=True, timeout=300)
            return 0
        finally:
            # Somente o diretorio criado por este teste e removido.
            shutil.rmtree(test_dir)

    return run_with_gateway(settings, run)


if __name__ == "__main__":
    raise SystemExit(main())
