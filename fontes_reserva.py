"""Fontes de reserva da rede de alertas (22/12/2026). Canônico em previsao-modelo; cópia igual em cada canal.

A consulta de cada canal roda por aqui, sem mudar as regras editoriais dela:

    python fontes_reserva.py [opções] -- plantao_sc.coletar

O que acrescenta, nesta ordem, só quando a fonte ao vivo falha:
1. INMET, Defesa Civil (IDAP) e cadastro do IBGE: última cópia guardada pelo
   robô central (previsao-modelo, ramo avisos-cache), se tiver menos de 3 h.
   A validade de cada aviso continua sendo conferida pelo canal.
   Se só o detalhe de um aviso do INMET der erro (22/12/2026: o 56801 dava 500
   para todos e parava o PR), ele é montado com os dados da lista oficial.
2. Open-Meteo: MET Norway, só nas cidades do lote que falhou, no lugar de UM
   dos dois modelos. Ela não informa rajada no Brasil: usamos o vento médio,
   que nunca passa da rajada, então não cria alerta de vento que não existe.
   Se os dois modelos faltarem e a MET Norway indicar risco, isso não conta
   como dois modelos de acordo: a consulta fica inconclusiva.
3. Tudo fora do ar: tenta de novo a cada 10 min até as 15h (--ate), só no
   disparo das 13h40 (repository_dispatch).

Também corrige a hora de emissão dos avisos do INMET (ver corrigir_emissao).
O que foi usado fica em output/fontes_reserva.json e no resumo da execução.
"""
from __future__ import annotations

import ast
import base64
import datetime as dt
import gzip
import io
import json
import os
import re
import runpy
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
COPIA = os.environ.get("AVISOS_CACHE_URL") or \
    "https://raw.githubusercontent.com/pabloramoa-dev/previsao-modelo/avisos-cache/avisos.json.gz"
IDADE_MAX = dt.timedelta(hours=3)
IDADE_MAX_CADASTRO = dt.timedelta(days=120)
REGISTRO = Path("output/fontes_reserva.json")
LISTA_INMET = "https://apiprevmet3.inmet.gov.br/avisos/ativos"
UA = {"User-Agent": "PrevisaoRede/1.0 github.com/pabloramoa-dev/previsao-modelo"}
MET = "https://api.met.no/weatherapi/locationforecast/2.0/complete"

H_INMET = "apiprevmet3.inmet.gov.br"
H_IDAP = ("idapfile.mdr.gov.br", "idap.mdr.gov.br", "idapfile.midr.gov.br")
H_IBGE = "servicodados.ibge.gov.br"
H_MODELOS = "api.open-meteo.com"
H_PAINEL_RJ = "painelcemadenrj.defesacivil.rj.gov.br"


def fonte_de(url: str) -> str | None:
    p = urlsplit(url)
    if p.hostname == H_INMET and p.path.startswith("/avisos"):
        return "INMET"
    if p.hostname in H_IDAP:
        return "Defesa Civil (IDAP)"
    if p.hostname == H_IBGE:
        return "Cadastro IBGE"
    if p.hostname == H_MODELOS and p.path == "/v1/forecast":
        return "Open-Meteo"
    if p.hostname == H_PAINEL_RJ:
        return "Painel Cemaden-RJ"
    return None


try:
    from requests import RequestException as _Base
except ImportError:
    _Base = OSError


class ErroSemReserva(_Base):
    """Fonte fora do ar e sem reserva válida."""


