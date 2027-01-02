"""Quadro legível da rede: linhas grandes, cidade falada acesa e nada inventado."""
import sys
from pathlib import Path

HF = Path(__file__).resolve().parents[1] / 'hyperframes'
sys.path.insert(0, str(HF))

import quadro_legivel as ql  # noqa: E402

NS = {'esc': str, 'icone_local': lambda c: '', 'paisagem': lambda *a: '', 'NAVY2': '#000',
      '_scene': lambda c, p, cor, miolo: miolo}


def cidade(nome, **k):
    return {'nome': nome, 'min': 18, 'max': 31, **k}


def monta(cidades, palavras=()):
    bat = [{'dados': {'cidades': cidades, 'titulo': 'HOJE'}, 'fim': 9.0}]
    return ql.cena(NS, {'palavras': list(palavras), 'ceu': 'sol'}, {'id': 'q', 'batidas': [0]}, bat,
                   lambda *a: 'ORIGINAL')


def w(texto, s):
    return {'w': texto, 's': s, 'b': 0}


def test_acende_pelo_nome_completo_ate_a_proxima_cidade():
    falas = ql.horarios([cidade('São José'), cidade('São Joaquim')],
                        [w('São', 1), w('Joaquim,', 1.3), w('São', 3), w('José', 3.2)], {0}, 9.0)
    assert falas == [(3, 9.0), (1, 3)]


def test_cidade_nao_falada_nao_acende():
    assert ql.horarios([cidade('Bagé')], [w('Hoje', 1)], {0}, 9.0) == [None]


def test_linhas_terminam_acima_do_apresentador():
    for n in range(1, ql.MAX_LINHAS + 1):
        html = monta([cidade(f'Cidade {i}') for i in range(n)])
        assert html.count('ql-linha"') == n
        alto = int(html.split('--h:')[1].split('px')[0])
        assert alto * n <= ql.ALTURA


def test_dado_ausente_nao_vira_zero_e_coluna_de_chuva_so_com_volume():
    assert 'ql-tres' not in monta([cidade('A')])
    html = monta([cidade('A', chuva_mm=None), cidade('B', chuva_mm=0), cidade('C', chuva_mm=12.5)])
    assert '—' in html and '0<small>mm' in html and '12,5<small>mm' in html


def test_muitas_linhas_ou_faixa_regional_usam_o_quadro_original():
    assert monta([cidade(str(i)) for i in range(9)]) == 'ORIGINAL'
    assert monta([cidade('A', faixa_regional=True)]) == 'ORIGINAL'
