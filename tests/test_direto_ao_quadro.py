"""Cada cidade falada uma vez e o quadro logo após a abertura (30/12/2026)."""
import copy

from direto_ao_quadro import direto, ja_dita


def b(tipo, fala, **dados):
    return {'tipo': tipo, 'fala': fala, 'legenda': fala, 'dados': dados}


CTA = b('cta', 'Digite o nome da sua cidade.')
CIDADES = [{'nome': n, 'min': 20, 'max': mx, 'chuva_mm': mm} for n, mx, mm in
           (('Alfa', 30, 65.4), ('Beta', 31, 42.6), ('Gama do Sul', 36, 0), ('Delta', 33, 0))]


def quadro(fala, **k):
    return b('resumo', fala, cidades=CIDADES, **k)


def falas(beats):
    return [x['fala'] for x in direto(beats)]


def test_reel_de_grande_volume_vai_direto_ao_quadro():
    beats = [b('gancho', 'Se você mora em Alfa, Beta, Zeta e outras localidades, preste atenção! Grande volume de chuva '
               'previsto amanhã: até 65,4 milímetros em 24 horas, com risco de alagamentos. A temperatura cai.',
               localidades=['Alfa', 'Beta', 'Zeta', 'Eta'], alerta_chuva_24h=True),
             b('gancho', 'Em Alfa e Beta, chuva em vários momentos do dia.', sub='CHUVA PREVISTA · AMANHÃ'),
             b('gancho', 'Sensação de até 40 graus em Alfa.', sub='SENSAÇÃO TÉRMICA · AMANHÃ'),
             b('gancho', 'Tempo seco: umidade de até 20 por cento em Alfa.', sub='UMIDADE DO AR · AMANHÃ'),
             b('alerta', 'Vento forte: até 50 quilômetros por hora em Ômega.', titulo='VENTO FORTE'),
             quadro('Máximas de 30 a 36 graus. Confira sua região no quadro.'), CTA]
    original = copy.deepcopy(beats)
    assert falas(beats) == [
        'Se você mora em Alfa, Beta e outras cidades, preste atenção! Até 65,4 milímetros de chuva amanhã, '
        'com risco de alagamentos.',
        'Máximas: Gama do Sul, 36 graus; Delta, 33.',
        'A temperatura cai.',
        'Tempo seco: umidade de até 20 por cento.',
        'Vento forte: até 50 quilômetros por hora em Ômega.',
        CTA['fala']]
    assert beats == original
    assert direto(beats)[1]['dados']['cidades'] == CIDADES      # todas seguem na tela


def test_cidade_da_abertura_nao_volta_no_quadro_e_a_fala_encurta():
    lista = ' '.join(f"Em {c['nome']}, a máxima prevista é de {c['max']} graus." for c in CIDADES)
    assert falas([b('nenhum', 'Em Beta, máxima de 31 graus.'), quadro(lista), CTA])[1] == \
        'Máximas: Alfa, 30 graus; Gama do Sul, 36; Delta, 33.'
    lista = ' '.join(f"{c['nome']}: mínima de {c['min']} e máxima de {c['max']} graus." for c in CIDADES)
    assert falas([b('nenhum', 'Hoje no estado: calor.'), quadro(lista), CTA])[1] == \
        'Mínima e máxima: Alfa, 20 e 30 graus; Beta, 20 e 31; Gama do Sul, 20 e 36; Delta, 20 e 33.'


def test_aviso_do_inmet_abre_e_nao_tira_a_cidade_do_quadro():
    beats = [b('alerta', 'Alerta laranja, principalmente em Alfa.', fonte_painel='INMET'),
             b('nenhum', 'Amanhã: calor.'), quadro('Alfa, 20 a 30 graus. Beta, 20 a 31 graus.'), CTA]
    assert falas(beats) == [x['fala'] for x in beats]


def test_frase_da_regiao_vem_depois_e_sem_quadro_nada_muda():
    beats = [b('nenhum', 'Hoje: sol.'), b('nenhum', 'Na serra, neblina.', regional=True), quadro('Alfa, 30 graus.'), CTA]
    assert falas(beats) == ['Hoje: sol.', 'Alfa, 30 graus.', 'Na serra, neblina.', CTA['fala']]
    assert direto(beats[:2]) == beats[:2]


def test_todas_ja_faladas_e_nomes_parecidos():
    assert falas([b('nenhum', 'Em Alfa, 30 graus.'), quadro('Alfa, 30 graus.'), CTA])[1] == \
        'Confira as outras cidades no quadro.'
    assert not ja_dita('Gama', 'Em Gama do Sul, sol.')
    assert ja_dita('Gama', 'Em Gama, sol.')