class Reserva:
    def __init__(self, espera=(2, 5)):
        self.espera = espera
        self.trava = threading.RLock()
        self.copia = None          # None = ainda não baixada; {} = indisponível
        self.quedas = {}           # fonte -> pedidos seguidos sem resposta
        self.met_cidades = {}      # (lat, lon) -> já usou MET no lugar de um modelo
        self.met_dados = {}
        self.lista_inmet = None    # última lista de avisos recebida nesta consulta
        self.uso = {"copia": {}, "met_norway": [], "montados": [], "sem_resposta": {}}

    # ---------------------------------------------------------- registro ---
    def gravar(self):
        with self.trava:
            REGISTRO.parent.mkdir(parents=True, exist_ok=True)
            REGISTRO.write_text(json.dumps(self.uso, ensure_ascii=False, indent=2), encoding="utf-8")

    def falhou(self, fonte, motivo):
        with self.trava:
            self.uso["sem_resposta"][fonte] = str(motivo)[:200]
            self.gravar()

    # ------------------------------------------------------------- cópia ---
    def _baixar_copia(self, get):
        with self.trava:
            if self.copia is None:
                self.copia = {}
                for i in range(3):
                    try:
                        r = get(COPIA, headers=UA, timeout=(10, 40))
                        r.raise_for_status()
                        self.copia = json.loads(gzip.decompress(r.content))["itens"]
                        break
                    except Exception as exc:  # noqa: BLE001
                        print("[reserva] cópia central indisponível:", type(exc).__name__)
                        time.sleep(self.espera[0] * i)
            return self.copia

    def da_copia(self, url, fonte, get):
        item = self._baixar_copia(get).get(url)
        if not item:
            return None
        em = dt.datetime.fromisoformat(item["em"])
        idade = dt.datetime.now(dt.timezone.utc) - em
        if idade > (IDADE_MAX_CADASTRO if fonte == "Cadastro IBGE" else IDADE_MAX):
            print(f"[reserva] cópia de {fonte} velha demais ({idade}); não usada")
            return None
        with self.trava:
            antigo = self.uso["copia"].get(fonte)
            self.uso["copia"][fonte] = min(antigo, item["em"]) if antigo else item["em"]
            self.gravar()
        return base64.b64decode(item["b64"]), item.get("tipo") or "application/octet-stream"

    def detalhe_inmet(self, url, get):
        """Detalhe (CAP) de um aviso, montado com a lista oficial do próprio INMET."""
        ident = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        if "/avisos/rss/" not in url or not ident.isdigit():
            return None
        lista = self.lista_inmet
        if lista is None:
            achado = self.da_copia(LISTA_INMET, "INMET", get)
            lista = achado and achado[0]
        if not lista:
            return None
        j = json.loads(lista)
        aviso = next((a for a in j["hoje"] + j["futuro"] if str(a["id"]) == ident), None)
        if aviso is None:
            return None
        cap = montar_cap(aviso)
        with self.trava:
            if ident not in self.uso["montados"]:
                self.uso["montados"].append(ident)
            self.gravar()
        return cap, "text/xml"

    # -------------------------------------------------------- MET Norway ---
    def _met_cidade(self, lat, lon, campos, get):
        chave = (round(float(lat), 4), round(float(lon), 4))
        if chave not in self.met_dados:
            for i in range(3):
                r = get(MET, params={"lat": chave[0], "lon": chave[1]}, headers=UA, timeout=(10, 30))
                if r.status_code < 400:
                    break
                time.sleep(self.espera[0] * (i + 1))
            r.raise_for_status()
            self.met_dados[chave] = r.json()["properties"]["timeseries"]
        return chave, converter_met(self.met_dados[chave], campos)

    def modelos(self, params, get):
        """Mesmo formato do Open-Meteo, a partir da MET Norway."""
        modelo = str(params.get("models") or "")
        campos = [c for c in str(params.get("hourly") or "").split(",") if c]
        if not modelo or "," in modelo or not campos or set(campos) - set(UNIDADES):
            return None
        if params.get("wind_speed_unit") != "kmh":
            return None
        pares = list(zip(str(params["latitude"]).split(","), str(params["longitude"]).split(",")))
        with ThreadPoolExecutor(max_workers=4) as pool:
            dados = list(pool.map(lambda p: self._met_cidade(p[0], p[1], campos, get), pares))
        for chave, h in dados:
            outro = self.met_cidades.get(chave)
            # A mesma MET Norway não pode valer pelos dois modelos. E, onde o canal
            # tira a mínima do dia do primeiro modelo (ICON), ela só tem as horas
            # que faltam: nesses casos serve para descartar risco, não para afirmar.
            repetida = outro is not None and outro != modelo
            parcial = "temperature_2m" in campos and modelo.startswith("icon")
            if (repetida or parcial) and tem_risco(h):
                raise ValueError("MET Norway indica risco sem um segundo modelo para confirmar")
        with self.trava:
            for chave, _ in dados:
                self.met_cidades.setdefault(chave, modelo)
            if modelo not in self.uso["met_norway"]:
                self.uso["met_norway"].append(modelo)
            self.gravar()
        saida = [{"latitude": c[0], "longitude": c[1], "hourly": h,
                  "hourly_units": {"time": "iso8601", **{k: UNIDADES[k] for k in campos}},
                  "fonte": "MET Norway"} for c, h in dados]
        return json.dumps(saida if len(saida) > 1 else saida[0]).encode(), "application/json"

    # ------------------------------------------------------------ decisão ---
    def buscar(self, url, ao_vivo, get, params=None):
        """ao_vivo() devolve resposta com status_code; get é o requests.get original.
        Devolve ("vivo", resposta) ou ("reserva", bytes, tipo). Sem saída, repete o erro."""
        fonte = fonte_de(url)
        erro = resposta = None
        # Fonte que já caiu seguidas vezes nesta consulta: não esperar de novo em cada pedido.
        quedas, erro_txt = self.quedas.get(fonte, 0), "fora do ar em 4 pedidos seguidos"
        tentativas = 0 if quedas >= 4 else 1 if quedas >= 2 else 1 + len(self.espera)
        for i in range(tentativas):
            try:
                resposta = ao_vivo()
                erro = None
                if resposta.status_code < 400:
                    self.quedas[fonte] = 0
                    if url == LISTA_INMET:
                        self.lista_inmet = resposta.content
                    return "vivo", resposta
                if resposta.status_code < 500 and resposta.status_code not in (403, 408, 429):
                    return "vivo", resposta
                erro_txt = f"HTTP {resposta.status_code}"
            except Exception as exc:  # noqa: BLE001
                erro, erro_txt = exc, f"{type(exc).__name__}: {exc}"
            if i < tentativas - 1:
                time.sleep(self.espera[i])
        with self.trava:
            self.quedas[fonte] = self.quedas.get(fonte, 0) + 1
        try:
            if fonte == "Open-Meteo":
                achado = self.modelos(params or {}, get)
            elif fonte == "Painel Cemaden-RJ":
                achado = None
            else:
                achado = self.da_copia(url, fonte, get)
                if fonte == "INMET":
                    achado = achado or self.detalhe_inmet(url, get)
        except Exception as exc:  # noqa: BLE001
            erro_txt += f" | reserva: {exc}"
            achado = None
        if achado:
            print(f"[reserva] {fonte} fora do ar ({erro_txt[:90]}); usando "
                  + ("MET Norway" if fonte == "Open-Meteo" else "a cópia central"))
            return ("reserva", *achado)
        self.falhou(fonte, erro_txt)
        if resposta is not None and erro is None:
            return "vivo", resposta
        # Aqui já houve novas tentativas: este erro não pede outra rodada de espera ao canal.
        raise ErroSemReserva(f"{fonte} sem resposta: {erro_txt[:200]}") from erro


