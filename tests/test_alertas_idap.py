from datetime import datetime
from scripts.alertas_idap import ler_idap, tipo_evento

AGORA = datetime.fromisoformat('2026-11-29T19:00:00-03:00')
CAP = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:c="urn:oasis:names:tc:emergency:cap:1.2"><entry><content><c:alert>
<c:identifier>123</c:identifier><c:sender>CENAD-SEDEC</c:sender><c:source>Defesa Civil</c:source>
<c:sent>2026-11-29T18:00:00-03:00</c:sent><c:status>Actual</c:status><c:scope>Public</c:scope><c:msgType>Alert</c:msgType>
<c:info><c:event>Chuvas intensas</c:event><c:severity>Severe</c:severity><c:senderName>Defesa Civil Estadual de Minas Gerais</c:senderName>
<c:onset>2026-11-29T18:00:00-03:00</c:onset><c:expires>2026-11-30T08:00:00-03:00</c:expires>
<c:area><c:areaDesc>Juiz de Fora/MG</c:areaDesc></c:area></c:info></c:alert></content></entry></feed>"""
CIDADES = {'3136702':'Juiz de Fora'}

def test_defesa_civil_sozinha():
    a = ler_idap(CAP,CIDADES,AGORA)
    assert len(a) == 1 and a[0]['cidades'] == ['Juiz de Fora']
    assert a[0]['tipo'] == 'chuva_intensa'

def test_bloqueios():
    for xml in (CAP.replace('Actual','Test'), CAP.replace('Juiz de Fora/MG','Juiz de Fora/RJ'),
                CAP.replace('2026-11-30T08:00:00','2026-11-29T18:30:00'), CAP.replace('>Alert<','>Cancel<')):
        assert ler_idap(xml,CIDADES,AGORA) == []

def test_fenomenos():
    assert tipo_evento('Tornado') == 'tornado'
    assert tipo_evento('Alagamentos') == 'alagamento'
    assert tipo_evento('Inundações') == 'enchente'
    assert tipo_evento('Movimentos de massa') == 'deslizamento'


def test_parametros_e_abrangencia_sem_inventar_cidades():
    xml = CAP.replace('Juiz de Fora/MG', 'Minas Gerais/MG')
    a = ler_idap(xml, CIDADES, AGORA)
    assert len(a) == 1 and a[0]['cidades'] == []
    assert a[0]['abrangencia'] == ['Minas Gerais/MG']
    xml = xml.replace('</c:info>', '<c:parameter><c:valueName>Municípios</c:valueName><c:value>3136702</c:value></c:parameter></c:info>')
    assert ler_idap(xml, CIDADES, AGORA)[0]['cidades'] == ['Juiz de Fora']


def test_roteiro_exibe_todos_municipios_em_cartazes():
    from scripts.monitor_alertas import roteiro_oficial
    aviso = ler_idap(CAP,CIDADES,AGORA)[0]
    aviso['cidades'] = ['Juiz de Fora','Ubá','Betim','Contagem','Belo Horizonte','Cipotânea','Santos Dumont']
    r = roteiro_oficial(aviso)
    cartazes = [f for f in r['falas'] if f.get('lista_municipios') == 'sim']
    assert len(cartazes) == 3
    for cidade in aviso['cidades']:
        assert any(cidade in f['fala'] for f in cartazes)
        assert any(cidade == f.get(k) for f in cartazes for k in ('onde','detalhe','quando'))
    aviso['cidades'] = []
    r = roteiro_oficial(aviso)
    assert 'não informa os municípios' in r['legenda']


# Política atual: três falas, somente o total acima de dez cidades,
# validade simples e uma orientação. A lista completa fica na legenda.

def test_consolidado_deduplica_e_separa_futuro():
    from scripts.monitor_alertas import consolidar_avisos, roteiro_consolidado, chave_boletim
    a = ler_idap(CAP,CIDADES,AGORA)[0]
    b = dict(a,id='2',orgao='INMET',evento='Tempestade',severidade='Extreme',cidades=['Juiz de Fora','Ubá'])
    c = dict(a,id='3',inicio='2026-11-30T00:00:00-03:00',cidades=['Ubá','Betim'])
    vencido = dict(a,id='4',fim='2026-11-29T18:30:00-03:00',cidades=['Contagem'])
    r = consolidar_avisos([a,b,c,vencido],AGORA)
    assert r['vigentes'] == ['Juiz de Fora','Ubá']
    assert r['futuros'] == ['Betim','Ubá']
    assert len(r['grupos']) == 3
    assert r['grupos'][0]['severidade'] == 'Extreme'
    video = roteiro_consolidado([a,b,c],r)
    falas = ' '.join(f['fala'] for f in video['falas'])
    assert len(video['falas']) == 3
    assert 'vermelho' in video['falas'][0]['fala'] and 'Juiz de Fora' in falas
    assert 'por cento' not in falas
    assert chave_boletim([a,b,c],r) == chave_boletim([c,b,a],r)


def test_consolidado_muitos_municipios_resumo_e_extremo():
    from scripts.monitor_alertas import consolidar_avisos, roteiro_consolidado
    a = ler_idap(CAP,CIDADES,AGORA)[0]
    b = dict(a,id='2',orgao='INMET',severidade='Moderate',cidades=[f'Municipio {i}' for i in range(533)]+['Juiz de Fora'])
    c = dict(a,id='3',severidade='Extreme',evento='Inundações',cidades=['Juiz de Fora'])
    r = consolidar_avisos([a,b,c],AGORA)
    assert len(r['vigentes']) == 534
    video = roteiro_consolidado([a,b,c],r)
    falas = ' '.join(f['fala'] for f in video['falas'])
    assert 'Juiz de Fora' in falas and 'vermelho' in falas
    assert 'Municipio 532' not in falas and 'por cento' not in falas and '%' not in video['legenda']
    assert len(video['falas']) == 3


def test_acima_de_dez_total_tres_cidades_e_validade_completa():
    # Regra do titular (27/12/2026): o total e 2 ou 3 cidades são falados; o resto fica na legenda.
    from scripts.monitor_alertas import consolidar_avisos, roteiro_consolidado
    a = ler_idap(CAP,CIDADES,AGORA)[0]
    a['cidades'] = [f'Cidade {i:02d}' for i in range(11)]
    v = roteiro_consolidado([a],consolidar_avisos([a],AGORA))
    fala = ' '.join(f['fala'] for f in v['falas'])
    assert 'para 11 cidades' in fala
    assert sum(nome in fala for nome in a['cidades']) == 3
    assert 'Vale de hoje, às dezoito horas, até amanhã, às oito horas.' in fala
    assert all(nome in v['legenda'] for nome in a['cidades'])
    assert all(t not in fala.lower() for t in ('recorte','duplicidade','por cento','%'))


def test_prioridade_alternancia_icones_e_validade_compacta():
    from scripts.monitor_alertas import consolidar_avisos, roteiro_consolidado
    a = ler_idap(CAP,CIDADES,AGORA)[0]
    b = dict(a,id='2',evento='Inundações',severidade='Extreme',cidades=['Ubá'])
    c = dict(a,id='3',evento='Granizo',severidade='Moderate',cidades=['Betim'])
    v = roteiro_consolidado([a,c,b],consolidar_avisos([a,c,b],AGORA))
    assert 'inundações' in v['falas'][0]['fala'].lower()
    assert 'vermelho' in v['falas'][0]['fala']
    assert [f['quem'] for f in v['falas']] == ['bia','bira','bia']
    cards = [f for f in v['falas'] if f['cena']=='cartaz']
    assert cards and all(f['gravidade'] == 'vermelho' and f['risco'] for f in cards)
    falas = ' '.join(f['fala'] for f in v['falas'])
    assert falas.count('até amanhã, às oito horas.') == 1
    assert all(x not in falas.lower() for x in ('por cento','%','recorte','duplicidade','minutos'))
