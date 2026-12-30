from __future__ import annotations
import os, re, time, requests, hashlib

import localizacao_capital
from .. import estado

# Códigos da Meta que indicam problema de AUTORIZAÇÃO (token, permissão, app
# bloqueado). Repetir a chamada não resolve e pode gerar restrição da conta:
# quem recebe MetaAuthError não tenta de novo, registra aviso e para.
AUTH_CODES = {10, 102, 190, 200, 3}
AUTH_CODE_RANGE = range(200, 300)  # 200-299: família de permissões


class MetaError(RuntimeError):
    """Erro da Graph API com dados sanitizados (sem token, sem URL)."""

    def __init__(self, http: int, code=None, subcode=None, tipo=None, mensagem: str = ""):
        self.http, self.code, self.subcode, self.tipo = http, code, subcode, tipo
        self.mensagem = mensagem
        super().__init__(f"Meta HTTP {http} code={code} subcode={subcode} type={tipo}: {mensagem}")

    def as_dict(self) -> dict:
        return {"http": self.http, "code": self.code, "subcode": self.subcode,
                "type": self.tipo, "mensagem": self.mensagem}


class MetaAuthError(MetaError):
    """Token inválido, anulado, sem permissão ou app bloqueado: NÃO repetir."""


def _create_with_retry(url, **kwargs):
    """Retry container creation only; never retry media_publish blindly."""
    for attempt in range(5):
        response = requests.post(url, **kwargs)
        try:
            error = response.json().get("error", {})
        except (ValueError, AttributeError):
            error = {}
        code = error.get("code")
        auth = response.status_code in (401, 403) or code in (10, 102, 190, 200, 3)
        transient = response.status_code in (429, 500, 502, 503, 504) or code in (1, 2, 4, 17, 32, 613)
        if auth or not transient or attempt == 4:
            return response
        time.sleep((5, 15, 30, 60)[attempt])

def sanitize(texto: str) -> str:
    texto = re.sub(r"(EAA|IGAA|IGQV)[A-Za-z0-9_\-]{8,}", "[token]", str(texto or ""))
    texto = re.sub(r"access_token=[^&\s]+", "access_token=[token]", texto)
    return texto[:240]


def is_auth_error(http: int, code, tipo) -> bool:
    if isinstance(code, int) and (code in AUTH_CODES or code in AUTH_CODE_RANGE):
        return True
    return http in (401, 403) or (tipo == "OAuthException" and http == 400 and code is None)


def check(r: requests.Response) -> dict:
    """Valida a resposta sem nunca expor a URL (que pode conter o token)."""
    if r.ok:
        try:
            return r.json()
        except ValueError:
            return {}
    try:
        e = (r.json() or {}).get("error") or {}
    except ValueError:
        e = {}
    code = e.get("code") if isinstance(e.get("code"), int) else None
    sub = e.get("error_subcode") if isinstance(e.get("error_subcode"), int) else None
    tipo = e.get("type") if isinstance(e.get("type"), str) else None
    msg = sanitize(e.get("message", ""))
    cls = MetaAuthError if is_auth_error(r.status_code, code, tipo) else MetaError
    raise cls(r.status_code, code, sub, tipo, msg)


def token_family(token: str) -> str:
    """'facebook' (EAA..., login do Facebook/usuário do sistema) ou 'instagram' (IGAA...)."""
    t = (token or "").strip()
    if t.startswith("EAA"):
        return "facebook"
    if t.startswith("IG"):
        return "instagram"
    return "desconhecido"


def _cfg():
    user = os.environ.get("IG_USER_ID")
    token = os.environ.get("IG_ACCESS_TOKEN")
    # `or`, nao default do get: o workflow injeta a variavel mesmo quando ela
    # nao existe no repositorio, e ai o valor chega vazio em vez de ausente.
    version = os.environ.get("META_GRAPH_VERSION") or "v26.0"
    # `or`: o workflow injeta a variavel vazia quando ela nao existe no repositorio.
    expected = (os.environ.get("EXPECTED_IG_USERNAME") or estado.handle()).lstrip("@").casefold()
    if estado.uf() == "MG" and expected != estado.handle():
        raise RuntimeError("Destino do canal deve ser @previsaomg")
    if not user or not token:
        raise RuntimeError("IG_USER_ID/IG_ACCESS_TOKEN ausentes")
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise RuntimeError("META_GRAPH_VERSION inválida")
    return user, token, version, expected


