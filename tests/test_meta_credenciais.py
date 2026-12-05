import json
import pytest
import requests

from src.previsao.publish import instagram as ig
from scripts import meta_credenciais as mc


class Resp:
    def __init__(self, status, corpo):
        self.status_code, self._c = status, corpo
        self.ok = 200 <= status < 300
    def json(self):
        return self._c


def test_familia_e_host():
    assert ig.token_family("EAAxyz") == "facebook"
    assert ig.token_family("IGAAxyz") == "instagram"
    assert ig.base_url("v26.0", "EAAabc").startswith("https://graph.facebook.com/")
    assert ig.base_url("v26.0", "IGAAabc").startswith("https://graph.instagram.com/")


def test_oauth_200_vira_auth_error_sem_token():
    r = Resp(400, {"error": {"code": 200, "type": "OAuthException",
                             "message": "API access blocked. EAAAAAAAAAAAAAAAAAAAA1234"}})
    with pytest.raises(ig.MetaAuthError) as e:
        ig.check(r)
    assert "EAAAAAAAAA" not in str(e.value) and "[token]" in str(e.value)


def test_400_de_upload_nao_e_auth():
    r = Resp(400, {"error": {"code": 100, "type": "OAuthException", "message": "Invalid parameter"}})
    with pytest.raises(ig.MetaError) as e:
        ig.check(r)
    assert not isinstance(e.value, ig.MetaAuthError)


def _env(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("IG_USER_ID", "123")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "EAAteste")
    monkeypatch.setenv("EXPECTED_IG_USERNAME", "previsaomg")


def test_trava_gravada_e_removida(tmp_path, monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(mc, "TRAVA", tmp_path / "trava.json")
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp(400, {"error": {"code": 200, "type": "OAuthException", "message": "API access blocked."}}))
    assert mc.verificar() == 3
    dados = json.loads((tmp_path / "trava.json").read_text())
    assert dados["status"] == "bloqueado" and dados["erro"]["code"] == 200
    assert mc.main(["travado"]) == 0
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp(200, {"id": "123", "username": "previsaomg"}))
    assert mc.verificar() == 0
    assert not (tmp_path / "trava.json").exists()
    assert mc.main(["travado"]) == 1


def test_erro_de_rede_nao_trava(tmp_path, monkeypatch):
    _env(monkeypatch)
    monkeypatch.setattr(mc, "TRAVA", tmp_path / "trava.json")
    def boom(*a, **k):
        raise requests.ConnectionError("x")
    monkeypatch.setattr(requests, "get", boom)
    assert mc.verificar() == 4
    assert not (tmp_path / "trava.json").exists()
