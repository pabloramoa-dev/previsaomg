"""Consultas do alerta completo: avisos do INMET válidos para amanhã (Reel das 18h)
e horário provável do pico (Reel de alerta).

    python fontes_reserva.py -- alerta_amanha output/snapshot.json

Grava snapshot["alerta_amanha"]. Se a consulta falhar, o Reel da noite sai como
sempre, sem o bloco de alerta, e o erro fica no log: este passo nunca derruba o
pipeline e nunca publica nada. O estado vem de config/cidades_principais.json.
"""
from __future__ import annotations

import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import alerta_completo as ac

CFG = ac.config()
TZ = ZoneInfo(CFG["timezone"])
INMET = "https://apiprevmet3.inmet.gov.br/avisos/ativos"
CAP = "https://apiprevmet3.inmet.gov.br/avisos/rss/"
MODELOS = "https://api.open-meteo.com/v1/forecast"
NS = {"c": "urn:oasis:names:tc:emergency:cap:1.2"}
TIPOS = {"tempestade": "temporal", "chuvas intensas": "chuva", "chuva intensa": "chuva",
         "acumulado de chuva": "chuva", "vendaval": "vento", "granizo": "granizo", "ciclone": "ciclone",
         "ciclone extratropical": "ciclone", "ciclone subtropical": "ciclone", "ciclone tropical": "ciclone",
         "onda de calor": "calor", "inundacao": "inundacao", "alagamento": "alagamento", "tornado": "tornado"}


def baixar(url, params=None):
    import requests          # só aqui: alguns plantões decidem antes de instalar as dependências
    for tentativa in range(3):
        try:
            r = requests.get(url, params=params, timeout=(15, 40),
                             headers={"User-Agent": "PrevisaoTempoBrasil/2.0 (avisos meteorologicos publicos)"})
            if r.status_code in (429, 500, 502, 503, 504) and tentativa < 2:
                time.sleep(2 ** tentativa)
                continue
            r.raise_for_status()
            return r
        except (requests.Timeout, requests.ConnectionError):
            if tentativa == 2:
                raise
            time.sleep(2 ** tentativa)


def do_canal(cidades):
    """Canal regional: só as cidades da área dele. Canal estadual: todas."""
    area = {ac.norm(c) for c in CFG.get("area") or []}
    return [c for c in cidades if ac.norm(c) in area] if area else cidades


def ler_cap(content, agora, limite):
    root = ET.fromstring(content)

    def topo(k):
        return root.findtext("c:" + k, "", NS)
    if root.tag != "{" + NS["c"] + "}alert":
        raise ValueError("Resposta INMET sem CAP reconhecido")
    if (topo("status") != "Actual" or topo("msgType") not in ("Alert", "Update") or topo("scope") != "Public"
            or not topo("sender").lower().endswith("@inmet.gov.br")):
        return []
    enviado = datetime.fromisoformat(topo("sent"))
    if enviado.tzinfo is None or enviado > agora + timedelta(minutes=5):
        return []
    saida = []
    for info in root.findall("c:info", NS):
        def v(k):
            return info.findtext("c:" + k, "", NS)
        tipo = TIPOS.get(ac.norm(v("event")))
        if v("language") not in ("pt-BR", "pt") or not tipo:
            continue
        ini, fim = datetime.fromisoformat(v("onset") or v("effective")), datetime.fromisoformat(v("expires"))
        if ini.tzinfo is None or fim.tzinfo is None or fim <= agora or ini >= fim or ini >= limite:
            continue
        texto = ";".join([p.findtext("c:value", "", NS) for p in info.findall("c:parameter", NS)
                          if ac.norm(p.findtext("c:valueName", "", NS)) == "municipios"]
                         + [a.findtext("c:areaDesc", "", NS) for a in info.findall("c:area", NS)])
        cidades = re.findall(r"(?:^|[,;])\s*([^,;]+?)\s*[-/]\s*" + CFG["uf"] + r"\b(?:\s*\(\d{7}\))?", texto, re.I)
        cidades = do_canal(sorted({c.strip() for c in cidades if c.strip()}, key=ac.norm))
        url = v("web")
        if not cidades or not url.startswith("https://avisos.inmet.gov.br/"):
            continue
        saida.append({"id": topo("identifier"), "fonte": "INMET", "url": url, "tipo": tipo, "evento": v("event"),
                      "severidade": v("severity"), "cidades": cidades, "inicio": ini.isoformat(),
                      "fim": fim.isoformat(), "emitido_em": enviado.isoformat(), "descricao": v("description")})
    return saida