# --------------------------------------------------------- aviso do INMET ---
def corrigir_emissao(cap: bytes, agora=None) -> bytes:
    """O INMET carimba a emissão em UTC como se fosse -03:00 (visto em 22/12/2026:
    aviso das 10h28 com <sent>13:28:26-03:00). Os canais descartam emissão "no
    futuro", então o aviso ficava invisível por 3 h. Só corrige esse caso exato."""
    agora = agora or dt.datetime.now(TZ)
    m = re.search(rb"<sent>([^<]+)</sent>", cap)
    try:
        sent = dt.datetime.fromisoformat(m[1].decode())
    except (TypeError, ValueError):
        return cap
    if sent.utcoffset() != dt.timedelta(hours=-3) or sent <= agora:
        return cap
    certo = sent - dt.timedelta(hours=3)
    if certo > agora + dt.timedelta(minutes=5):
        return cap
    return cap.replace(m[0], f"<sent>{certo.isoformat()}</sent>".encode(), 1)


GRAU_INMET = {"perigo potencial": "Moderate", "perigo": "Severe", "grande perigo": "Extreme"}


def montar_cap(a) -> bytes:
    """Lista oficial -> mesmo formato CAP do detalhe. Falta algo essencial: erro, nunca suposição."""
    from xml.sax.saxutils import escape

    def texto(v):
        try:
            v = ast.literal_eval(v) if isinstance(v, str) and v.lstrip().startswith("[") else v
        except (ValueError, SyntaxError):
            pass
        return " ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v or "")

    def hora(dia, h):
        return dt.datetime.fromisoformat(f"{a[dia][:10]}T{a[h][:5]}").replace(tzinfo=TZ).isoformat()
    ident = str(int(a["id"]))
    if not a["codigo"] or not a["descricao"] or not a["municipios"]:
        raise ValueError("aviso sem dados essenciais na lista")
    campos = {"language": "pt-BR", "category": "Met", "event": a["descricao"],
              "severity": GRAU_INMET[a["severidade"].strip().lower()],
              "onset": hora("data_inicio", "hora_inicio"), "expires": hora("data_fim", "hora_fim"),
              "senderName": "Instituto Nacional de Meteorologia",
              "description": texto(a.get("riscos")), "instruction": texto(a.get("instrucoes")),
              "web": "https://avisos.inmet.gov.br/" + ident}
    municipios = re.sub(r"\),\s*", "), ", a["municipios"])
    emitido = dt.datetime.fromisoformat(a["created_at"][:10]).replace(tzinfo=TZ).isoformat()
    topo = {"identifier": a["codigo"], "sender": "info.aviso@inmet.gov.br", "sent": emitido,
            "status": "Actual", "msgType": "Cancel" if a.get("encerrado") else "Alert", "scope": "Public"}

    def tags(d):
        return "".join(f"<{k}>{escape(v)}</{k}>" for k, v in d.items())
    return ('<?xml version="1.0" encoding="UTF-8"?><alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">'
            + tags(topo) + "<info>" + tags(campos)
            + "<parameter><valueName>Municipios</valueName><value>" + escape(municipios)
            + "</value></parameter></info></alert>").encode()


