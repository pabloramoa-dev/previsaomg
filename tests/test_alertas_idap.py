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
