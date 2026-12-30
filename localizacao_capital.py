"""Localização fixa dos Reels do canal no Instagram (`location_id`).

Regra do titular (30/12/2026): todo Reel sai com a capital do estado (no Sul
Fluminense, Volta Redonda). A localização é um extra: se a Meta recusar o lugar,
o Reel é criado de novo sem ela. Para desligar: ATIVO = False.
O ID foi conferido em instagram.com/explore/locations/<id>/.
"""
import re

ATIVO = True
NOME = "Belo Horizonte"
ID = "103804601668795"

# Token, conta restrita, limite de uso ou problema no vídeo: não é culpa da
# localização, então o erro segue o caminho normal do publicador.
CODIGOS_FORA = {1, 4, 9, 17, 32, 102, 190, 341, 368, 613, 9004, 9007, 36000, 36001, 36003, 36004}
TEXTO_FORA = re.compile(r"access token|session|rate limit|request limit|too many|restrict|blocked|spam", re.I)


def _numero(*valores):
    return next((v for v in valores if isinstance(v, int) and not isinstance(v, bool)), None)


def recusa_da_localizacao(erro) -> bool:
    """A Meta respondeu com um erro que pode ser só do lugar escolhido?"""
    resposta, texto = getattr(erro, "response", None), str(erro)
    codigo = _numero(getattr(erro, "code", None))
    status = _numero(getattr(erro, "status", None), getattr(erro, "http", None),
                     getattr(resposta, "status_code", None))
    if resposta is not None:
        try:
            corpo = resposta.json().get("error") or {}
            codigo = _numero(codigo, corpo.get("code"))
            texto += " " + str(corpo.get("message") or "")
        except (ValueError, AttributeError):
            pass
    if codigo is None:
        m = re.search(r"\"code\"\s*:\s*(\d+)|\b(?:code|c[oó]digo)\s*=?\s*(\d+)|Exception (\d+)", texto)
        codigo = int(next(g for g in m.groups() if g)) if m else None
    if status is None:
        m = re.search(r"HTTP (\d{3})", texto)
        status = int(m.group(1)) if m else None
    if codigo is None and status is None and not texto.startswith("Meta: "):
        return False                      # sem resposta da Meta (rede, validação local)
    if status in (401, 429) or codigo in CODIGOS_FORA or re.search(r"220705[01]", texto):
        return False
    return not TEXTO_FORA.search(texto)


def criar(criador, corpo):
    """criador(corpo) com a localização; se ela for recusada, uma vez sem ela.

    Só vale para Reels. `criador` faz o POST de criação do container (nada vai
    ao ar nessa etapa) e devolve a resposta.
    """
    if not ATIVO or corpo.get("media_type") != "REELS":
        return criador(corpo)
    try:
        resposta = criador({**corpo, "location_id": ID})
    except (Exception, SystemExit) as erro:
        if not recusa_da_localizacao(erro):
            raise
        print(f"::warning title=Localização recusada::{NOME} ({ID}); o Reel segue sem localização")
        return criador(corpo)
    print("localizacao=", NOME, ID)
    return resposta
