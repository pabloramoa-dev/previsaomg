"""Alerta completo e abertura do Reel das 18h com o aviso do INMET para amanhã.

Avisos fictícios, com os textos-padrão que o INMET usa em cada cor. Nada publica.
"""
import sys
import types
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import alerta_amanha as am  # noqa: E402
import alerta_completo as ac  # noqa: E402

CFG, TZ = ac.config(), am.TZ
BRT = "-03:00"                       # o INMET publica no horário de Brasília
AGORA = datetime(2026, 12, 27, 17, 40, tzinfo=TZ)
AREA = CFG.get("area") or []
MUITAS = AREA or CFG["cidades"]
LARANJA = ("INMET publica aviso iniciando em: 28/12/2026 10:00. Chuva entre 30 e 60 mm/h ou 50 e 100 mm/dia, "
           "ventos intensos (60-100 km/h), e queda de granizo. Risco de corte de energia elétrica.")
AMARELO = "Chuva entre 20 e 30 mm/h ou até 50 mm/dia, ventos intensos (40-60 km/h), e queda de granizo."
BASE = [dict(tipo="nenhum", fala="Abertura.", legenda="Abertura.", dados={}),
        dict(tipo="resumo", fala="Quadro.", legenda="Quadro.", dados={}),
        dict(tipo="cta", fala="Tchau.", legenda="Tchau.", dados={})]


def aviso(texto=LARANJA, sev="Severe", evento="Tempestade", tipo="temporal", cidades=None,
          ini="2026-12-28T10:00:00", fim="2026-12-28T20:00:00", **extra):
    return dict(id="teste", fonte="INMET", url="https://avisos.inmet.gov.br/1", tipo=tipo, evento=evento,
                severidade=sev, cidades=cidades or MUITAS, inicio=ini + BRT, fim=fim + BRT, descricao=texto, **extra)


def snap(avisos, data="2026-12-28"):
    return {"forecast": {"tomorrow": {"date": data}}, "alerta_amanha": ac.preparar_noite(avisos, AGORA, TZ)}


def test_reel_de_alerta_completo():
    beats, legenda = ac.refazer([], "x\nDefesa Civil 199 | Bombeiros 193.\n@canal", [aviso()], CFG["estado"], "@canal", AGORA, TZ)
    for trecho in ("Tempestade — laranja (INMET)", "Validade: de seg 28/12", "rajadas de 60 a 100 km/h",
                   "30 a 60 mm por hora", "com risco de granizo", CFG["cidades"][0], "@canal"):
        assert trecho in legenda, trecho
    assert len(legenda) <= 2200 and legenda == ac.sem_emoji(legenda)
    fala = " ".join(b["fala"] for b in beats)
    for trecho in ("60 a 100 quilômetros por hora", "granizo", *CFG["cidades"][:2]):
        assert trecho in fala, trecho
    assert [k for k, _ in beats[0]["dados"]["extras_painel"]] == ["VENTO", "CHUVA", "GRANIZO"]


def test_nao_inventa_o_que_o_aviso_nao_traz():
    x = ac.agrupar([aviso("INMET publica aviso iniciando em: 27/12/2026 08:45. Risco à saúde. Temperatura 5ºC acima da média.",
                          evento="Onda de Calor", tipo="calor")], TZ)[0]
    b = ac.bloco(x)
    assert "O que diz o aviso: Temperatura 5ºC acima da média" in b
    assert not any(k in b for k in ("Vento:", "Chuva:", "Granizo:", "Pico", "iniciando em"))


def test_laranja_abre_o_reel_da_noite():
    s = snap([aviso()])
    b = ac.abrir_noite(BASE, s)
    assert b[0]["fala"].startswith(f"Amanhã tem alerta laranja de tempestade ")
    assert "rajadas de até 100 quilômetros por hora, risco de granizo" in b[0]["fala"]
    assert CFG["cidades"][0] in b[0]["fala"] and b[-3:] == BASE
    leg = ac.legenda_noite("🌧️ Chuva", s)
    assert leg.startswith("ALERTA LARANJA PARA AMANHÃ (28/12)") and "🌧" not in leg
    assert all(t in leg for t in ("Validade:", "Vento:", "Chuva:", "Granizo:", "Cidades:"))