def base_url(version: str, token: str | None = None) -> str:
    """Host pela família do token: IGAA -> graph.instagram.com; EAA -> graph.facebook.com.
    Sem token conhecido, mantém graph.facebook.com (padrão do @previsaomg)."""
    if token is None:
        token = os.environ.get("IG_ACCESS_TOKEN", "")
    host = "graph.instagram.com" if token_family(token) == "instagram" else "graph.facebook.com"
    return f"https://{host}/{version}"


def _auth(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


def verify_destination() -> dict:
    user, token, version, expected = _cfg()
    r = requests.get(f"{base_url(version, token)}/{user}", headers=_auth(token),
                     params={"fields": "id,username"}, timeout=30, allow_redirects=False)
    data = check(r)
    got = (data.get("username") or "").casefold()
    if str(data.get("id")) != str(user) or got != expected:
        raise RuntimeError(f"DESTINO BLOQUEADO: username retornado={got!r}, esperado={expected!r}")
    return data


def create_reel(video_url: str, caption: str, com_localizacao: bool = True) -> str:
    user, token, version, _ = _cfg()
    corpo = {
        "media_type":"REELS", "video_url":video_url, "caption":caption,
        "share_to_feed":"true","is_ai_generated":"true"}
    # Capa da grade (o frame 0 do HyperFrames é só o cenário). Vem por variável
    # de ambiente para não mudar a assinatura usada pelo cli e pelos testes.
    capa_url = os.environ.get("PREVISAO_CAPA_URL", "").strip()
    capa_ms = os.environ.get("PREVISAO_CAPA_MS", "").strip()
    if capa_ms.isdigit() and int(capa_ms) > 0:
        corpo["thumb_offset"] = capa_ms
    if capa_url:
        corpo["cover_url"] = capa_url

    def criar(dados):
        return check(_create_with_retry(f"{base_url(version, token)}/{user}/media",
                                        headers=_auth(token), data=dados, timeout=30))
    return (localizacao_capital.criar(criar, corpo) if com_localizacao else criar(corpo))["id"]


def create_story(video_url: str) -> str:
    """Container de Story com o mesmo MP4 do Reel (Stories não têm legenda)."""
    user, token, version, _ = _cfg()
    r = _create_with_retry(f"{base_url(version, token)}/{user}/media", headers=_auth(token), data={
        "media_type": "STORIES", "video_url": video_url}, timeout=30)
    return check(r)["id"]


def wait_ready(container_id: str, timeout_s: int = 300) -> None:
    _, token, version, _ = _cfg()
    end = time.time() + timeout_s
    while time.time() < end:
        r = requests.get(f"{base_url(version, token)}/{container_id}", headers=_auth(token),
                         params={"fields":"status_code"}, timeout=30)
        state = check(r).get("status_code")
        if state == "FINISHED": return
        if state in {"ERROR","EXPIRED"}: raise RuntimeError(f"container {state}")
        time.sleep(10)
    raise TimeoutError("Instagram container não concluiu")


def publish(container_id: str) -> str:
    user, token, version, _ = _cfg()
    r = requests.post(f"{base_url(version, token)}/{user}/media_publish", headers=_auth(token),
                      data={"creation_id":container_id}, timeout=30)
    return check(r)["id"]


def caption_hash(caption: str) -> str:
    return hashlib.sha256(" ".join(caption.split()).encode()).hexdigest()[:16]

def already_published_caption(caption: str, limit: int = 25) -> bool:
    """Consulta mídias recentes e bloqueia legenda equivalente em retry/reexecução."""
    user, token, version, _ = _cfg()
    r = requests.get(f"{base_url(version, token)}/{user}/media", headers=_auth(token), params={
        "fields":"id,caption,timestamp", "limit":str(limit)}, timeout=30)
    data = check(r)
    target = " ".join((caption or "").split()).casefold()
    for item in data.get("data", []):
        current = " ".join((item.get("caption") or "").split()).casefold()
        if current and current == target:
            return True
    return False