def consultar(agora):
    """(avisos do estado até o fim de amanhã, ids cujo detalhe falhou)."""
    j = baixar(INMET).json()
    if not isinstance(j.get("hoje"), list) or not isinstance(j.get("futuro"), list):
        raise ValueError("Resposta INMET incompleta")
    limite = (agora + timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
    avisos, falhas = {}, []
    for ident in sorted({str(a["id"]) for a in j["hoje"] + j["futuro"]}):
        if not ident.isdigit():
            raise ValueError("ID INMET inválido")
        try:
            for a in ler_cap(baixar(CAP + ident).content, agora, limite):
                avisos[(a["id"], a["tipo"], a["inicio"])] = a
        except Exception as exc:  # um aviso com defeito não esconde os outros
            falhas.append(ident)
            print(f"::warning::Aviso INMET {ident} não lido: {type(exc).__name__}: {str(exc)[:160]}")
    return list(avisos.values()), falhas


def pico_no_snapshot(dados, snapshot):
    """Pico pela chuva hora a hora já coletada, só nas cidades do aviso."""
    dia = datetime.fromisoformat(dados["data"]).replace(tzinfo=TZ)
    locais = ((snapshot.get("forecast") or {}).get("tomorrow") or {}).get("locations") or []
    for a in dados["graves"]:
        if a["tipo"] == "calor":
            continue
        cid = {ac.norm(c) for c in a["cidades"]}
        series = []
        for l in locais:
            if ac.norm(l.get("name")) in cid:
                s = {}
                for r in l.get("hourly") or []:
                    t = datetime.fromisoformat(r["time"])
                    s[t if t.tzinfo else t.replace(tzinfo=TZ)] = r.get("precipitation")
                series.append(s)
        ini = max(datetime.fromisoformat(a["inicio"]), dia)
        fim = min(datetime.fromisoformat(a["fim"]), dia + timedelta(days=1))
        p = ac.pico(series, ini, fim) if len(series) >= 3 else None
        if p:
            a["pico"] = {"inicio": p[0].isoformat(), "fim": p[1].isoformat()}


def pico_dos_modelos(avisos, agora, locais=None):
    """Reel de alerta: ICON e GFS precisam concordar (até 2 h). Falhou, o alerta sai sem o pico."""
    try:
        if locais is None:
            import yaml
            locais = yaml.safe_load(Path("config/locais.yaml").read_text(encoding="utf-8"))["locations"]
        coord = {ac.norm(l["name"]): (l["latitude"], l["longitude"]) for l in locais}
        for a in avisos:
            if a.get("tipo") in ("calor", "umidade", "frio", "geada", "ressaca"):
                continue
            nomes = [c for c in ac.ordenar_cidades(a.get("cidades") or [], CFG) if ac.norm(c) in coord][:10]
            if len(nomes) < 2:
                continue
            picos = []
            for modelo in ("icon_seamless", "gfs_seamless"):
                j = baixar(MODELOS, {"latitude": ",".join(str(coord[ac.norm(c)][0]) for c in nomes),
                                     "longitude": ",".join(str(coord[ac.norm(c)][1]) for c in nomes),
                                     "hourly": "precipitation", "models": modelo, "timezone": CFG["timezone"],
                                     "forecast_days": 3, "wind_speed_unit": "kmh", "precipitation_unit": "mm"}).json()
                series = [{datetime.fromisoformat(t).replace(tzinfo=TZ): mm
                           for t, mm in zip(x["hourly"]["time"], x["hourly"]["precipitation"])} for x in j]
                picos.append(ac.pico(series, max(datetime.fromisoformat(a["inicio"]), agora),
                                     datetime.fromisoformat(a["fim"])))
            p, q = picos
            if p and q and abs(p[0] - q[0]) <= timedelta(hours=2):
                a["pico"] = {"inicio": min(p[0], q[0]).isoformat(), "fim": max(p[1], q[1]).isoformat()}
    except Exception as exc:
        print("[pico] não estimado:", type(exc).__name__, str(exc)[:160])
    return avisos


def completar(avisos, agora, locais=None):
    """Pico provável + cidades mais conhecidas primeiro (o 3D mostra as primeiras da lista)."""
    return [dict(a, cidades=ac.ordenar_cidades(a.get("cidades") or [], CFG))
            for a in pico_dos_modelos(avisos, agora, locais)]


def aplicar(caminho, agora=None):
    caminho = Path(caminho)
    snapshot = json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else {}
    agora = agora or datetime.now(TZ)
    try:
        avisos, falhas = consultar(agora)
        dados = ac.preparar_noite(avisos, agora, TZ)
        dados["falhas"] = falhas
        try:
            pico_no_snapshot(dados, snapshot)
        except Exception as exc:
            print(f"::warning::Pico não estimado: {type(exc).__name__}: {str(exc)[:160]}")
        print(f"[alerta_amanha] {dados['data']}: {len(dados['graves'])} laranja/vermelho, "
              f"{len(dados['amarelos'])} amarelo citado, {len(falhas)} sem leitura")
        for x in ac.agrupar(dados["graves"] + dados["amarelos"], TZ):
            print(ac.bloco(x), "\n")
    except Exception as exc:
        dados = {"erro": f"{type(exc).__name__}: {str(exc)[:200]}"}
        print("::warning::INMET indisponível; Reel da noite segue sem o bloco de alerta. " + dados["erro"])
    snapshot["alerta_amanha"] = dados
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    return dados


if __name__ == "__main__":
    aplicar(sys.argv[1] if len(sys.argv) > 1 else "output/snapshot.json")
