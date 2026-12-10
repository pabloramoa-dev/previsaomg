"""Segunda fonte: previsão oficial do INMET por município (apiprevmet3, gratuita).

Por que existe (10/12/2026): a MET Norway dá números hora a hora, mas não dá
chance de chuva nem rajada nesta latitude. O INMET é o serviço meteorológico
oficial do Brasil e publica, por município (código IBGE), um resumo por
período — manhã, tarde e noite — ("Muitas nuvens com pancadas de chuva e
trovoadas"), máxima, mínima, umidade e vento ("Fraco/Moderado com Rajadas").

O que se usa no vídeo:
  - em que período o INMET prevê chuva (confirma ou dá o "quando" da chuva);
  - umidade mínima (tempo seco no Centro-Oeste e no interior);
  - se há rajadas no texto oficial.

Falha do INMET nunca derruba a coleta: o campo só não aparece.
Crédito: "INMET" na legenda quando o dado for usado.
"""
from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime
from typing import Any

import requests

URL = "https://apiprevmet3.inmet.gov.br/previsao/{ibge}"
PERIODOS = ("manha", "tarde", "noite")
_CHUVA = re.compile(r"chuv|pancad|trovoad|garoa|chuvisc", re.I)


def _norm(s: Any) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(s or ""))
                   if not unicodedata.combining(c)).casefold()


def _int(v: Any) -> int | None:
    try:
        return int(round(float(str(v).replace(",", "."))))
    except (TypeError, ValueError):
        return None


def resumir_dia(dia: dict[str, Any]) -> dict[str, Any]:
    """Um dia do INMET -> {periodos, chuva_periodos, temp_max, temp_min, umidade_min, rajadas}."""
    if not isinstance(dia, dict):
        return {}
    blocos = {p: dia[p] for p in PERIODOS if isinstance(dia.get(p), dict)}
    if not blocos and "resumo" in dia:          # dias distantes vêm sem período
        blocos = {"dia": dia}
    if not blocos:
        return {}
    periodos = {p: str(b.get("resumo") or "").strip() for p, b in blocos.items()}
    chuva = [p for p, txt in periodos.items()
             if _CHUVA.search(_norm(txt)) and "sem chuva" not in _norm(txt)]
    maxs = [x for x in (_int(b.get("temp_max")) for b in blocos.values()) if x is not None]
    mins = [x for x in (_int(b.get("temp_min")) for b in blocos.values()) if x is not None]
    umids = [x for x in (_int(b.get("umidade_min")) for b in blocos.values()) if x is not None]
    return {
        "periodos": periodos,
        "chuva_periodos": chuva,
        "temp_max": max(maxs) if maxs else None,
        "temp_min": min(mins) if mins else None,
        "umidade_min": min(umids) if umids else None,
        "rajadas": any("rajada" in _norm(b.get("int_vento")) for b in blocos.values()),
    }


def interpretar(payload: Any, ibge: Any) -> dict[str, dict[str, Any]]:
    """Resposta crua -> {'2026-12-10': resumo do dia, ...}."""
    if not isinstance(payload, dict):
        return {}
    dias = payload.get(str(ibge)) or (next(iter(payload.values())) if len(payload) == 1 else {})
    saida: dict[str, dict[str, Any]] = {}
    for chave, dia in (dias or {}).items():
        try:
            data = datetime.strptime(chave, "%d/%m/%Y").date().isoformat()
        except (TypeError, ValueError):
            continue
        resumo = resumir_dia(dia)
        if resumo:
            saida[data] = resumo
    return saida


def coletar(locations: list[dict[str, Any]], *, user_agent: str = "previsao-bot/1.0",
            timeout: float = 15, max_seconds: float = 120,
            session: requests.Session | None = None) -> dict[str, dict[str, Any]]:
    """{id do local: {data: resumo}} para os locais que têm código IBGE."""
    s = session or requests.Session()
    s.headers.setdefault("User-Agent", user_agent)
    fim = time.monotonic() + max_seconds
    saida: dict[str, dict[str, Any]] = {}
    falhas_seguidas = 0
    for loc in locations:
        ibge = loc.get("ibge")
        if not ibge or time.monotonic() > fim or falhas_seguidas >= 3:
            continue
        try:
            r = s.get(URL.format(ibge=ibge), timeout=timeout)
            r.raise_for_status()
            dados = interpretar(r.json(), ibge)
        except Exception:
            falhas_seguidas += 1
            continue
        falhas_seguidas = 0
        if dados:
            saida[loc["id"]] = dados
    return saida


def anexar(document: dict[str, Any], inmet: dict[str, dict[str, Any]]) -> int:
    """Grava o resumo do INMET em cada local do snapshot (campo 'inmet')."""
    n = 0
    forecast = document.get("forecast") or {}
    for bloco in ("today", "tomorrow"):
        b = forecast.get(bloco) or {}
        data = b.get("date")
        for loc in b.get("locations") or []:
            d = (inmet.get(loc.get("id")) or {}).get(data)
            if d:
                loc["inmet"] = d
                n += 1
    document.setdefault("fontes_extras", {})["inmet_previsao"] = {
        "status": "ok" if n else "sem_dados",
        "locais": len(inmet),
        "credito": "INMET",
    }
    return n
