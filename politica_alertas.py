"""Política editorial dos alertas da rede (aprovada em 10/12/2026). Sem dependências externas.

Por que existe: o aviso AMARELO do INMET ("perigo potencial", risco baixo) fica
em vigor quase todo dia no verão, e cada canal publicava um "Atenção!" por dia
(SP 21 alertas em 21 dias; PR até 3 no mesmo dia). Alerta que sai todo dia
deixa de ser alerta. Regras:

1. GRAVIDADE: vira vídeo só aviso LARANJA (Severe) ou VERMELHO (Extreme).
   Aviso da Defesa Civil sem nível informado conta como laranja.
   Amarelo não vira vídeo; se a previsão numérica dos dois modelos indicar
   chuva forte de verdade, o caminho por modelos continua valendo.
2. NOVIDADE: aviso que já estava em vigor há mais de 24 h (e portanto já saiu
   na rodada de ontem) não volta, salvo se for vermelho.
3. LIMITE: no máximo 1 alerta por canal por dia; um vermelho fura o limite.

Ajuste sem editar código: ALERTA_NIVEL_MINIMO=1 volta a aceitar amarelo;
ALERTA_LIMITE_DIA=2 aumenta o limite.

O ROTEIRO (refazer_falas) segue o mesmo padrão: 3 falas, 20 a 30 s —
nível e o que significa; quando começa e até quando, e o que esperar
(números do próprio aviso); uma orientação ligada ao risco. A lista
completa de cidades fica na legenda.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

NIVEL = {"Extreme": 3, "Severe": 2, "Moderate": 1, "Minor": 0}
COR = {3: "vermelho", 2: "laranja", 1: "amarelo", 0: "oficial"}
SIGNIFICADO = {3: "Grande perigo: evite sair se não for necessário.",
               2: "É perigo real: prepare-se.",
               1: "Risco baixo, mas fique atento.",
               0: "Fique atento."}


def _norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s))
                   if not unicodedata.combining(c)).casefold().strip()


def _dt(v):
    try:
        return datetime.fromisoformat(str(v))
    except (TypeError, ValueError):
        return None


def nivel(a) -> int:
    sev = a.get("severidade")
    if sev in NIVEL:
        return NIVEL[sev]
    if "defesa" in _norm(a.get("fonte", "")) or "idap" in _norm(a.get("id", "")):
        return 2   # Defesa Civil sem nível: tratado como laranja
    return 0


def _minimo() -> int:
    try:
        return int(os.environ.get("ALERTA_NIVEL_MINIMO", "2"))
    except ValueError:
        return 2


def _limite() -> int:
    try:
        return int(os.environ.get("ALERTA_LIMITE_DIA", "1"))
    except ValueError:
        return 1


# ------------------------------------------------------------ registro ---
def publicados_hoje(agora, raiz=".") -> int:
    """Conta alertas publicados hoje nos registros que os workflows já mantêm."""
    hoje = agora.date().isoformat()
    total = 0
    pasta = Path(raiz) / "data"
    if not pasta.is_dir():
        return 0
    for arq in pasta.glob("*.json"):
        nome = arq.name.lower()
        if not any(k in nome for k in ("alerta", "plantao", "aviso")) or "politica" in nome:
            continue
        try:
            doc = json.loads(arq.read_text(encoding="utf-8"))
        except Exception:
            continue
        itens = []
        if isinstance(doc, dict):
            for k, v in doc.items():
                if isinstance(v, list):
                    itens += [(None, x) for x in v]
                else:
                    itens.append((k, v))
        elif isinstance(doc, list):
            itens = [(None, x) for x in doc]
        for k, v in itens:
            if isinstance(k, str) and k.startswith(hoje):
                total += 1
                continue
            if isinstance(v, dict):
                for campo in ("em", "publicado_em", "publicado_em_utc", "data"):
                    d = _dt(v.get(campo))
                    if d is not None:
                        local = d.astimezone(agora.tzinfo) if d.tzinfo and agora.tzinfo else d
                        if local.date().isoformat() == hoje:
                            total += 1
                        break
    return total


def _tempo_real(agora) -> bool:
    """O limite diário só vale na rodada real (não em testes com datas passadas)."""
    try:
        return abs((datetime.now(agora.tzinfo) - agora).total_seconds()) < 6 * 3600
    except TypeError:
        return False


# Pedido do Pablo em 27/12/2026: nenhum alerta automático neste dia. Vence sozinha à meia-noite.
SEM_ALERTAS_EM = {"2026-12-27"}


def _pausado_hoje() -> bool:
    from zoneinfo import ZoneInfo
    return (os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "repository_dispatch")
            and datetime.now(ZoneInfo("America/Sao_Paulo")).date().isoformat() in SEM_ALERTAS_EM)


# ------------------------------------------------------------ política ---
def filtrar_oficiais(avisos, agora, raiz=".", registrar_motivo=None):
    """Devolve (avisos que podem virar vídeo, motivo)."""
    avisos = list(avisos or [])
    if not avisos:
        return [], "sem aviso"
    if _pausado_hoje():
        return [], "alertas automáticos em pausa hoje, a pedido"
    graves = [a for a in avisos if nivel(a) >= _minimo()]
    if not graves:
        return [], "só aviso amarelo (perigo potencial): não vira vídeo"
    novos = []
    for a in graves:
        ini = _dt(a.get("inicio"))
        if nivel(a) >= 3 or ini is None or ini >= agora - timedelta(hours=24):
            novos.append(a)
    if not novos:
        return [], "aviso já em vigor desde ontem: já foi publicado"
    if _tempo_real(agora) and publicados_hoje(agora, raiz) >= _limite():
        return [], "limite de 1 alerta por dia já atingido"
    return novos, "alerta elegível"


def filtrar_modelos(eventos, agora=None, raiz="."):
    """Sinal só de previsão: tira a trovoada genérica (código WMO), que aparece quase todo dia."""
    if _pausado_hoje():
        return []
    fortes = [e for e in (eventos or []) if e.get("tipo") != "temporal"]
    if fortes and agora is not None and _tempo_real(agora) and publicados_hoje(agora, raiz) >= _limite():
        return []
    return fortes


# ------------------------------------------------------------ roteiro ---
_HORAS = ['meia-noite', 'uma hora', 'duas horas', 'três horas', 'quatro horas', 'cinco horas',
          'seis horas', 'sete horas', 'oito horas', 'nove horas', 'dez horas', 'onze horas',
          'meio-dia', 'treze horas', 'catorze horas', 'quinze horas', 'dezesseis horas',
          'dezessete horas', 'dezoito horas', 'dezenove horas', 'vinte horas',
          'vinte e uma horas', 'vinte e duas horas', 'vinte e três horas']
_DIAS = ['segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo']


def _dia(d, agora):
    delta = (d.date() - agora.date()).days
    return "hoje" if delta == 0 else "amanhã" if delta == 1 else "ontem" if delta == -1 else _DIAS[d.weekday()]


def _hora_com_artigo(h, crase):
    """('às', 'catorze horas'); meio-dia e meia-noite com o artigo certo."""
    if h == 12:
        return ("ao" if crase else "o"), "meio-dia"
    if h == 0:
        return ("à" if crase else "a"), "meia-noite"
    if h == 1:
        return ("à" if crase else "a"), "uma hora"
    return ("às" if crase else "as"), _HORAS[h]


def janela_falada(ini, fim, agora):
    """Validade curta, em linguagem natural."""
    if not fim:
        return "Sem horário de término informado."
    f = fim.astimezone(agora.tzinfo) if agora.tzinfo else fim
    delta = (f.date() - agora.date()).days
    dia = "hoje" if delta == 0 else f"amanhã, dia {f.day}," if delta == 1 else f"dia {f.day} de " + ("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()[f.month-1])
    art, hora = _hora_com_artigo(f.hour, True)
    if f.minute:
        hora += f" e {f.minute} minutos"
    if delta == 0:
        return f"Válido hoje até {art} {hora}."
    return f"Válido até {dia} {art} {hora}."


def janela_escrita(ini, fim, agora):
    def f(d):
        d = d.astimezone(agora.tzinfo) if agora.tzinfo else d
        return f"{_DIAS[d.weekday()][:3]} {d:%d/%m} {d.hour}h"
    return ("Vigente" if not ini or ini <= agora else "De " + f(ini)) + (" até " + f(fim) if fim else "")


_NUM = r"(\d+(?:[.,]\d+)?)"


def o_que_esperar(descricoes, eventos=""):
    """Tira do texto oficial os números que importam (chuva, vento) e o granizo."""
    texto = " ".join(re.sub(r"<[^>]+>", " ", str(d or "")) for d in descricoes)
    partes = []
    # "superior a 100 mm/dia" é MAIS DE 100, nunca "até 100" (texto dos avisos vermelhos)
    _ACIMA = r"(?:superior(?:es)?\s+a|maior(?:es)?\s+(?:que|do que)|acima\s+de|mais\s+de)\s+"
    acima = (re.search(_ACIMA + _NUM + r"\s*mm\s*/\s*(dia)", texto, re.I)
             or re.search(_ACIMA + _NUM + r"\s*mm\s*/\s*(h)", texto, re.I))
    m = re.search(_NUM + r"\s*(?:e|a|-|–)\s*" + _NUM + r"\s*mm\s*/\s*h", texto, re.I)
    if acima:
        partes.append(f"mais de {acima.group(1)} milímetros " + ("no dia" if acima.group(2).lower() == "dia" else "por hora"))
    elif m:
        partes.append(f"chuva de {m.group(1)} a {m.group(2)} milímetros por hora")
    else:
        m = re.search(r"(?:até|entre)?\s*" + _NUM + r"\s*(?:e|a|-|–)?\s*" + r"(\d+)?\s*mm\s*/\s*dia", texto, re.I)
        if m:
            partes.append("até " + (m.group(2) or m.group(1)) + " milímetros no dia")
    m = re.search(_NUM + r"\s*(?:e|a|-|–)\s*" + _NUM + r"\s*km\s*/\s*h", texto, re.I)
    if m:
        partes.append(f"ventos de {m.group(1)} a {m.group(2)} quilômetros por hora")
    else:
        m = re.search(_ACIMA + _NUM + r"\s*km\s*/\s*h", texto, re.I)
        if m:
            partes.append(f"ventos acima de {m.group(1)} quilômetros por hora")
    if "granizo" in _norm(texto + " " + eventos):
        partes.append("possibilidade de granizo")
    if not partes:
        return ""
    frase = partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " e " + partes[-1]
    return "Pode haver " + frase + "."


ORIENTACAO = (
    (("desliz", "massa"), "Em encostas, saia de casa se notar rachaduras ou ouvir estalos."),
    (("tempest", "granizo", "temporal"), "Procure abrigo e fique longe de árvores."),
    (("inund", "alag", "enxurr", "enchent", "hidro", "acumulado", "chuva"), "Não atravesse áreas alagadas."),
    (("vendaval", "vento", "ciclone", "tornado"), "Fique longe de árvores, placas e fios."),
)


def orientacao(eventos_texto):
    t = _norm(eventos_texto)
    for chaves, frase in ORIENTACAO:
        if any(k in t for k in chaves):
            return frase
    return "Acompanhe as orientações da Defesa Civil."


def _lista(xs):
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " e " + xs[-1]


def refazer_falas(beats_orig, avisos, agora, tz=None):
    """Troca as falas do padrão antigo pelo roteiro curto, mantendo painéis e legenda.

    beats_orig: saída de padrao_alertas.montar (painéis com fonte_painel, na ordem
    de prioridade das cidades). Mantém os mesmos campos que cartazes() e o
    compor usam.
    """
    paineis = [b for b in beats_orig if (b.get("dados") or {}).get("fonte_painel")]
    if not paineis:
        return beats_orig
    vigentes = [a for a in avisos if _dt(a.get("fim")) and _dt(a["fim"]) > agora]
    if not vigentes:
        return beats_orig
    topo = max(nivel(a) for a in vigentes)
    grupo = [a for a in vigentes if nivel(a) == topo]
    eventos = list(dict.fromkeys(a.get("evento", "").strip() for a in grupo if a.get("evento")))[:2]
    ev_txt = " e ".join(e.lower() for e in eventos) or "tempo severo"
    fontes = sorted({a.get("fonte", "INMET") for a in grupo})
    fonte = " e ".join(fontes)
    # cidades na ordem de prioridade que o padrão antigo já calculou
    ordem = []
    for b in paineis:
        for n in re.split(r",\s*|\s+e\s+", str(b["dados"].get("detalhe", ""))):
            n = n.strip()
            if n and n not in ordem and not n.lower().startswith(("regi", "localidades", "há aviso")):
                ordem.append(n)
    todas = {_norm(c) for a in grupo for c in (a.get("cidades") or [])}
    total = len(todas) or len(ordem)
    top = ordem[:3] if total <= 10 else []
    resto = total - len(top)
    if top:
        onde = "para " + (", ".join(top) + f" e mais {resto} cidades" if resto > 0 else _lista(top))
    else:
        onde = f"para {total} cidades" if total else "para parte do estado"
    cor = COR[topo]
    de_quem = " e ".join(("da " if "defesa" in _norm(f) else "do ") + f for f in fontes)
    f1 = f"Alerta {cor} de {ev_txt} {onde}."
    ini = min((_dt(a["inicio"]) for a in grupo if _dt(a.get("inicio"))), default=None)
    fim = max((_dt(a["fim"]) for a in grupo if _dt(a.get("fim"))), default=None)
    if tz is not None:
        agora = agora.astimezone(tz)
    if any(a.get("validade_explicita") is False or a.get("observacao_painel") for a in grupo):
        # Painel oficial sem validade (ex.: risco hidrológico): não inventar horário.
        f2 = "Alerta em vigor, sem horário de término informado."
        fim = None
    else:
        f2 = janela_falada(ini, fim, agora)
    esperar = o_que_esperar([a.get("descricao") for a in grupo], " ".join(eventos))
    if esperar:
        f2 += " " + esperar.replace("possibilidade de granizo", "chance de granizo")
    f3 = (orientacao(" ".join(eventos) + " " + " ".join(a.get("tipo", "") for a in grupo))
          + " Emergência: Defesa Civil um, nove, nove. Compartilhe este alerta.")
    d0 = dict(paineis[0]["dados"])
    detalhe = ", ".join(top) + (f" +{resto}" if resto > 0 else "") if top else d0.get("detalhe", "")
    validade = janela_escrita(ini, fim, agora) if fim else "Status atual do painel"
    base = dict(d0, titulo=(eventos[0] if eventos else d0.get("titulo", "ALERTA")),
                detalhe=detalhe, grau_alerta=cor.upper(), fonte_painel=fonte,
                validade_painel=validade)
    return [
        dict(tipo="alerta", fala=f1, legenda=f1, quem="bia", dados=base),
        dict(tipo="alerta", fala=f2, legenda=f2, quem="bira", dados=dict(base)),
        dict(tipo="alerta", fala=f3, legenda=f3, quem="bia",
             dados=dict(titulo="ORIENTAÇÕES", detalhe="DEFESA CIVIL 199 · BOMBEIROS 193", extras_painel=[])),
    ]
