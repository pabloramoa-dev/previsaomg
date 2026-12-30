"""Previsto e confirmado — o vídeo seguinte diz quando o alerta que abriu as 18h aconteceu.

Pedido de 30/12/2026, para todos os canais. Regras, nesta ordem:
  1. PROVA DO AVISO: só vale alerta que abriu um Reel das 18h já publicado (tem
     media_id no registro do canal). Aviso amarelo e previsão comum não contam.
  2. PROVA DO FATO, dentro da validade do aviso e numa cidade dele:
       - aeroporto (METAR): trovoada na estação, granizo, rajada ou temperatura;
       - Cemaden: chuva de 50 mm ou mais, com dois pluviômetros na cidade;
       - imprensa: dois veículos diferentes, título no passado, mesma cidade.
     Previsão, risco e alerta noticiados NÃO são fato (erro do radar em 29/12).
  3. Cada alerta é confirmado uma vez só; onda de calor, no máximo a cada 5 dias.
  4. Sem prova, ou com fonte fora do ar, o vídeo sai igual a antes. Nunca derruba o Reel.

Tudo gratuito e sem chave. Desligar: PREVISTO_CONFIRMADO=0.
Conferir à mão: python previsto_confirmado.py manha|noite
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus, urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent
UA = {"User-Agent": "PrevisaoTempoBrasil/2.0 (avisos meteorologicos publicos)"}
METAR = "https://aviationweather.gov/api/data/metar?ids={}&hours=36&format=json"
CEMADEN = "https://resources.cemaden.gov.br/graficos/interativo/getJson2.php?uf={}"
NOTICIAS = "https://news.google.com/rss/search?q={}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
ARQUIVO = "output/confirmacao.json"
CHUVA_MM, RAJADA_KMH, CALOR_C = 50, 60, 35

# ICAO: ("o aeroporto ...", [municípios que ele representa])
AEROPORTOS = {
    "AM": {"SBEG": ("de Manaus", ["Manaus"]), "SBMN": ("de Ponta Pelada, em Manaus", ["Manaus"]), "SBTF": ("de Tefé", ["Tefé"]),
           "SBTT": ("de Tabatinga", ["Tabatinga"]), "SBUA": ("de São Gabriel da Cachoeira", ["São Gabriel da Cachoeira"])},
    "BA": {"SBSV": ("de Salvador", ["Salvador", "Lauro de Freitas"]), "SBIL": ("de Ilhéus", ["Ilhéus"]), "SBPS": ("de Porto Seguro", ["Porto Seguro"]),
           "SBLE": ("de Lençóis", ["Lençóis"]), "SBUF": ("de Paulo Afonso", ["Paulo Afonso"])},
    "CE": {"SBFZ": ("de Fortaleza", ["Fortaleza"]), "SBJU": ("de Juazeiro do Norte", ["Juazeiro do Norte"])},
    "DF": {"SBBR": ("de Brasília", ["Brasília"])},
    "ES": {"SBVT": ("de Vitória", ["Vitória"])},
    "MA": {"SBSL": ("de São Luís", ["São Luís"]), "SBIZ": ("de Imperatriz", ["Imperatriz"])},
    "MG": {"SBBH": ("da Pampulha, em Belo Horizonte", ["Belo Horizonte"]), "SBCF": ("de Confins", ["Confins"]), "SBUL": ("de Uberlândia", ["Uberlândia"]),
           "SBUR": ("de Uberaba", ["Uberaba"]), "SBMK": ("de Montes Claros", ["Montes Claros"]), "SBIP": ("de Ipatinga", ["Ipatinga", "Santana do Paraíso"]),
           "SBBQ": ("de Barbacena", ["Barbacena"]), "SBAX": ("de Araxá", ["Araxá"]), "SBLS": ("de Lagoa Santa", ["Lagoa Santa"])},
    "PA": {"SBBE": ("de Belém", ["Belém"]), "SBSN": ("de Santarém", ["Santarém"]), "SBMA": ("de Marabá", ["Marabá"]), "SBHT": ("de Altamira", ["Altamira"]),
           "SBIH": ("de Itaituba", ["Itaituba"]), "SBTU": ("de Tucuruí", ["Tucuruí"]), "SBCJ": ("de Parauapebas", ["Parauapebas"])},
    "PB": {"SBJP": ("de João Pessoa", ["João Pessoa", "Bayeux", "Santa Rita"]), "SBKG": ("de Campina Grande", ["Campina Grande"])},
    "PE": {"SBRF": ("do Recife", ["Recife"]), "SBPL": ("de Petrolina", ["Petrolina"]), "SBFN": ("de Fernando de Noronha", ["Fernando de Noronha"])},
    "PR": {"SBCT": ("de São José dos Pinhais", ["São José dos Pinhais"]), "SBBI": ("do Bacacheri, em Curitiba", ["Curitiba"]), "SBLO": ("de Londrina", ["Londrina"]),
           "SBMG": ("de Maringá", ["Maringá"]), "SBCA": ("de Cascavel", ["Cascavel"]), "SBFI": ("de Foz do Iguaçu", ["Foz do Iguaçu"]), "SBTD": ("de Toledo", ["Toledo"])},
    "RJ": {"SBGL": ("do Galeão, no Rio", ["Rio de Janeiro"]), "SBRJ": ("Santos Dumont, no Rio", ["Rio de Janeiro"]), "SBJR": ("de Jacarepaguá, no Rio", ["Rio de Janeiro"]),
           "SBCP": ("de Campos dos Goytacazes", ["Campos dos Goytacazes"]), "SBME": ("de Macaé", ["Macaé"]), "SBCB": ("de Cabo Frio", ["Cabo Frio"])},
    "RS": {"SBPA": ("de Porto Alegre", ["Porto Alegre"]), "SBCO": ("de Canoas", ["Canoas"]), "SBCX": ("de Caxias do Sul", ["Caxias do Sul"]), "SBSM": ("de Santa Maria", ["Santa Maria"]),
           "SBPK": ("de Pelotas", ["Pelotas"]), "SBPF": ("de Passo Fundo", ["Passo Fundo"]), "SBNM": ("de Santo Ângelo", ["Santo Ângelo"]), "SBBG": ("de Bagé", ["Bagé"]),
           "SBUG": ("de Uruguaiana", ["Uruguaiana"])},
    "SC": {"SBFL": ("de Florianópolis", ["Florianópolis"]), "SBNF": ("de Navegantes", ["Navegantes"]), "SBJV": ("de Joinville", ["Joinville"]), "SBCH": ("de Chapecó", ["Chapecó"])},
    "SE": {"SBAR": ("de Aracaju", ["Aracaju"])},
    "SP": {"SBSP": ("de Congonhas, em São Paulo", ["São Paulo"]), "SBMT": ("Campo de Marte, em São Paulo", ["São Paulo"]), "SBGR": ("de Guarulhos", ["Guarulhos"]),
           "SBKP": ("de Viracopos, em Campinas", ["Campinas"]), "SBRP": ("de Ribeirão Preto", ["Ribeirão Preto"]), "SBSR": ("de São José do Rio Preto", ["São José do Rio Preto"]),
           "SBSJ": ("de São José dos Campos", ["São José dos Campos"]), "SBDN": ("de Presidente Prudente", ["Presidente Prudente"]), "SBBU": ("de Bauru", ["Bauru"]),
           "SBAU": ("de Araçatuba", ["Araçatuba"]), "SBTA": ("de Taubaté", ["Taubaté"]), "SBGW": ("de Guaratinguetá", ["Guaratinguetá"])},
}


def norm(s) -> str:
    return " ".join(unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower().split())


def config(raiz=RAIZ) -> dict:
    return json.loads((Path(raiz) / "config/cidades_principais.json").read_text(encoding="utf-8"))


def baixar(url, espera=25) -> bytes:
    with urlopen(Request(url, headers=UA), timeout=espera) as r:
        return r.read(20_000_000)


# ------------------------------------------------------- 1) o que foi avisado ---
_ALERTA = re.compile(r"Amanhã tem (?:alerta (?P<cor>laranja|vermelho)|aviso oficial) de (?P<evento>[^:,.]+?)"
                     r" (?:em|no|na|nos|nas) (?P<onde>[A-ZÀ-Ý].*)", re.S)
_VOLUME = re.compile(r"Se você mora em (?P<nomes>.+?), preste atenção!.*?milímetros", re.S)


def ler_gancho(texto: str) -> dict | None:
    """O alerta que abriu o vídeo, a partir da própria fala publicada."""
    texto = " ".join(str(texto or "").split())
    m = _ALERTA.search(texto)
    if m:
        frase = re.split(r"\.(?!\d)", m["onde"])[0]
        if "principalmente" in frase:
            frase = frase.split("principalmente", 1)[1]
        else:
            frase = frase.rsplit(",", 1)[0] if "," in frase else ""
        frase = frase.replace("na capital", "[capital]")
        nomes = [re.sub(r"^\s*(?:em|no|na|nos|nas)\s+", "", x).strip() for x in re.split(r",|\se\s", frase)]
        return {"evento": m["evento"].strip().lower(), "cor": m["cor"], "faladas": [x for x in nomes if x]}
    m = _VOLUME.search(texto)
    if m and "amanhã" in texto:
        nomes = [x.strip() for x in re.split(r",|\se\s|\sou\s", m["nomes"])]
        return {"evento": "grande volume de chuva", "cor": None,
                "faladas": [x for x in nomes if x and not x.startswith(("outras", "outros"))]}
    return None


def dados_do_aviso(batidas, snapshot=None) -> dict | None:
    """Vai no registro da publicação das 18h: o que exatamente foi avisado."""
    if not batidas:
        return None
    aviso = ler_gancho(batidas[0].get("fala"))
    if not aviso:
        return None
    dados = batidas[0].get("dados") or {}
    if dados.get("localidades"):
        aviso["cidades"] = list(dados["localidades"])
    elif dados.get("fonte_painel") and snapshot:
        try:
            import alerta_completo as ac
            g = ac._dados_noite(snapshot)[0][0]
            aviso.update(cidades=g["cidades"], inicio=g["ini"].isoformat(), fim=g["fim"].isoformat())
        except Exception as erro:
            print(f"[previsto] lista completa do aviso não guardada ({erro!r})")
    return aviso


def _registros(raiz: Path):
    """(quando foi ao ar, era o Reel das 18h?, retencao) dos vídeos publicados de fato."""
    def ler(p):
        try:
            return json.loads((raiz / p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    for i in ler("data/editorial_queue.json") or []:
        if i.get("status") == "published" and i.get("media_id"):
            yield i.get("published_at"), str(i.get("format", "")).startswith("amanha"), i.get("retencao") or {}
    d = ler("data/publicacoes.json")                                    # Brasília
    for k, v in (d.items() if isinstance(d, dict) else ()):
        if isinstance(v, dict) and v.get("media_id"):
            yield v.get("publicado_em"), k.endswith(":noite"), v.get("retencao") or {}
    for v in ler("data/registro_formatos.json") or []:                   # Sul Fluminense
        if isinstance(v, dict) and v.get("media_id"):
            yield v.get("publicado_em_utc"), v.get("quando") == "amanha", v.get("retencao") or {}
    for f in sorted((raiz / "data/instagram").glob("20??-??-??-*-REELS.json"))[-12:]:   # São Paulo
        v = ler(f.relative_to(raiz)) or {}
        if v.get("published") and v.get("media_id"):
            dia, noite = datetime.fromisoformat(f.name[:10]), "-hoje-" not in unicodedata.normalize("NFC", f.name)
            hora = dia - timedelta(days=1) + timedelta(hours=18) if noite else dia + timedelta(hours=6)
            yield hora.replace(tzinfo=ZoneInfo("America/Sao_Paulo")).isoformat(), noite, v.get("retencao") or {}


def avisos_a_confirmar(raiz, agora, tz) -> list:
    """Alertas publicados às 18h para ontem ou hoje, ainda não confirmados em vídeo."""
    regs = []
    for quando, noite, ret in _registros(Path(raiz)):
        try:
            q = datetime.fromisoformat(str(quando).replace("Z", "+00:00"))
            regs.append(((q if q.tzinfo else q.replace(tzinfo=tz)).astimezone(tz), noite, ret))
        except ValueError:
            continue
    ditos = [(q, r["confirmou"]) for q, _, r in regs if isinstance(r.get("confirmou"), dict)]
    saida = []
    for q, noite, ret in regs:
        if not noite or q > agora:
            continue
        aviso = ret.get("aviso") if isinstance(ret.get("aviso"), dict) else ler_gancho(ret.get("gancho"))
        dia = (q + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        if not aviso or not 0 <= (agora.date() - dia.date()).days <= 1:
            continue
        calor = "calor" in norm(aviso["evento"])
        if any(c.get("dia") == dia.date().isoformat()
               or (calor and "calor" in norm(c.get("evento")) and agora - quem < timedelta(days=5)) for quem, c in ditos):
            continue
        ini, fim = dia, dia + timedelta(days=1)
        if aviso.get("inicio"):
            ini = max(ini, datetime.fromisoformat(aviso["inicio"]).astimezone(tz))
        if aviso.get("fim"):
            fim = min(fim, datetime.fromisoformat(aviso["fim"]).astimezone(tz))
        if ini < min(fim, agora):
            saida.append(dict(aviso, dia=dia.date().isoformat(), publicado=q, ini=ini, ate=min(fim, agora)))
    return sorted(saida, key=lambda a: a["publicado"], reverse=True)


# --------------------------------------------------------- 2) o que aconteceu ---
def tipo_do_evento(evento) -> set:
    e = norm(evento)
    if "calor" in e:
        return {"calor"}
    if "tempestade" in e or "temporal" in e or "ciclone" in e:
        return {"raio", "vento", "chuva", "granizo"}
    if "granizo" in e:
        return {"granizo"}
    if "vend" in e or "vento" in e or "tornado" in e:
        return {"vento"}
    if "chuva" in e or "alagamento" in e or "inundac" in e:
        return {"chuva"}
    return set()


def _na_area(cidade, aviso, cfg) -> int:
    """0 = fora do aviso; 2 = citada na voz; 1 = na lista do aviso."""
    c = norm(cidade)
    faladas = {norm(cfg["capital"]) if x == "[capital]" else norm(x) for x in aviso["faladas"]}
    area = {norm(x) for x in cfg.get("area") or []}
    if area and c not in area:
        return 0
    return 2 if c in faladas else 1 if c in {norm(x) for x in aviso.get("cidades") or []} else 0


def ler_metar(bruto: str) -> dict:
    """Só o que a estação observou nela mesma: VCTS (vizinhança) e RETS (já passou) não contam."""
    corpo = bruto.split(" RMK")[0].split()
    fen = [t for t in corpo[2:] if re.fullmatch(r"[-+]?(?:TS|SH)?(?:RA|DZ|GR|GS|SN|PL)*", t) and t]
    r = next((re.fullmatch(r"(?:\d{3}|VRB)\d{2,3}G(\d{2,3})KT", t) for t in corpo if re.fullmatch(r"(?:\d{3}|VRB)\d{2,3}G\d{2,3}KT", t)), None)
    t = next((re.fullmatch(r"(M?\d{2})/(?:M?\d{2}|//)", x) for x in corpo if re.fullmatch(r"(M?\d{2})/(?:M?\d{2}|//)", x)), None)
    return {"raio": any(re.match(r"[-+]?TS", x) for x in fen), "granizo": any(re.search(r"GR|GS", x) for x in fen),
            "rajada": round(int(r[1]) * 1.852) if r and int(r[1]) <= 90 else None,
            "temp": int(t[1].replace("M", "-")) if t else None}


def fatos_do_aeroporto(aviso, cfg, tipos, buscar=baixar) -> list:
    locais = {k: v for k, v in AEROPORTOS.get(cfg["uf"], {}).items() if any(_na_area(c, aviso, cfg) for c in v[1])}
    if not locais or not tipos & {"raio", "vento", "granizo", "calor"}:
        return []
    fatos = {}
    for m in json.loads(buscar(METAR.format(",".join(locais))) or b"[]"):
        quando = datetime.fromtimestamp(m["obsTime"], timezone.utc)
        if m.get("icaoId") not in locais or not aviso["ini"] <= quando <= aviso["ate"]:
            continue
        nome, cidades = locais[m["icaoId"]]
        nome += "," * ("," in nome)            # "o aeroporto do Galeão, no Rio, marcou"
        perto = max(_na_area(c, aviso, cfg) for c in cidades)
        o = ler_metar(m.get("rawOb") or "")
        achados = []
        if "granizo" in tipos and o["granizo"]:
            achados.append(("granizo", 90, 0, f"o aeroporto {nome} registrou granizo", "GRANIZO", None))
        if "vento" in tipos and (o["rajada"] or 0) >= RAJADA_KMH:
            achados.append(("vento", 80, o["rajada"], f"o aeroporto {nome} registrou rajada de {o['rajada']} quilômetros por hora", None, f"{o['rajada']} km/h"))
        if "raio" in tipos and o["raio"]:
            achados.append(("raio", 40, 0, f"o aeroporto {nome} registrou trovoada", "TROVOADA", None))
        if "calor" in tipos and CALOR_C <= (o["temp"] or 0) <= 47:
            achados.append(("calor", 70, o["temp"], f"o aeroporto {nome} marcou {o['temp']} graus", None, f"{o['temp']}°"))
        for tipo, peso, valor, frase, _, numero in achados:
            f = dict(tipo=tipo, peso=peso, valor=valor, perto=perto, frase=frase, numero=numero, local=cidades[0],
                     quando=quando.isoformat(), fonte=f"medição do aeroporto (METAR {m['icaoId']})")
            k = (tipo, m["icaoId"])
            if k not in fatos or valor > fatos[k]["valor"]:
                fatos[k] = f
    return list(fatos.values())


def fatos_da_chuva(aviso, cfg, tipos, buscar=baixar, agora=None) -> list:
    """Acumulado que cabe inteiro dentro da validade do aviso. Exige um segundo pluviômetro."""
    agora = agora or datetime.now(timezone.utc)
    horas = (agora - aviso["ini"]).total_seconds() / 3600
    janela = next((h for h in (24, 12, 6, 3, 1) if h <= horas), None)
    if "chuva" not in tipos or not janela or agora - aviso["ate"] > timedelta(hours=8):
        return []
    por = {}
    for e in json.loads(buscar(CEMADEN.format(cfg["uf"])) or b"[]"):
        try:
            visto = datetime.strptime(e["datahoraUltimovalor"], "%d/%m/%y %H:%M").replace(tzinfo=timezone.utc)
            mm = float(e[f"acc{janela}hr"])
        except (KeyError, TypeError, ValueError):
            continue
        if timedelta(0) - timedelta(minutes=15) <= agora - visto <= timedelta(hours=2) and 0 <= mm <= 400:
            por.setdefault(e.get("cidade"), []).append(mm)
    cadastro = {norm(c): c for c in [*(aviso.get("cidades") or []), *cfg.get("cidades", []), *aviso["faladas"]]}
    fatos = []
    for cidade, xs in por.items():
        perto, xs = _na_area(cidade, aviso, cfg), sorted(xs, reverse=True)
        if perto and len(xs) >= 2 and xs[0] >= CHUVA_MM and xs[1] >= CHUVA_MM / 2:
            mm, nome = round(xs[0]), cadastro.get(norm(cidade), str(cidade).title())
            fatos.append(dict(tipo="chuva", peso=85, valor=mm, perto=perto, numero=f"{mm} mm", local=nome,
                              frase=f"em {nome}, choveu {mm} milímetros em {janela} horas" if janela > 1 else f"em {nome}, choveu {mm} milímetros em uma hora",
                              quando=(agora - timedelta(hours=janela)).isoformat(), fonte="Cemaden"))
    return fatos


_NAO_E_FATO = re.compile(r"\b(alerta|alertas|aviso|avisos|risco|riscos|previs\w*|preve\w*|pode|podem|podera\w*|deve|devem|chance|chances|"
                         r"possibilidade|amanha|ontem|proxim\w*|vai|vao|atencao|veja como|saiba|anos?|mes|meses|semana passada|relembr\w*|simula\w*|"
                         r"fake|falso|historic\w*|inteligencia artificial|se prepara\w*|expectativa|tendencia|nao)\b")
_VERBO = re.compile(r"\b(atinge|atingiu|atingiram|causa|causou|causaram|provoca|provocou|provocaram|deixa|deixou|deixaram|derruba|derrubou|"
                    r"destelha|destelhou|arranca|arrancou|alaga|alagou|alagam|alagaram|inunda|inundou|registra|registrou|registram|cai|caiu|"
                    r"danifica|danificou|castiga|castigou|invade|invadiu|assusta|assustou)\b")
_TERMOS = {"vento": r"temporal|tempestade|vendaval|ventania|rajadas?", "granizo": r"granizo",
           "chuva": r"temporal|tempestade|chuvas?|alagament\w*|enxurrada|enchente", "raio": r"temporal|tempestade"}


def fatos_da_imprensa(aviso, cfg, tipos, buscar=baixar, pausa=2.5) -> list:
    tipos = tipos & set(_TERMOS)
    if not tipos:
        return []
    alvo = [cfg["capital"] if x == "[capital]" else x for x in aviso["faladas"]][:3]
    buscas = [f'"{c}" (temporal OR granizo OR vendaval OR alagamento) "{cfg["estado"]}" when:2d' for c in alvo]
    if not cfg.get("area"):
        buscas.append(f'(temporal OR granizo OR vendaval OR alagamento) "{cfg["estado"]}" when:2d')
    nomes = sorted({*alvo, *(aviso.get("cidades") or []), *cfg.get("cidades", [])}, key=len, reverse=True)
    nomes = [n for n in nomes if len(n) > 4 and _na_area(n, aviso, cfg)]
    grupos = {}
    for i, q in enumerate(buscas):
        if i:
            time.sleep(pausa)
        for item in ET.fromstring(buscar(NOTICIAS.format(quote_plus(q)))).iter("item"):
            try:
                quando = datetime.strptime(item.findtext("pubDate") or "", "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            fonte = item.find("source")
            site = urlparse(fonte.get("url") or "").hostname if fonte is not None else None
            titulo = norm(re.sub(r"\s+-\s+[^-]+$", "", item.findtext("title") or ""))
            if not site or not aviso["ini"] + timedelta(hours=8) <= quando <= aviso["ate"] + timedelta(hours=8):
                continue
            if _NAO_E_FATO.search(titulo) or not _VERBO.search(titulo):
                continue
            cidade = next((n for n in nomes if re.search(rf"(?<!\w){re.escape(norm(n))}(?!\w)", titulo)), None)
            if not cidade:
                continue
            for tipo in tipos:
                if re.search(rf"\b(?:{_TERMOS[tipo]})\b", titulo):
                    grupos.setdefault((tipo, cidade), {})[".".join(site.split(".")[-3:]) if site.endswith(".br") else ".".join(site.split(".")[-2:])] = (titulo, quando)
    fatos = []
    for (tipo, cidade), sites in grupos.items():
        if len(sites) >= 2 and len({t for t, _ in sites.values()}) >= 2:      # duas redações, não a mesma nota copiada
            que = {"granizo": "caiu granizo", "chuva": "a chuva causou transtornos", "vento": "houve temporal", "raio": "houve temporal"}[tipo]
            fatos.append(dict(tipo=tipo, peso={"granizo": 64, "chuva": 60, "vento": 62, "raio": 61}[tipo], valor=len(sites), perto=_na_area(cidade, aviso, cfg),
                              frase=f"{que} em {cidade}, segundo a imprensa", numero=None, local=cidade,
                              quando=min(q for _, q in sites.values()).isoformat(), fonte="Imprensa: " + ", ".join(sorted(sites)[:3])))
    return fatos


# ------------------------------------------------------------- 3) a frase ---
def _dia_falado(d, hoje) -> str:
    return {0: "hoje", 1: "ontem", 2: "anteontem"}.get((hoje - d).days, f"no dia {d.day}")


def _com_artigo(evento) -> str:
    e = norm(evento)
    artigo = "as " if e.startswith(("chuvas", "rajadas")) else "a " if e.startswith(("onda", "tempestade", "chuva", "inundac")) else "o "
    return artigo + evento


def confirmar(turno, raiz=RAIZ, agora=None, buscar=baixar, pausa=2.5) -> dict | None:
    """Confirmação para o vídeo deste turno ('manha' ou 'noite'), ou None."""
    if os.environ.get("PREVISTO_CONFIRMADO", "1").strip() == "0":
        return None
    cfg = config(raiz)
    tz = ZoneInfo(cfg.get("timezone") or "America/Sao_Paulo")
    agora = (agora or datetime.now(timezone.utc)).astimezone(tz)
    for aviso in avisos_a_confirmar(raiz, agora, tz):
        tipos, fatos = tipo_do_evento(aviso["evento"]), []
        for nome, fonte in (("aeroporto", lambda: fatos_do_aeroporto(aviso, cfg, tipos, buscar)),
                            ("Cemaden", lambda: fatos_da_chuva(aviso, cfg, tipos, buscar, agora)),
                            ("imprensa", lambda: fatos_da_imprensa(aviso, cfg, tipos, buscar, pausa))):
            try:
                fatos += fonte()
            except Exception as erro:
                print(f"[previsto] {nome} fora do ar ({type(erro).__name__}: {str(erro)[:120]})")
        # Às 6h do próprio dia do aviso só entra fato forte: o resto do dia ainda vem aí.
        if turno == "manha" and aviso["dia"] == agora.date().isoformat():
            fatos = [f for f in fatos if f["peso"] >= 80]
        print(f"[previsto] {aviso['evento']} para {aviso['dia']}: {len(fatos)} fato(s) comprovado(s)")
        if not fatos:
            continue
        f = max(fatos, key=lambda x: (x["peso"], x["perto"], x["valor"]))
        dito = _dia_falado(aviso["publicado"].date(), agora.date())
        foi = _dia_falado(datetime.fromisoformat(aviso["dia"]).date(), agora.date())
        fala = f"Conforme previsto: {dito} avisamos sobre {_com_artigo(aviso['evento'])}, e {foi} aconteceu: {f['frase']}."
        c = dict(fala=fala, numero=f["numero"], local=f["local"], tema={"raio": "temporal", "calor": "calor", "vento": "vento", "granizo": "granizo", "chuva": "chuva"}[f["tipo"]],
                 fonte=f["fonte"], quando=f["quando"], registro={"dia": aviso["dia"], "evento": aviso["evento"], "fonte": f["fonte"], "fato": f["frase"]})
        print(f"[previsto] {fala} ({f['fonte']})")
        return c
    return None


def tentar(turno, raiz=RAIZ) -> dict | None:
    """Como confirmar(), mas nunca derruba o Reel. Guarda o resultado para a legenda e o registro."""
    arq = Path(raiz) / ARQUIVO
    try:
        arq.unlink(missing_ok=True)
        c = confirmar(turno, raiz)
        if c:
            arq.parent.mkdir(parents=True, exist_ok=True)
            arq.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
        return c
    except Exception as erro:
        print(f"[previsto] sem confirmação ({erro!r})")
        return None


def do_disco(raiz=RAIZ) -> dict | None:
    try:
        return json.loads((Path(raiz) / ARQUIVO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def batida(c) -> dict:
    """Uma cena curta: o número medido em destaque ou, sem número, a frase na tela."""
    dados = {"aviso_breve": True, "destaque_local": True, "previsto_confirmado": True}
    if c.get("numero"):
        dados.update(numero=c["numero"], sub="PREVISTO E CONFIRMADO", titulo="PREVISTO E CONFIRMADO", tema=c["tema"], local=c["local"].upper())
    return {"tipo": "gancho" if c.get("numero") else "nenhum", "fala": c["fala"], "legenda": c["fala"], "dados": dados}


def inserir(batidas, c) -> list:
    """Logo depois do quadro de cidades: não atrasa o quadro e vem antes de dicas e despedida."""
    if not c:
        return batidas
    q = [i for i, b in enumerate(batidas) if b.get("tipo") == "resumo"]
    pos = q[-1] + 1 if q else max(1, len(batidas) - 1)
    return [*batidas[:pos], batida(c), *batidas[pos:]]


def na_legenda(texto, c=None, limite=2200) -> str:
    """Acrescenta a confirmação, com a fonte, depois do primeiro parágrafo."""
    c = c or do_disco()
    if not c or c["fala"] in texto:
        return texto
    topo, sep, resto = texto.partition("\n\n")
    novo = f"{topo}\n\n{c['fala']} Fonte: {c['fonte'].removeprefix('Imprensa: ')}." + (sep + resto if resto else "")
    return novo if len(novo) <= limite else texto


def no_registro(retencao: dict, batidas=None, snapshot=None, c=None) -> dict:
    """Acrescenta ao registro da publicação o aviso feito e a confirmação dita."""
    try:
        aviso = dados_do_aviso(batidas, snapshot)
        if aviso:
            retencao["aviso"] = aviso
        c = c or do_disco()
        if c:
            retencao["confirmou"] = c["registro"]
    except Exception as erro:
        print(f"[previsto] registro sem o aviso ({erro!r})")
    return retencao


if __name__ == "__main__":
    print(json.dumps(confirmar(sys.argv[1] if len(sys.argv) > 1 else "manha"), ensure_ascii=False, indent=1))
