"""A pauta mais comum da manhã precisa passar pelo boletim útil."""
import pytest

from src.previsao.editorial import boletim_util as bu


def test_pauta_da_manha_usa_o_boletim_util():
    assert bu.FORMATOS_BASE['chove_onde'] is False
    assert bu.FORMATOS_BASE['amanha_no_estado'] is True


def test_tela_vermelha_de_vento_so_a_partir_de_60():
    assert bu.RAJADA_KMH < bu.RAJADA_ALERTA_KMH == 60


def _snapshot(sensacao, rajada=20, mm=0.0):
    def lugar(nome, i):
        return {'id': f'l{i}', 'name': nome, 'zone': 'z', 'min_c': 24, 'max_c': 33, 'rain_mm': mm,
                'wind_gust_max_kmh': rajada, 'uv_index_max': 11.5, 'apparent_max_c': sensacao,
                'models': {'met_no': {'max_c': 33, 'apparent_max_c': sensacao}}}
    bloco = {'date': '2027-01-02', 'locations': [lugar(n, i) for i, n in enumerate('ABCDE')]}
    return {'forecast': {'today': bloco, 'tomorrow': dict(bloco, date='2027-01-03')}}


@pytest.mark.parametrize('sensacao', [33, 41])
@pytest.mark.parametrize('rajada', [20, 48, 75])
@pytest.mark.parametrize('mm', [0.0, 8.0, 70.0])
def test_manha_nunca_cai_no_roteiro_antigo(sensacao, rajada, mm):
    """02/01/2027: uma variável ausente derrubava o boletim só nos dias de sensação alta."""
    quadro = [{'id': f'l{i}', 'nome': n, 'regiao': None, 'min': 24, 'max': 33} for i, n in enumerate('ABCDE')]
    b = bu.batidas_util(_snapshot(sensacao, rajada, mm), False, quadro)
    falas = [x['fala'] for x in b]
    assert b[-1]['tipo'] == 'cta' and any(x['tipo'] == 'resumo' for x in b)
    if mm < 50:
        assert falas[0].startswith('Hoje ')
        assert ('vento forte' in falas[0]) == (rajada >= 60)
        assert sum('ensação de até' in f for f in falas) <= 1
    assert any(x['tipo'] == 'alerta' and 'rajadas' in x['fala'] for x in b) == (rajada >= 60)
