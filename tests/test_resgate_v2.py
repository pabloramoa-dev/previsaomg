"""24/12/2026: o Reel das 6h quebrou às 05:45 e o resgate encerrou "sem ação"
porque a janela só abria às 06:00. O turno se perdeu com tudo verde."""
import json
from datetime import datetime

import pytest

from scripts import resgate_publicacao as R


@pytest.fixture(autouse=True)
def _janelas(monkeypatch, tmp_path):
    from datetime import time
    monkeypatch.setattr(R, "JANELA", {"manha": (time(6), time(9, 30)), "noite": (time(17, 50), time(22, 45))})
    monkeypatch.chdir(tmp_path)
    for v in ("ADAPTADOR", "GITHUB_STEP_SUMMARY", "WORKFLOW_MANHA", "WORKFLOW_NOITE"):
        monkeypatch.delenv(v, raising=False)


def em(h, m=0):
    return datetime(2026, 12, 24, h, m, tzinfo=R.FUSO)


@pytest.mark.parametrize("agora, minutos", [
    (em(5, 45), 15), (em(5, 1), 59), (em(17, 47), 3),   # quebrou no preparo: espera
    (em(4, 30), 0), (em(6, 0), 0), (em(12, 0), 0), (em(23, 0), 0)])
def test_espera_a_janela_abrir(agora, minutos):
    assert R.segundos_ate_abertura(agora) // 60 == minutos


def _relogio(monkeypatch, *horas):
    fila = list(horas)

    class Falso(datetime):
        @classmethod
        def now(cls, tz=None):
            return fila.pop(0) if len(fila) > 1 else fila[0]
    monkeypatch.setattr(R, "datetime", Falso)


def test_falha_no_preparo_e_resgatada_quando_a_janela_abre(monkeypatch):
    _relogio(monkeypatch, em(5, 46), em(6, 0))
    dormiu, disparos, fila = [], [], []
    monkeypatch.setattr(R.time, "sleep", dormiu.append)
    monkeypatch.setattr(R, "_ler_remoto", lambda repo, c: list(fila) if "queue" in c else None)
    monkeypatch.setattr(R, "tentativas_hoje", lambda *a, **k: 0)

    def disparar(repo, workflow, **k):
        disparos.append(workflow)
        fila.append({"status": "published", "media_id": "9", "format": "antes_de_sair",
                     "published_at": "2026-12-24T06:11:00-03:00"})
        return {"html_url": "x", "conclusion": "success"}
    monkeypatch.setattr(R, "disparar_e_acompanhar", disparar)
    assert R.main(["--repo", "a/b", "--evento", "workflow_run"]) == 0
    assert disparos == ["reel_manha.yml"] and 800 < dormiu[0] < 900


@pytest.mark.parametrize("item, codigo", [
    ({"status": "published", "media_id": "9", "published_at": "2026-12-24T06:01:00-03:00"}, 0),
    ({"status": "unknown", "claimed_at": "2026-12-24T06:01:00-03:00"}, 1),
    ({"status": "publishing", "claimed_at": "2026-12-24T06:01:00-03:00"}, 1)])
def test_nunca_duplica(monkeypatch, item, codigo):
    _relogio(monkeypatch, em(7))
    monkeypatch.setattr(R, "_ler_remoto", lambda repo, c: [dict(item, format="antes_de_sair")] if "queue" in c else None)
    monkeypatch.setattr(R, "tentativas_hoje", lambda *a, **k: 0)
    monkeypatch.setattr(R, "disparar_e_acompanhar", lambda *a, **k: pytest.fail("não pode disparar"))
    assert R.main(["--repo", "a/b", "--evento", "repository_dispatch"]) == codigo


def test_tentativas_da_manha_nao_gastam_as_da_noite(monkeypatch):
    from datetime import time
    monkeypatch.setattr(R, "_gh", lambda *a: "2026-12-24T09:30:00Z\n2026-12-24T10:30:00Z\n2026-12-24T21:30:00Z\n")
    assert R.tentativas_hoje("a/b", "w.yml", "2026-12-24") == 3
    assert R.tentativas_hoje("a/b", "w.yml", "2026-12-24", time(17, 50)) == 1


def test_erro_de_leitura_nao_vira_turno_pendente(monkeypatch):
    def falha(*a, **k):
        raise R.subprocess.CalledProcessError(1, "gh", stderr="HTTP 403: rate limit")
    monkeypatch.setattr(R.subprocess, "run", falha)
    with pytest.raises(RuntimeError):
        R._ler_remoto("a/b", "data/editorial_queue.json")
