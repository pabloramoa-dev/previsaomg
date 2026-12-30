"""Previsto e confirmado: só com prova do aviso e prova do fato (sem rede)."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import previsto_confirmado as pc

BRT = timezone(timedelta(hours=-3))
GANCHO = ('Amanhã tem alerta laranja de tempestade no Rio Grande do Sul: rajadas de até 100 quilômetros por hora, '
          'risco de granizo, principalmente em Porto Alegre, Canoas e Pelotas.')


def montar(tmp_path, *itens, **cfg):
    (tmp_path / 'config').mkdir(exist_ok=True)
    (tmp_path / 'data').mkdir(exist_ok=True)
    base = dict(uf='RS', estado='Rio Grande do Sul', capital='Porto Alegre', timezone='America/Sao_Paulo', cidades=['Porto Alegre', 'Canoas'])
    (tmp_path / 'config/cidades_principais.json').write_text(json.dumps(dict(base, **cfg)))
    (tmp_path / 'data/editorial_queue.json').write_text(json.dumps(list(itens)))
    return tmp_path


def item(dia=28, formato='amanha_no_estado', **ret):
    ret.setdefault('gancho', GANCHO)
    return dict(status='published', media_id='1', format=formato, published_at=f'2026-12-{dia}T18:01:00-03:00', retencao=ret)


def fonte(metar=(), chuva=(), noticias=()):
    def buscar(url, espera=0):
        if 'metar' in url:
            return json.dumps([dict(icaoId=i, rawOb=f'METAR {i} 000000Z {o}', obsTime=int(q.timestamp())) for i, q, o in metar]).encode()
        if 'cemaden' in url:
            return json.dumps(list(chuva)).encode()
        itens = ''.join(f'<item><title>{t} - Jornal</title><pubDate>{q.astimezone(timezone.utc):%a, %d %b %Y %H:%M:%S} GMT</pubDate>'
                        f'<source url="https://{s}">J</source></item>' for t, q, s in noticias)
        return f'<rss><channel>{itens}</channel></rss>'.encode()
    return buscar


def rodar(raiz, buscar, agora=datetime(2026, 12, 29, 17, 30, tzinfo=BRT), turno='noite'):
    return pc.confirmar(turno, raiz, agora, buscar, pausa=0)


TARDE = datetime(2026, 12, 29, 15, 0, tzinfo=BRT)


def test_rajada_no_aeroporto_confirma_no_mesmo_dia_e_no_seguinte(tmp_path):
    raiz, f = montar(tmp_path, item()), fonte(metar=[('SBPA', TARDE, '27025G45KT 9999 TSRA 25/21 Q1006')])
    assert rodar(raiz, f)['fala'] == ('Conforme previsto: ontem avisamos sobre a tempestade, e hoje aconteceu: '
                                      'o aeroporto de Porto Alegre registrou rajada de 83 quilômetros por hora.')
    c = rodar(raiz, f, datetime(2026, 12, 30, 5, 30, tzinfo=BRT), 'manha')
    assert c['fala'].startswith('Conforme previsto: anteontem avisamos sobre a tempestade, e ontem aconteceu:')


@pytest.mark.parametrize('obs', ['09007KT 9999 VCTS FEW050CB 24/23 Q1018 RETSRA', '27010KT 9999 -RA 22/21 Q1010', '27020G30KT CAVOK 30/20 Q1010'])
def test_trovoada_na_vizinhanca_chuva_fraca_ou_vento_comum_nao_confirmam(tmp_path, obs):
    assert rodar(montar(tmp_path, item()), fonte(metar=[('SBPA', TARDE, obs)])) is None


def test_fato_antes_do_dia_avisado_ou_fora_das_cidades_nao_conta(tmp_path):
    antes = datetime(2026, 12, 28, 23, 0, tzinfo=BRT)
    assert rodar(montar(tmp_path, item()), fonte(metar=[('SBPA', antes, '27025G45KT TSRA 25/21'), ('SBCX', TARDE, '27025G45KT TSRA 25/21')])) is None


def test_so_vale_alerta_que_abriu_as_18h_e_foi_publicado(tmp_path):
    f = fonte(metar=[('SBPA', TARDE, '27025G45KT TSRA 25/21')])
    for i in (item(formato='antes_de_sair'), dict(item(), status='expired'), dict(item(), media_id=None), item(dia=26),
              item(gancho='O INMET prevê aviso amarelo de tempestade amanhã para todo o estado.'), item(gancho='Amanhã no estado: calor.')):
        assert rodar(montar(tmp_path, i), f) is None


def test_cada_alerta_e_confirmado_uma_vez(tmp_path):
    f = fonte(metar=[('SBPA', TARDE, '27025G45KT TSRA 25/21')])
    c = rodar(montar(tmp_path, item()), f)
    dito = dict(item(dia=29), retencao={'gancho': 'x', 'confirmou': c['registro']})
    assert rodar(montar(tmp_path, item(), dito), f, datetime(2026, 12, 30, 5, 30, tzinfo=BRT), 'manha') is None


def test_calor_precisa_de_35_graus_e_nao_repete_em_cinco_dias(tmp_path):
    g = 'Amanhã tem alerta vermelho de onda de calor no Rio Grande do Sul, principalmente na capital, em Canoas e em Pelotas.'
    assert rodar(montar(tmp_path, item(gancho=g)), fonte(metar=[('SBPA', TARDE, '10005KT CAVOK 34/20')])) is None
    f = fonte(metar=[('SBPA', TARDE, '10005KT CAVOK 38/20')])
    assert rodar(montar(tmp_path, item(gancho=g)), f)['numero'] == '38°'
    antes = item(dia=26, formato='antes_de_sair', confirmou={'dia': '2026-12-25', 'evento': 'onda de calor'})
    assert rodar(montar(tmp_path, item(gancho=g), antes), f) is None


def test_chuva_exige_dois_pluviometros_e_usa_a_lista_completa(tmp_path):
    agora = datetime(2026, 12, 29, 17, 30, tzinfo=BRT)
    def est(cidade, mm, atraso=1):
        return dict(cidade=cidade, acc12hr=mm, acc24hr=999, datahoraUltimovalor=(agora - timedelta(hours=atraso)).astimezone(timezone.utc).strftime('%d/%m/%y %H:%M'))
    aviso = dict(evento='chuvas intensas', cor='laranja', faladas=['Canoas'], cidades=['São Gabriel', 'Canoas'])
    raiz = montar(tmp_path, item(aviso=aviso))
    assert rodar(raiz, fonte(chuva=[est('SÃO GABRIEL', 72.4), est('SÃO GABRIEL', '-')])) is None
    assert rodar(raiz, fonte(chuva=[est('SÃO GABRIEL', 72.4, 9), est('SÃO GABRIEL', 60, 9)])) is None
    assert rodar(raiz, fonte(chuva=[est('BAGÉ', 90), est('BAGÉ', 90)])) is None
    c = rodar(raiz, fonte(chuva=[est('SÃO GABRIEL', 72.4), est('SÃO GABRIEL', 40)]))
    assert 'em São Gabriel, choveu 72 milímetros em 12 horas' in c['fala'] and c['fonte'] == 'Cemaden'


def test_imprensa_previsao_nao_e_fato_e_exige_dois_veiculos(tmp_path):
    raiz = montar(tmp_path, item())
    previsao = [('Porto Alegre pode ter granizo nesta terça', TARDE, 'a.com.br'), ('Alerta de temporal atinge Porto Alegre', TARDE, 'b.com.br'),
                ('Granizo atinge Porto Alegre: relembre o temporal de 1º de dezembro, há um mês', TARDE, 'c.com.br')]
    assert rodar(raiz, fonte(noticias=previsao)) is None
    um = ('Temporal derruba árvores em Porto Alegre', TARDE, 'www.a.com.br')
    assert rodar(raiz, fonte(noticias=[um, ('Vendaval destelha casas em Porto Alegre', TARDE, 'g1.a.com.br')])) is None
    assert rodar(raiz, fonte(noticias=[um, (um[0], TARDE, 'b.com.br')])) is None
    c = rodar(raiz, fonte(noticias=[um, ('Vendaval destelha casas em Porto Alegre', TARDE, 'b.com.br')]))
    assert 'houve temporal em Porto Alegre, segundo a imprensa' in c['fala']


def test_fonte_fora_do_ar_nao_derruba(tmp_path):
    def cai(*a, **k):
        raise OSError('sem rede')
    assert rodar(montar(tmp_path, item()), cai) is None
    assert pc.tentar('noite', tmp_path / 'nada') is None


def test_cena_depois_do_quadro_legenda_e_registro(tmp_path):
    c = rodar(montar(tmp_path, item()), fonte(metar=[('SBPA', TARDE, '27025G45KT TSRA 25/21')]))
    beats = [dict(tipo=t, fala=GANCHO if t == 'alerta' else t, dados={}) for t in ('alerta', 'nenhum', 'resumo', 'nenhum', 'cta')]
    novas = pc.inserir(beats, c)
    assert [b['tipo'] for b in novas] == ['alerta', 'nenhum', 'resumo', 'gancho', 'nenhum', 'cta']
    assert novas[3]['dados']['numero'] == '83 km/h' and pc.inserir(beats, None) == beats
    assert pc.na_legenda('Título.\n\nCorpo.', c) == f"Título.\n\n{c['fala']} Fonte: medição do aeroporto (METAR SBPA).\n\nCorpo."
    reg = pc.no_registro({}, beats, None, c)
    assert reg['aviso']['faladas'] == ['Porto Alegre', 'Canoas', 'Pelotas'] and reg['confirmou']['dia'] == '2026-12-29'


def test_config_deste_canal():
    cfg = pc.config()
    assert cfg['uf'] in pc.AEROPORTOS and cfg['estado'] and cfg['capital']