# ------------------------------------------------------------ conversão MET ---
UNIDADES = {"precipitation": "mm", "wind_gusts_10m": "km/h", "wind_speed_10m": "km/h",
            "weather_code": "wmo code", "temperature_2m": "°C"}


def codigo_wmo(simbolo: str) -> int:
    s = simbolo or ""
    if "thunder" in s:
        return 95
    for trecho, cod in (("heavyrainshowers", 82), ("lightrainshowers", 80), ("rainshowers", 81),
                        ("heavyrain", 65), ("lightrain", 61), ("rain", 63), ("sleet", 67), ("snow", 73),
                        ("fog", 45), ("partlycloudy", 2), ("cloudy", 3), ("fair", 1), ("clearsky", 0)):
        if trecho in s:
            return cod
    raise ValueError("símbolo da MET Norway desconhecido: " + s)


def converter_met(serie, campos):
    """A chuva da MET vale para a hora SEGUINTE; a do Open-Meteo, para a ANTERIOR."""
    por_hora = {}
    for item in serie:
        t = dt.datetime.fromisoformat(item["time"].replace("Z", "+00:00")).astimezone(TZ)
        por_hora[t] = item["data"]
    out = {"time": [], **{c: [] for c in campos}}
    for t, d in sorted(por_hora.items()):
        antes = por_hora.get(t - dt.timedelta(hours=1), {}).get("next_1_hours")
        if not antes:
            continue
        inst = d["instant"]["details"]
        vento = round(float(inst["wind_speed"]) * 3.6, 1)
        rajada = inst.get("wind_speed_of_gust")
        valores = {"precipitation": float(antes["details"]["precipitation_amount"]),
                   "wind_speed_10m": vento,
                   "wind_gusts_10m": round(float(rajada) * 3.6, 1) if rajada is not None else vento,
                   "weather_code": codigo_wmo(antes["summary"]["symbol_code"]),
                   "temperature_2m": float(inst["air_temperature"])}
        out["time"].append(t.strftime("%Y-%m-%dT%H:%M"))
        for c in campos:
            out[c].append(valores[c])
    if len(out["time"]) < 25:
        raise ValueError("MET Norway sem 25 horas seguidas")
    return out


