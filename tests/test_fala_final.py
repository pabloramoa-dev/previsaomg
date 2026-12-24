"""Pedido de 24/12/2026: todo vídeo da rede termina com a mesma fala."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fala_final import CHAMADA_FINAL, FALA_FINAL, com_fala_final, encerrar  # noqa: E402


def test_frase_pedida():
    assert FALA_FINAL == "Digite o nome da sua cidade aqui embaixo que eu te envio a previsão atualizada."


def test_reel_troca_o_convite_antigo():
    antes = [{"tipo": "gancho", "fala": "x"},
             {"tipo": "cta", "fala": "Comente sua cidade que a gente responde.", "legenda": "y", "dados": {"chamada": "z", "sub": "s"}}]
    fim = encerrar(antes)
    assert len(fim) == 2 and fim[-1]["fala"] == fim[-1]["legenda"] == FALA_FINAL
    assert fim[-1]["dados"] == {"chamada": CHAMADA_FINAL, "sub": "s"}
    assert antes[-1]["legenda"] == "y"            # não altera a lista recebida


def test_alerta_mantem_a_orientacao_e_nao_repete():
    f = [{"cena": "abertura", "fala": "a"}, {"cena": "cta", "fala": "Emergência: 199. Sua cidade está na lista? Comente, siga nosso perfil e compartilhe."}]
    uma = encerrar(f, manter_texto=True)
    assert uma[-1]["fala"] == "Emergência: 199. " + FALA_FINAL
    assert encerrar(uma, manter_texto=True) == uma


def test_sem_convite_acrescenta_uma_fala_do_outro_apresentador():
    fim = encerrar([{"tipo": "alerta", "quem": "bia", "fala": "Ligue 199.", "legenda": "Ligue 199."}], manter_texto=True)
    assert [b["tipo"] for b in fim] == ["alerta", "cta"] and fim[-1]["quem"] == "bira" and fim[-1]["fala"] == FALA_FINAL


def test_texto_corrido():
    assert com_fala_final("Leve casaco") == "Leve casaco. " + FALA_FINAL
    assert com_fala_final(com_fala_final("Oi!")) == "Oi! " + FALA_FINAL