def test_amarelo_so_breve_e_so_se_for_amplo():
    b = ac.abrir_noite(BASE, snap([aviso(AMARELO, sev="Moderate", cidades=[CFG["capital"]])]))
    assert b[0] == BASE[0] and len(b) == 4 and "aviso amarelo de tempestade" in b[1]["fala"]
    outra = next(c for c in CFG["cidades"][::-1] if c != CFG["capital"])
    if CFG["total_municipios"] > 2:
        assert ac.abrir_noite(BASE, snap([aviso(AMARELO, sev="Moderate", cidades=[outra])])) == BASE


def test_sem_alerta_ou_de_outro_dia_segue_como_antes():
    hoje = aviso(ini="2026-12-27T10:00:00", fim="2026-12-27T22:00:00")
    for s in (snap([]), snap([hoje]), {"alerta_amanha": {"erro": "x"}}, {}, snap([aviso()], data="2026-12-29")):
        assert ac.abrir_noite(BASE, s) == BASE
        assert ac.legenda_noite("Texto", s) == "Texto"


def test_inmet_fora_do_ar_nao_derruba(tmp_path):
    p = tmp_path / "snapshot.json"
    p.write_text('{"forecast": {"tomorrow": {"date": "2026-12-28", "locations": []}}}')
    with patch("alerta_amanha.baixar", side_effect=RuntimeError("fora do ar")):
        assert "erro" in am.aplicar(p, AGORA)


def cap(cidades, ini="2026-12-28T10:00:00", evento="Tempestade"):
    lista = ",".join(f"{c} - {CFG['uf']} (0000000)" for c in cidades)
    return (f'<alert xmlns="urn:oasis:names:tc:emergency:cap:1.2"><identifier>x</identifier><sender>a@inmet.gov.br</sender>'
            f'<sent>2026-12-27T10:00:00-03:00</sent><status>Actual</status><msgType>Alert</msgType><scope>Public</scope><info>'
            f'<language>pt-BR</language><event>{evento}</event><severity>Severe</severity><onset>{ini}-03:00</onset>'
            f'<expires>2026-12-28T20:00:00-03:00</expires><description>{LARANJA}</description><web>https://avisos.inmet.gov.br/1</web>'
            f'<parameter><valueName>Municipios</valueName><value>{lista},Outra Cidade - XX (9999999)</value></parameter></info></alert>').encode()


def test_le_so_as_cidades_do_canal_e_um_defeito_nao_esconde_os_outros():
    alvo = [c for c in CFG["cidades"][:2]] if not AREA else AREA[:2]

    def baixar(url, params=None):
        if url == am.INMET:
            return types.SimpleNamespace(json=lambda: {"hoje": [{"id": 1}], "futuro": [{"id": 2}]})
        if url.endswith("/1"):
            raise RuntimeError("500")
        return types.SimpleNamespace(content=cap(alvo))
    with patch("alerta_amanha.baixar", side_effect=baixar):
        avisos, falhas = am.consultar(AGORA)
    assert falhas == ["1"] and len(avisos) == 1
    assert set(avisos[0]["cidades"]) == set(alvo)


def test_pico_so_quando_a_chuva_se_concentra():
    ini = datetime(2026, 12, 28, tzinfo=TZ)
    fim = ini + timedelta(hours=24)
    assert ac.pico([{ini + timedelta(hours=h): 1.0 for h in range(24)}], ini, fim) is None
    forte = [{ini + timedelta(hours=h): (8.0 if 15 <= h < 19 else 0.2) for h in range(24)}]
    assert ac.pico(forte, ini, fim)[0].hour == 15


def test_cabe_no_story_sem_perder_alerta_quadro_ou_despedida():
    quadro = dict(tipo="resumo", fala=" ".join(f"Cidade {i}: mínima de 20 e máxima de 30 graus." for i in range(7)),
                  legenda="x", dados={"cidades": [dict(nome=f"Cidade {i}", min=20, max=30) for i in range(7)]})
    extra = dict(tipo="gancho", fala="Calor.", legenda="Calor.", dados={"tema": "calor"})
    b = ac.abrir_noite([BASE[0], extra, quadro, BASE[2]], snap([aviso()]))
    novo, mudou = ac.caber_no_story(b, [11, 15, 9, 8, 25, 5])
    assert mudou and extra not in novo
    assert [x["tipo"] for x in novo] == ["alerta", "alerta", "nenhum", "resumo", "cta"]
    assert "20 a 30 graus" in novo[3]["fala"]
    assert "granizo" in novo[0]["fala"]