def tem_risco(h) -> bool:
    """Mesmos limites dos canais (20 mm/1h, 30/3h, 50/24h, rajada 60, trovoada)."""
    chuva = h.get("precipitation") or []
    if any(c >= 95 for c in h.get("weather_code") or []) or any(v >= 60 for v in h.get("wind_gusts_10m") or []):
        return True
    return any(sum(chuva[i:i + n]) >= lim for n, lim in ((1, 20), (3, 30), (24, 50)) for i in range(len(chuva)))


# -------------------------------------------------------------- instalação ---
def instalar(reserva=None):
    """Troca requests.get e urlopen; só mexe nas fontes conhecidas."""
    reserva = reserva or Reserva()
    import urllib.request as ur
    try:
        import requests
    except ImportError:
        requests = None

    urlopen_original = ur.urlopen

    def get_simples(url, params=None, headers=None, timeout=None):
        """Sem requests instalado (RS): o mínimo para baixar a cópia."""
        from urllib.parse import urlencode
        lim = timeout[1] if isinstance(timeout, tuple) else timeout
        with urlopen_original(ur.Request(url + ("?" + urlencode(params) if params else ""),
                                         headers=headers or {}), timeout=lim) as r:
            return _Simples(r.read(), r.status)

    get_original = requests.get if requests else get_simples

    if requests:
        def get(url, params=None, **kw):
            fonte = fonte_de(url)
            if not fonte:
                return get_original(url, params=params, **kw)
            if fonte == "Open-Meteo" and isinstance(kw.get("timeout"), (int, float, tuple)):
                kw["timeout"] = (20, 60)   # o aperto de mão lento é o que derrubava a Bahia
            r = reserva.buscar(url, lambda: get_original(url, params=params, **kw), get_original, params)
            if r[0] == "vivo":
                if fonte == "INMET" and "/avisos/rss/" in url and r[1].status_code == 200:
                    r[1]._content = corrigir_emissao(r[1].content)
                return r[1]
            resp = requests.Response()
            corpo = corrigir_emissao(r[1]) if fonte == "INMET" and "/avisos/rss/" in url else r[1]
            resp.status_code, resp._content, resp.url = 200, corpo, url
            resp.headers["Content-Type"] = r[2]
            resp.encoding = "utf-8"
            return resp
        requests.get = get

    def abrir(req, *a, **kw):
        url = req.full_url if hasattr(req, "full_url") else req
        if not fonte_de(url):
            return urlopen_original(req, *a, **kw)

        def ao_vivo():
            with urlopen_original(req, *a, **kw) as r:
                return _Simples(r.read(), r.status)
        r = reserva.buscar(url, ao_vivo, get_original)
        return _Arquivo(r[1].content if r[0] == "vivo" else r[1])
    ur.urlopen = abrir
    return reserva


class _Simples:
    def __init__(self, content, status):
        self.content, self.status_code = content, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return json.loads(self.content)


class _Arquivo(io.BytesIO):
    status = 200


# --------------------------------------------------- rótulo para os vídeos ---
def rotulo_modelos(padrao="ICON + GFS", reserva=" (reserva: MET Norway)"):
    """Texto da fonte dos modelos; cita a MET Norway quando ela entrou."""
    try:
        usou = json.loads(REGISTRO.read_text(encoding="utf-8")).get("met_norway")
    except (OSError, ValueError):
        usou = None
    return padrao + (reserva if usou else "")


