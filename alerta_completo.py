"""Alerta completo da rede (27/12/2026): vento, chuva, granizo, validade, pico e cidades.

Mesmo arquivo em todos os canais; o que é de cada estado (capital, cidades mais
conhecidas) fica em config/cidades_principais.json do próprio repositório.

Duas entradas:
  - refazer(): Reel de alerta. Troca as falas e a legenda do padrão antigo.
  - preparar_noite() / abrir_noite() / legenda_noite(): Reel das 18h, que abre
    com o aviso oficial válido para amanhã.

Regra de ouro: todo número sai do texto do aviso. O que o aviso não traz não
aparece. O horário de pico é a única estimativa (previsão hora a hora) e é
sempre apresentado como estimativa, nunca como dado do INMET.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from politica_alertas import _hora_com_artigo, nivel, orientacao

LIMITE = 2150                    # legenda do Instagram (2200), com folga para a referência do canal
TETO_NOITE_S = 58.0              # com alerta, o Reel ainda precisa caber no Story (60 s)
CORES = {"Extreme": "vermelho", "Severe": "laranja", "Moderate": "amarelo"}
DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
_CONFIG = Path(__file__).resolve().parent / "config" / "cidades_principais.json"


def norm(s) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(s or ""))
                   if not unicodedata.combining(c)).casefold().strip()


def config() -> dict:
    return json.loads(_CONFIG.read_text(encoding="utf-8"))


def _fuso():
    """Fuso do canal (o INMET publica sempre no horário de Brasília)."""
    nome = config().get("timezone")
    return ZoneInfo(nome) if nome else None


def lista(xs) -> str:
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " e " + xs[-1]


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2600-\u27BF\u2B00-\u2BFF\uFE0E\uFE0F\u200D\u20E3]+[ \t]*")


def sem_emoji(texto: str) -> str:
    """Tira emojis (viravam um quadrado com X) sem mexer em acento, grau ou travessão."""
    return "\n".join(l.rstrip() for l in _EMOJI.sub("", texto).splitlines())


# ------------------------------------------------- números do aviso ---
_N = r"\d+(?:[.,]\d+)?"
_ACIMA = r"(?:superior(?:es)?\s+a|maior(?:es)?\s+(?:do\s+)?que|acima\s+de|mais\s+de)\s*"
_MEDIDA = re.compile(
    rf"(?P<acima>{_ACIMA})?(?P<ate>até\s+(?:a\s+)?)?(?P<a>{_N})"
    rf"(?:\s*(?:e|a|até|-|–|—)\s*(?P<b>{_N}))?\s*"
    r"(?P<u>mm\s*/\s*h(?:ora)?|mm\s+por\s+hora|mm\s*/\s*dia|mm\s+por\s+dia|mm\s+em\s+\d+\s*h(?:oras?)?|mm|km\s*/\s*h)(?!\w)",
    re.I)


def texto_oficial(aviso) -> str:
    bruto = html.unescape(re.sub(r"<[^>]+>", " ", str(aviso.get("descricao") or "")))
    texto = re.sub(r"\s+", " ", bruto).strip(" []'\"")
    # O detalhe ao vivo começa com "INMET publica aviso iniciando em: 27/12/2026 08:45." (não é o risco).
    return re.sub(r"^INMET publica aviso iniciando em:\s*[\d/]+\s+[\d:h]+\s*\.?\s*", "", texto, flags=re.I)


def _faixa(m) -> str:
    if m["acima"]:
        return "acima de " + (m["b"] or m["a"])
    if m["b"]:
        return f"{m['a']} a {m['b']}"
    return ("até " if m["ate"] else "") + m["a"]


def numeros(texto: str) -> dict:
    """{'vento','chuva_h','chuva_dia','chuva'} só com o que está escrito, mais 'granizo'."""
    achou = {}
    for m in _MEDIDA.finditer(texto or ""):
        u = re.sub(r"\s+", " ", m["u"].lower())
        if "km" in u:
            chave = "vento"
        elif "dia" in u:
            chave = "chuva_dia"
        elif re.search(r"mm ?/ ?h|por hora", u):
            chave = "chuva_h"
        else:
            chave = "chuva"
        teto = float((m["b"] or m["a"]).replace(",", "."))
        if chave not in achou or teto > achou[chave]["teto"]:
            achou[chave] = {"faixa": _faixa(m), "teto": teto, "acima": bool(m["acima"]),
                            "max": m["b"] or m["a"], "un": u}
    achou["granizo"] = "granizo" in norm(texto)
    return achou


def _prep(faixa: str) -> str:
    return faixa if faixa.startswith(("até", "acima")) else "de " + faixa


def vento_escrito(n) -> str:
    return f"rajadas {_prep(n['vento']['faixa'])} km/h" if n.get("vento") else ""


def chuva_escrita(n) -> str:
    p = []
    if n.get("chuva_h"):
        p.append(n["chuva_h"]["faixa"] + " mm por hora")
    if n.get("chuva_dia"):
        p.append(n["chuva_dia"]["faixa"] + " mm no dia")
    if not p and n.get("chuva"):
        p.append(n["chuva"]["faixa"] + " " + n["chuva"]["un"])
    return " ou ".join(p)


def extras_painel(n) -> list:
    """Linhas do painel. Unidades curtas (mm/h, mm/dia): o 3D lê os números daqui."""
    p = []
    if n.get("chuva_h"):
        p.append(n["chuva_h"]["faixa"] + " mm/h")
    if n.get("chuva_dia"):
        p.append(n["chuva_dia"]["faixa"] + " mm/dia")
    if not p and n.get("chuva"):
        p.append(n["chuva"]["faixa"] + " " + n["chuva"]["un"])
    saida = [("VENTO", vento_escrito(n))] if n.get("vento") else []
    if p:
        saida.append(("CHUVA", " ou ".join(p)))
    if n["granizo"]:
        saida.append(("GRANIZO", "com risco de granizo"))
    return saida


def _falar(faixa: str) -> str:
    return _prep(faixa).replace(".", ",")


def chuva_falada(n) -> str:
    h, d = n.get("chuva_h"), n.get("chuva_dia")
    if h and d:
        fim = f"mais de {d['max']}" if d["acima"] else f"até {d['max']}"
        return f"chuva {_falar(h['faixa'])} milímetros por hora, ou {fim} no dia"
    if h:
        return f"chuva {_falar(h['faixa'])} milímetros por hora"
    if d:
        return f"chuva {_falar(d['faixa'])} milímetros no dia"
    if n.get("chuva"):
        em = re.search(r"em (\d+)", n["chuva"]["un"])
        return f"chuva {_falar(n['chuva']['faixa'])} milímetros" + (f" em {em[1]} horas" if em else "")
    return ""


def o_que_diz(texto: str, limite=150) -> str:
    """Aviso sem vento nem milímetros (ex.: onda de calor): a frase do próprio aviso."""
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", texto) if f.strip()]
    com_numero = [f for f in frases if re.search(r"\d", f)]
    frase = (com_numero or frases or [""])[0]
    return frase if len(frase) <= limite else frase[:limite].rsplit(" ", 1)[0].rstrip(",;") + "..."


# ------------------------------------------------------------ cidades ---
def ordenar_cidades(cidades, cfg=None) -> list:
    """Mais conhecidas primeiro (config do estado); o resto em ordem alfabética."""
    cfg = cfg or config()
    peso = {norm(c): i for i, c in enumerate(cfg["cidades"])}
    unicas = {norm(c): str(c).strip() for c in cidades if str(c).strip()}
    return [unicas[k] for k in sorted(unicas, key=lambda k: (peso.get(k, 9999), k))]


def _quantas(total, cfg) -> str:
    if total >= cfg["total_municipios"]:
        return f"todas as {total} cidades {cfg.get('do', 'do estado')}"
    return f"{total} cidades"


def cidades_escritas(cidades, cfg=None, n=10) -> str:
    cfg = cfg or config()
    c = ordenar_cidades(cidades, cfg)
    if not c:
        return "o aviso não traz a lista de cidades"
    return lista(c) if len(c) <= n else f"{_quantas(len(c), cfg)}, incluindo {lista(c[:n])}"


def cidades_faladas(cidades, cfg=None) -> str:
    cfg = cfg or config()
    c = ordenar_cidades(cidades, cfg)
    if not c:
        return cfg.get("parte", "parte do estado")
    return lista(c) if len(c) <= 4 else f"{_quantas(len(c), cfg)}, incluindo {lista(c[:3])}"


# ----------------------------------------------------------- validade ---
def _hora_escrita(d) -> str:
    return f"{d.hour}h" + (f"{d.minute:02d}" if d.minute else "")


def _fim_do_dia(d) -> bool:
    return d.hour == 23 and d.minute >= 50


def validade_escrita(ini, fim, curta=False) -> str:
    """'de dom 27/12 às 10h até dom 27/12 às 23h59' (curta: sem o 'às', para o painel)."""
    as_ = " " if curta else " às "

    def f(d):
        return f"{DIAS[d.weekday()][:3]} {d:%d/%m}{as_}{_hora_escrita(d)}"
    return f"de {f(ini)} até {f(fim)}"


def _dia_falado(d, agora) -> str:
    delta = (d.date() - agora.date()).days
    return {0: "hoje", 1: "amanhã", -1: "ontem"}.get(delta, f"{DIAS[d.weekday()]}, dia {d.day}")


def _hora_falada(d) -> str:
    art, h = _hora_com_artigo(d.hour, True)
    return f"{art} {h.replace(' horas', '') + f' e {d.minute}' if d.minute else h}"


def validade_falada(ini, fim, agora) -> str:
    di, df = _dia_falado(ini, agora), _dia_falado(fim, agora)
    if ini.date() == fim.date() and ini.hour == 0 and ini.minute == 0 and _fim_do_dia(fim):
        return f"Vale {di}, o dia todo."
    if ini.date() == fim.date():
        art, h = _hora_com_artigo(fim.hour, False)
        ate = "até o fim do dia" if _fim_do_dia(fim) else f"até {art} {h}" if not fim.minute else (
            f"até {art} {h.replace(' horas', '')} e {fim.minute}")
    else:
        ate = f"até o fim do dia de {df}" if _fim_do_dia(fim) else f"até {df}, {_hora_falada(fim)}"
    return f"Vale de {di}, {_hora_falada(ini)}, {ate}."


# --------------------------------------------------------------- pico ---
def pico(series, ini, fim, largura=4):
    """Faixa de `largura` horas com mais chuva, somando as cidades do aviso.

    series: [{datetime: mm}]. Devolve (inicio, fim) ou None quando a previsão
    não concentra a chuva em um período (aí não se afirma pico nenhum).
    """
    soma, n = {}, 0
    for s in series:
        n += 1
        for t, mm in s.items():
            if ini <= t < fim and isinstance(mm, (int, float)):
                soma[t] = soma.get(t, 0) + mm
    total = sum(soma.values())
    if not n or len(soma) < 2 * largura or total / n < 2:
        return None
    horas = sorted(soma)
    melhor = max(horas[:len(horas) - largura + 1],
                 key=lambda t: sum(soma.get(t + timedelta(hours=i), 0) for i in range(largura)))
    parte = sum(soma.get(melhor + timedelta(hours=i), 0) for i in range(largura))
    if parte < 0.45 * total:
        return None
    return melhor, melhor + timedelta(hours=largura)


def _pico_texto(p, falado=False) -> str:
    if not p:
        return ""
    a, b = (datetime.fromisoformat(x) for x in (p["inicio"], p["fim"]))
    if _fuso():
        a, b = a.astimezone(_fuso()), b.astimezone(_fuso())
    if falado:
        def h(d):
            return " ".join(_hora_com_artigo(d.hour, False))
        faixa = f"{h(a)} e {h(b)}"
        if not {a.hour, b.hour} & {0, 1, 12}:
            faixa = f"{h(a)[3:].replace(' horas', '')} e {h(b)[3:]}"
        return f"Pela previsão hora a hora, o pior deve ser entre {faixa}."
    return f"entre {_hora_escrita(a)} e {_hora_escrita(b)} (estimativa da previsão hora a hora, não do INMET)"


# ------------------------------------------------------------- grupos ---
def agrupar(avisos, tz=None) -> list:
    """Avisos iguais (tipo, cor, texto e validade) viram um só, com as cidades somadas."""
    g = {}
    for a in avisos:
        texto = texto_oficial(a)
        ini, fim = datetime.fromisoformat(a["inicio"]), datetime.fromisoformat(a["fim"])
        if tz:
            ini, fim = ini.astimezone(tz), fim.astimezone(tz)
        k = (norm(a["evento"]), a.get("severidade"), norm(texto), ini, fim, a.get("fonte", "INMET"))
        x = g.setdefault(k, {"evento": a["evento"].strip(), "severidade": a.get("severidade"),
                             "cor": CORES.get(a.get("severidade")), "nivel": nivel(a), "texto": texto,
                             "n": numeros(texto + " " + a["evento"]), "ini": ini, "fim": fim,
                             "fonte": a.get("fonte", "INMET"), "url": a.get("url") or "", "tipo": a.get("tipo", ""),
                             "sem_hora": a.get("validade_explicita") is False or bool(a.get("observacao_painel")),
                             "pico": None, "cidades": {}})
        x["pico"] = x["pico"] or a.get("pico")
        for c in a.get("cidades") or []:
            x["cidades"][norm(c)] = str(c).strip()
    saida = list(g.values())
    for x in saida:
        x["cidades"] = list(x["cidades"].values())
    saida.sort(key=lambda x: (-x["nivel"], -len(x["cidades"]), x["ini"]))
    return saida


def _evento(x) -> str:
    return x["evento"][:1].upper() + x["evento"][1:].lower()


def _titulo(x) -> str:
    return _evento(x) + (" com risco de granizo" if x["n"]["granizo"] and "granizo" not in norm(x["evento"]) else "")


def bloco(x, cfg=None, n_cidades=10) -> str:
    """As linhas obrigatórias do alerta, na legenda."""
    n = x["n"]
    linhas = [f"{_evento(x)} — {x['cor'] or 'aviso oficial'} ({x['fonte']})"]
    linhas.append("Validade: " + ("em vigor, sem horário de término informado" if x["sem_hora"]
                                  else validade_escrita(x["ini"], x["fim"])))
    if n.get("vento"):
        linhas.append("Vento: " + vento_escrito(n))
    if chuva_escrita(n):
        linhas.append("Chuva: " + chuva_escrita(n))
    if n["granizo"]:
        linhas.append("Granizo: com risco de granizo")
    if len(linhas) == 2 and o_que_diz(x["texto"]):
        linhas.append("O que diz o aviso: " + o_que_diz(x["texto"]))
    if x["pico"]:
        linhas.append("Pico provável: " + _pico_texto(x["pico"]))
    linhas.append("Cidades: " + cidades_escritas(x["cidades"], cfg, n_cidades))
    return "\n".join(linhas)


def _perigos_falados(x) -> str:
    """'Rajadas de 60 a 100 quilômetros por hora, risco de granizo e chuva de ...'"""
    n, p = x["n"], []
    if n.get("vento"):
        p.append(f"rajadas {_falar(n['vento']['faixa'])} quilômetros por hora")
    if n["granizo"]:
        p.append("risco de granizo")
    if chuva_falada(n):
        p.append(chuva_falada(n))
    if not p:
        frase = re.sub(r"\s*º\s*C\b|\s*°\s*C\b", " graus", o_que_diz(x["texto"]))
        return frase
    f = lista(p) + "."
    return f[0].upper() + f[1:]


def _alerta_de(x) -> str:
    return (f"alerta {x['cor']} de " if x["cor"] else "aviso oficial de ") + x["evento"].lower()


def _orientar(x) -> str:
    if "calor" in norm(x["evento"]):
        return "Evite o sol forte e atenção com idosos e crianças."
    return orientacao(x["evento"] + " " + x["tipo"] + (" granizo" if x["n"]["granizo"] else ""))


def _painel(x, titulo=None, cfg=None, agora=None) -> dict:
    c = ordenar_cidades(x["cidades"], cfg)
    onde = lista(c) if len(c) <= 4 else f"{', '.join(c[:4])} +{len(c) - 4}"
    extras = extras_painel(x["n"])
    if not extras and o_que_diz(x["texto"]):
        extras = [("RISCO", o_que_diz(x["texto"], 90))]
    if x["pico"]:
        a, b = (datetime.fromisoformat(x["pico"][k]) for k in ("inicio", "fim"))
        if _fuso():
            a, b = a.astimezone(_fuso()), b.astimezone(_fuso())
        extras.append(("PICO", f"{_hora_escrita(a)} a {_hora_escrita(b)} (estimativa)"))
    validade = ("Sem término informado" if x["sem_hora"] else validade_escrita(x["ini"], x["fim"], curta=True))
    return dict(titulo=titulo or _titulo(x), detalhe=onde or (cfg or config()).get("parte", "parte do estado").capitalize(),
                grau_alerta=(x["cor"] or "oficial").upper(), fonte_painel=x["fonte"],
                validade_painel=validade[0].upper() + validade[1:], extras_painel=extras,
                tema={"temporal": "temporal", "chuva": "chuva", "vento": "vento", "granizo": "granizo",
                      "inundacao": "inundacao", "alagamento": "inundacao", "ciclone": "ciclone",
                      "calor": "calor"}.get(x["tipo"], ""),
                estado_aviso="VIGENTE" if agora is None or x["ini"] <= agora else "FUTURO")


# ------------------------------------------------- Reel de alerta (item 2) ---
def refazer(beats, legenda, avisos, local, canal, agora, tz=None):
    """(beats, legenda) do Reel de alerta com tudo o que o aviso oficial traz."""
    cfg = config()
    if tz:
        agora = agora.astimezone(tz)
    vivos = [a for a in avisos if datetime.fromisoformat(a["fim"]) > agora]
    grupos = agrupar(vivos, tz)
    if not grupos:
        return beats, legenda
    grupos = [x for x in grupos if x["nivel"] == grupos[0]["nivel"]]
    x = grupos[0]
    de = "da " if "defesa" in norm(x["fonte"]) else "do "
    f1 = _alerta_de(x) + f", {de}{x['fonte']}, para {cidades_faladas(x['cidades'], cfg)}."
    f1 = f1[0].upper() + f1[1:]
    f2 = _perigos_falados(x) + " "
    f2 += ("Em vigor, sem horário de término informado." if x["sem_hora"] else validade_falada(x["ini"], x["fim"], agora))
    if x["pico"]:
        f2 += " " + _pico_texto(x["pico"], falado=True)
    f2 = f2.strip()
    novos = [dict(tipo="alerta", fala=f1, legenda=f1, quem="bia", dados=_painel(x, cfg=cfg, agora=agora)),
             dict(tipo="alerta", fala=f2, legenda=f2, quem="bira", dados=_painel(x, cfg=cfg, agora=agora))]
    quem = "bia"
    if len(grupos) > 1:
        y = grupos[1]
        f = f"Também há {_alerta_de(y)} para {cidades_faladas(y['cidades'], cfg)}. {_perigos_falados(y)}".strip()
        novos.append(dict(tipo="alerta", fala=f, legenda=f, quem=quem, dados=_painel(y, cfg=cfg, agora=agora)))
        quem = "bira"
    f3 = _orientar(x) + " Emergência: Defesa Civil um, nove, nove. Compartilhe este alerta."
    novos.append(dict(tipo="alerta", fala=f3, legenda=f3, quem=quem,
                      dados=dict(titulo="ORIENTAÇÕES", detalhe="DEFESA CIVIL 199 · BOMBEIROS 193", extras_painel=[])))
    return novos, _legenda_alerta(grupos, legenda, local, canal, cfg)


def _legenda_alerta(grupos, antiga, local, canal, cfg) -> str:
    x = grupos[0]
    topo = (f"ALERTA {x['cor'].upper()}" if x["cor"] else "AVISO OFICIAL") + f" — {local.upper()}: {_titulo(x).upper()}"
    m = antiga.rfind("\nDefesa Civil 199")
    rodape = antiga[m:].strip() if m >= 0 else f"Defesa Civil 199 | Bombeiros 193.\n{canal}"
    if canal.lower() not in rodape.lower():
        rodape += "\n" + canal
    link = next((g["url"] for g in grupos if g["url"]), "https://avisos.inmet.gov.br/")
    fim_lista = "Lista completa das cidades: " + link
    todas = ordenar_cidades([c for g in grupos for c in g["cidades"]], cfg)
    completa = "Todas as cidades do aviso: " + ", ".join(todas) + "."
    for mostrar, n, extra in ((3, 10, completa), (3, 10, fim_lista), (2, 8, fim_lista), (1, 6, fim_lista)):
        partes = [topo] + [bloco(g, cfg, n) for g in grupos[:mostrar]]
        if len(grupos) > mostrar:
            partes.append(f"Há mais {len(grupos) - mostrar} aviso(s) do mesmo nível no link abaixo.")
        if extra is not completa or max(len(g["cidades"]) for g in grupos) > n:
            partes.append(extra)
        texto = sem_emoji("\n\n".join(partes + [rodape]))
        if len(texto) <= LIMITE:
            return texto
    return antiga


# --------------------------------------------- Reel das 18h (item 3) ---
def preparar_noite(avisos, agora, tz) -> dict:
    """Decide o que o Reel da noite diz sobre os avisos válidos para amanhã."""
    cfg = config()
    amanha = (agora.astimezone(tz) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    depois = amanha + timedelta(days=1)
    validos = []
    for a in avisos:
        ini, fim = datetime.fromisoformat(a["inicio"]), datetime.fromisoformat(a["fim"])
        if a.get("cidades") and min(fim, depois) - max(ini, amanha) >= timedelta(hours=1):
            validos.append(a)
    graves = [a for a in validos if nivel(a) >= 2]
    amarelos = [a for a in validos if nivel(a) == 1]
    cobertas = {norm(c) for a in graves for c in a["cidades"]}

    def relevante(a):
        c = {norm(x) for x in a["cidades"]}
        return norm(cfg["capital"]) in c or len(c) >= cfg["total_municipios"] / 2
    # Amarelo: só citado quando não há alerta maior, ou quando o maior pega um
    # pedaço pequeno do estado (ex.: calor em 1 cidade e tempestade no resto).
    breve = [a for a in amarelos if relevante(a)] if len(cobertas) < cfg["total_municipios"] * 0.2 else []
    return {"data": amanha.date().isoformat(), "consultado_em": agora.isoformat(),
            "graves": graves, "amarelos": breve}


def _dados_noite(snapshot):
    """(graves agrupados, amarelos agrupados) ou ([], []) se não valer para o dia do vídeo."""
    d = (snapshot or {}).get("alerta_amanha") or {}
    alvo = (((snapshot or {}).get("forecast") or {}).get("tomorrow") or {}).get("date")
    if not d.get("data") or d["data"] != str(alvo)[:10]:
        return [], []
    tz = _fuso()
    return agrupar(d.get("graves") or [], tz), agrupar(d.get("amarelos") or [], tz)


def _frase_amarela(x, cfg) -> str:
    total = len(x["cidades"])
    onde = cfg.get("todo", "todo o estado") if total >= cfg["total_municipios"] else f"{total} cidades"
    n = x["n"]
    extra = []
    if n.get("vento"):
        extra.append(f"rajadas de até {n['vento']['max']} quilômetros por hora" if not n["vento"]["acima"]
                     else f"rajadas acima de {n['vento']['max']} quilômetros por hora")
    if n["granizo"]:
        extra.append("risco de granizo")
    return (f"O INMET também prevê aviso amarelo de {x['evento'].lower()} amanhã para {onde}"
            + (", com " + lista(extra) if extra else "") + ".")


def batidas_noite(snapshot) -> list:
    graves, amarelos = _dados_noite(snapshot)
    cfg, saida = config(), []
    if graves:
        x = graves[0]
        n, c = x["n"], ordenar_cidades(x["cidades"], cfg)
        poucas = len(c) <= 3
        em = cfg["em"]
        f1 = f"Amanhã tem {_alerta_de(x)} " + (f"em {lista(c)}, {em}" if poucas else em)
        riscos = []
        if n.get("vento"):
            riscos.append(("rajadas acima de " if n["vento"]["acima"] else "rajadas de até ")
                          + n["vento"]["max"] + " quilômetros por hora")
        if n["granizo"]:
            riscos.append("risco de granizo")
        if not riscos and chuva_falada(n):
            riscos.append(chuva_falada(n))
        if riscos:
            f1 += ": " + ", ".join(riscos)
        f1 += "." if poucas else f", principalmente em {lista(c[:3])}."
        agora = datetime.fromisoformat(snapshot["alerta_amanha"]["consultado_em"])
        partes = []
        if chuva_falada(n) and chuva_falada(n) not in f1:
            t = chuva_falada(n)
            partes.append(t[0].upper() + t[1:] + ".")
        elif not riscos:
            partes.append(_perigos_falados(x))
        partes.append(validade_falada(x["ini"], x["fim"], agora))
        if not poucas:
            partes.append(f"São {len(c)} cidades no aviso do INMET." if len(c) < cfg["total_municipios"]
                          else f"O aviso do INMET vale para {cfg.get('todo', 'todo o estado')}.")
        if x["pico"]:
            partes.append(_pico_texto(x["pico"], falado=True))
        f2 = " ".join(p for p in partes if p)
        for f in (f1, f2):
            saida.append(dict(tipo="alerta", fala=f, legenda=f,
                              dados=dict(_painel(x, cfg=cfg), estado_aviso="AMANHÃ", destaque_local=True)))
        if len(graves) > 1:
            y = graves[1]
            f = f"Também há {_alerta_de(y)} para {cidades_faladas(y['cidades'], cfg)}."
            saida.append(dict(tipo="alerta", fala=f, legenda=f,
                              dados=dict(_painel(y, cfg=cfg), estado_aviso="AMANHÃ", destaque_local=True)))
    if amarelos:
        f = _frase_amarela(amarelos[0], cfg)
        if not graves:
            f = f.replace("também prevê", "prevê")
        saida.append(dict(tipo="nenhum", fala=f, legenda=f, dados={"destaque_local": True, "aviso_breve": True}))
    return saida


def abrir_noite(batidas, snapshot) -> list:
    """Laranja/vermelho abre o vídeo. Só amarelo: menção breve depois da abertura."""
    novas = batidas_noite(snapshot)
    if not novas:
        return batidas
    if novas[0]["tipo"] == "alerta":
        return novas + list(batidas)
    return list(batidas[:1]) + novas + list(batidas[1:])


def caber_no_story(batidas, duracoes, teto=TETO_NOITE_S):
    """Com alerta o Reel cresce; o que sai é o acessório, nunca o alerta, o quadro ou a despedida."""
    batidas, duracoes = list(batidas), list(duracoes)
    mudou = False
    if sum(duracoes) <= teto:
        return batidas, False

    def acessorio(i, b):
        d = b.get("dados") or {}
        if b["tipo"] in ("resumo", "cta") or d.get("fonte_painel") or d.get("aviso_breve"):
            return None
        if b["tipo"] == "nenhum":
            abertura = not any(x["tipo"] == "nenhum" and not (x.get("dados") or {}).get("aviso_breve") for x in batidas[:i])
            return 5 if abertura else 1        # dica prática sai antes; abertura do tempo, por último
        if d.get("tema") in ("calor", "umidade", "seco"):
            return 2
        return 3 if b["tipo"] == "alerta" else 4
    while sum(duracoes) > teto:
        cand = [(acessorio(i, b), i) for i, b in enumerate(batidas) if acessorio(i, b)]
        if not cand or min(cand)[0] == 5:
            break
        i = min(cand)[1]
        del batidas[i], duracoes[i]
        mudou = True
    def trocar(i, f, folga=1.0):
        duracoes[i] *= folga * len(f) / len(batidas[i]["fala"])
        batidas[i] = dict(batidas[i], fala=f, legenda=f)

    # Se ainda passar: 1) o quadro é narrado de forma mais curta; 2) saem frases que já
    # estão na tela ou na legenda; 3) em último caso, o quadro é só mostrado.
    for nivel_corte in (1, 2, 3):
        for i, b in enumerate(batidas):
            if sum(duracoes) <= teto:
                return batidas, mudou
            f = b["fala"]
            if nivel_corte == 1 and b["tipo"] == "resumo":
                f = " ".join(f"{c['nome']}, {c['min']:.0f} a {c['max']:.0f} graus."
                             for c in (b.get("dados") or {}).get("cidades") or [])
            elif nivel_corte == 2:
                f = re.sub(r"\s*(São \d+ cidades no aviso do INMET\.|A madrugada fica mais (?:fria|quente)\.)", "", f)
            elif nivel_corte == 3 and b["tipo"] == "resumo":
                f = "Confira no quadro a mínima e a máxima de cada região."
            if f and len(f) < len(b["fala"]):
                trocar(i, f, 1.15 if nivel_corte == 1 else 1.0)   # números demoram mais que letras
                mudou = True
    return batidas, mudou


def legenda_noite(legenda: str, snapshot) -> str:
    """Bloco do alerta de amanhã no topo da legenda das 18h."""
    legenda = sem_emoji(legenda)
    graves, amarelos = _dados_noite(snapshot)
    if not graves and not amarelos:
        return legenda
    cfg = config()
    dia = datetime.fromisoformat(snapshot["alerta_amanha"]["data"])
    breve = ""
    if amarelos:
        breve = _frase_amarela(amarelos[0], cfg).replace("quilômetros por hora", "km/h")
        if not graves:
            breve = breve.replace("também prevê", "prevê")
    for mostrar, n in ((2, 10), (1, 8), (1, 4)):
        partes = []
        if graves:
            x = graves[0]
            cor = f"ALERTA {x['cor'].upper()}" if x["cor"] else "AVISO OFICIAL"
            c = ordenar_cidades(x["cidades"], cfg)
            onde = (f"EM {lista(c)}, " if len(c) <= 3 else "") + cfg["em"]
            partes.append(f"{cor} PARA AMANHÃ ({dia:%d/%m}) {onde.upper()}")
            partes += [bloco(g, cfg, n) for g in graves[:mostrar]]
            if x["url"]:
                partes.append("Aviso oficial: " + x["url"])
        if breve:
            partes.append(breve)
        # Só amarelo: a previsão continua abrindo a legenda; o aviso é a segunda linha.
        if graves:
            texto = "\n\n".join(partes + [legenda])
        else:
            cab, _, resto = legenda.partition("\n\n")
            texto = "\n\n".join([cab, breve, resto])
        if len(texto) <= LIMITE:
            return texto
    return legenda
