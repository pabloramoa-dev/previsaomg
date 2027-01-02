"""A pauta mais comum da manhã precisa passar pelo boletim útil."""
from src.previsao.editorial import boletim_util as bu


def test_pauta_da_manha_usa_o_boletim_util():
    assert bu.FORMATOS_BASE['chove_onde'] is False
    assert bu.FORMATOS_BASE['amanha_no_estado'] is True


def test_tela_vermelha_de_vento_so_a_partir_de_60():
    assert bu.RAJADA_KMH < bu.RAJADA_ALERTA_KMH == 60