# ---------------------------------------------------------- linha de comando ---
def _publicar_ligado():
    """O canal já decidiu publicar? (última linha publicar=/seguir= do passo)"""
    p = os.environ.get("GITHUB_OUTPUT")
    if not p or not Path(p).exists():
        return False
    m = re.findall(r"^(?:publicar|seguir)=(\w+)", Path(p).read_text(encoding="utf-8"), re.M)
    return bool(m) and m[-1].lower() in ("true", "sim")


def _uma_vez(etapas):
    REGISTRO.unlink(missing_ok=True)
    cod = 0
    for etapa in etapas:
        cod = subprocess.run([sys.executable, __file__, "--rodar", *etapa]).returncode
        if cod:
            break
    try:
        uso = json.loads(REGISTRO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        uso = {}
    return cod, uso


def executar(etapas, ate=None, pronto=None, so_oficiais=False, intervalo=600, dormir=time.sleep, agora=None):
    agora = agora or (lambda: dt.datetime.now(TZ))
    limite = None
    if ate and os.environ.get("GITHUB_EVENT_NAME") == "repository_dispatch":
        h, m = map(int, ate.split(":"))
        limite = agora().replace(hour=h, minute=m, second=0, microsecond=0)
    n = 0
    while True:
        n += 1
        cod, uso = _uma_vez(etapas)
        faltou = set(uso.get("sem_resposta") or {})
        if so_oficiais:
            faltou -= {"Open-Meteo"}
        if cod == 0 and (_publicar_ligado() or (pronto and Path(pronto).exists() and Path(pronto).stat().st_size)):
            break
        if cod == 0 and not faltou:
            break
        if limite and faltou and agora() + dt.timedelta(seconds=intervalo) <= limite:
            print(f"::warning::Sem resposta de {', '.join(sorted(faltou))}; nova tentativa em "
                  f"{intervalo // 60} min (até {ate})", flush=True)
            dormir(intervalo)
            continue
        if cod and n == 1 and not limite:
            dormir(20)
            continue
        break
    _resumo(uso, n)
    return cod


def _resumo(uso, n):
    linhas = []
    for f, em in (uso.get("copia") or {}).items():
        if f != "Cadastro IBGE":
            hora = dt.datetime.fromisoformat(em).astimezone(TZ)
            linhas.append(f"- {f}: fora do ar; usada a cópia central das {hora:%Hh%M}")
    if uso.get("montados"):
        linhas.append("- INMET: detalhe com erro em " + ", ".join(uso["montados"]) + "; usados os dados da lista oficial")
    if uso.get("met_norway"):
        linhas.append("- Open-Meteo: incompleto; MET Norway cobriu as cidades que faltaram")
    linhas += [f"- {f}: sem resposta e sem reserva" for f in (uso.get("sem_resposta") or {})]
    if n > 1:
        linhas.append(f"- Tentativas: {n}")
    if linhas:
        txt = "### Fontes de reserva\n" + "\n".join(linhas) + "\n"
        print(txt, flush=True)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(txt)


def main(argv):
    if argv[:1] == ["--rodar"]:
        sys.path[0] = os.getcwd()
        instalar()
        modulo, *resto = argv[1:]
        sys.argv = [modulo, *resto]
        runpy.run_module(modulo, run_name="__main__", alter_sys=True)
        return 0
    import argparse
    corte = argv.index("--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--ate", help="HH:MM: insistir até esta hora no disparo das 13h40")
    ap.add_argument("--pronto", help="arquivo que, se existir, indica alerta pronto")
    ap.add_argument("--so-oficiais", action="store_true", help="modelos fora do ar não pedem nova tentativa")
    a = ap.parse_args(argv[:corte])
    etapas = [[]]
    for x in argv[corte + 1:]:
        if x == "--e":
            etapas.append([])
        else:
            etapas[-1].append(x)
    return executar(etapas, a.ate, a.pronto, a.so_oficiais)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
