"""27/12/2026: aviso VERMELHO de onda de calor do INMET (56876) era ignorado por este canal."""
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

UF, IBGE, ESTADO, CANAL = ('MG', '31', 'Minas Gerais', '@previsaomg')
CIDADES = [('Belo Horizonte', '3106200'), ('Uberlândia', '3170206'), ('Juiz de Fora', '3136702'), ('Montes Claros', '3143302'), ('Contagem', '3118601')]
TZ = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 28, 13, 40, tzinfo=TZ)
MUN = ", ".join(f"{n} - {UF} ({c})" for n, c in CIDADES)
CAP = f"""<?xml version="1.0" encoding="UTF-8"?><alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
<identifier>urn:oid:2.49.0.0.76.0.2026.28999.1</identifier><sender>info.aviso@inmet.gov.br</sender>
<sent>2026-12-27T11:43:24-03:00</sent><status>Actual</status><msgType>Alert</msgType><scope>Public</scope>
<info><language>pt-BR</language><event>Onda de Calor</event><severity>Extreme</severity>
<onset>2026-12-27T08:45:00-03:00</onset><expires>2026-12-29T23:59:00-03:00</expires>
<description>INMET publica aviso iniciando em: 27/12/2026 08:45. Risco à saúde. Temperatura 5ºC acima da média por período maior do que 5 dias. </description>
<instruction>Contate a Defesa Civil (telefone: 199).</instruction><web>https://avisos.inmet.gov.br/56876</web>
<parameter><valueName>Municipios</valueName><value>{MUN}</value></parameter></info></alert>"""


def ler():
    from scripts.monitor_alertas import ler_cap
    import yaml
    raiz = Path(__file__).resolve().parents[1]   # a regra real do canal, não a de referência dos testes
    regra = yaml.safe_load((raiz / "config/thresholds.yml").read_text(encoding="utf-8"))["thresholds"]["severe_weather"]
    return ler_cap(CAP, {c: n for n, c in CIDADES}, AGORA, regra)


def texto(avisos):
    from scripts.monitor_alertas import consolidar_avisos, roteiro_consolidado
    r = roteiro_consolidado(avisos, consolidar_avisos(avisos, AGORA, {"INMET": "ok"}))
    return " ".join(f["fala"] for f in r["falas"]), r["legenda"]


def test_onda_de_calor_e_aceita_e_continua_no_dia_seguinte(tmp_path):
    from politica_alertas import filtrar_oficiais
    avisos = ler()
    assert len(avisos) == 1 and "calor" in avisos[0]["tipo"]
    assert len(avisos[0]["cidades"]) == len(CIDADES)
    assert filtrar_oficiais(avisos, AGORA, raiz=str(tmp_path))[0] == avisos


def test_falas_do_calor():
    falas, legenda = texto(ler())
    tudo = (falas + " " + legenda).lower()
    assert "vermelho" in falas.lower() and "onda de calor" in falas.lower()
    assert "graus acima da média" in falas and "publica aviso" not in tudo
    assert "sol forte" in falas and "alagad" not in tudo and "abrigo" not in tudo
