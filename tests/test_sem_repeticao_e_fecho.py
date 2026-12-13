"""Regressões do Reel de Sergipe de 13/12/2026."""
from src.previsao.editorial.cinco import fala_resumo
from src.previsao.publish.caption import fecho


def _linhas():
    return [{'nome': n, 'min': 22, 'max': m, 'id': n, 'regiao': None}
            for n, m in (('Boquim', 33), ('Salgado', 34), ('Porto da Folha', 38))]


def test_resumo_nao_repete_cidade_ja_falada():
    fala = fala_resumo(_linhas(), ditas=['Em Porto da Folha, máxima de 38 graus.'])
    assert 'Porto da Folha' not in fala
    assert fala == 'Boquim e Salgado: de 33 a 34 graus.'


def test_resumo_sem_ditas_continua_igual():
    assert fala_resumo(_linhas()) == 'Boquim, Salgado e Porto da Folha: de 33 a 38 graus.'


def test_resumo_todas_ja_faladas():
    ditas = ['Boquim, Salgado e Porto da Folha já citadas.']
    assert fala_resumo(_linhas(), ditas=ditas) == 'Confira as outras regiões no quadro.'


def test_fecho_de_calor_nao_fala_de_chuva():
    assert 'chuva' not in fecho('chove_onde', 'temperatura').lower()
    assert 'chuva' not in fecho('chove_onde', 'vento').lower()
    assert 'Probabilidade' in fecho('chove_onde', 'chuva')
