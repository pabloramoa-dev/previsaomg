"""Fala que encerra TODOS os vídeos da rede de previsão (pedido de 24/12/2026).

Um lugar só: para mudar a frase, mude FALA_FINAL (e a legenda acompanha).
  - Reels: substitui o convite que existia no fim;
  - alertas e avisos: mantém a orientação de segurança e fecha com a frase.
Chamar duas vezes não repete a frase.
"""
from __future__ import annotations

import re

FALA_FINAL = "Digite o nome da sua cidade aqui embaixo que eu te envio a previsão atualizada."
CHAMADA_FINAL = "DIGITE SUA CIDADE"

# Convites antigos, trocados pela frase para o vídeo não pedir duas vezes.
_CONVITES = re.compile("|".join((
    re.escape(FALA_FINAL),
    r"Comente (?:a )?sua (?:cidade|região) que a gente responde[.!]",
    r"Comente (?:o )?seu bairro que a gente responde[.!]",
    r"Sua cidade está na lista\? Comente, siga nosso perfil e compartilhe[.!]",
    r"Digite aqui o nome da sua cidade(?: ou do seu bairro)? que eu te (?:falo|envio) a previsão(?: atualizada)?[.!]",
    r"Qual é a sua (?:cidade|região)\? Comente para receber a previsão atualizada[.!]",
)), re.I)


def com_fala_final(texto: str) -> str:
    """O texto sem os convites antigos e terminado pela frase."""
    resto = re.sub(r"\s{2,}", " ", _CONVITES.sub("", texto or "")).strip()
    if resto and resto[-1] not in ".!?":
        resto += "."
    return f"{resto} {FALA_FINAL}".strip()


def encerrar(falas: list[dict], *, manter_texto: bool = False) -> list[dict]:
    """Garante que a última fala termine com a frase. Não altera a lista recebida.

    Aceita batidas (chave `tipo`) e falas de comunicado (chave `cena`).
    manter_texto=True (alertas): preserva a orientação que já fechava o vídeo.
    """
    falas = [dict(f) for f in falas]
    if not falas:
        return falas
    ultima = falas[-1]
    if "cta" in (ultima.get("tipo"), ultima.get("cena")):
        if manter_texto:
            ultima["fala"] = com_fala_final(ultima.get("fala", ""))
            if ultima.get("legenda"):
                ultima["legenda"] = com_fala_final(ultima["legenda"])
        else:
            ultima["fala"] = ultima["legenda"] = FALA_FINAL
            if isinstance(ultima.get("dados"), dict):
                ultima["dados"] = dict(ultima["dados"], chamada=CHAMADA_FINAL)
        return falas
    for campo in ("fala", "legenda"):          # convite antigo embutido na orientação
        if ultima.get(campo):
            limpo = re.sub(r"\s{2,}", " ", _CONVITES.sub("", ultima[campo])).strip()
            ultima[campo] = limpo or ultima[campo]
    nova = {"fala": FALA_FINAL, "legenda": FALA_FINAL}
    if ultima.get("quem"):
        nova["quem"] = "bira" if ultima["quem"] == "bia" else "bia"
    if "cena" in ultima:
        nova.update(cena="cta", chamada=CHAMADA_FINAL)
    else:
        nova.update(tipo="cta", dados={"chamada": CHAMADA_FINAL})
    return falas + [nova]
