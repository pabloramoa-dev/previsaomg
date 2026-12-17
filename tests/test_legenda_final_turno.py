from scripts.build_caption import finalizar_legenda

def _snap(today, tomorrow):
    return {"forecast": {"today": {"date": today}, "tomorrow": {"date": tomorrow}}}

def test_legenda_datas_distintas_e_mesma_edicao_estavel():
    texto = "Chuva de 10 mm. #Previsao"
    primeiro = _snap("2026-12-17", "2026-12-18")
    segundo = _snap("2026-12-18", "2026-12-19")
    a = finalizar_legenda(texto, primeiro, None)
    assert a == finalizar_legenda(texto, primeiro, None)
    assert a != finalizar_legenda(texto, segundo, None)
    assert "#" not in a

def test_legenda_amanha_sem_inventar_data():
    import pytest
    assert "18/12/2026" in finalizar_legenda("Chuva", _snap("2026-12-17", "2026-12-18"), {"format": "amanha_no_estado"})
    with pytest.raises(ValueError):
        finalizar_legenda("Chuva", {}, {"format": "amanha_no_estado"})
