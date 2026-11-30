"""CAP da Defesa Civil via IDAP oficial; uma única fonte oficial basta."""
from datetime import datetime, timedelta
import re
import unicodedata
from defusedxml import ElementTree as XML
import requests

IDAP = 'https://idapfile.mdr.gov.br/idap/api/rss/cap'
IBGE = 'https://servicodados.ibge.gov.br/api/v1/localidades/estados/31/municipios'
NS = {'c': 'urn:oasis:names:tc:emergency:cap:1.2'}


def norm(s):
    return ' '.join(unicodedata.normalize('NFKD', s).encode('ascii','ignore').decode().upper().split())


def tipo_evento(s):
    s = norm(s)
    for padrao, tipo in (
        ('TORNAD', 'tornado'), ('GRANIZ', 'granizo'), ('CICLON', 'ciclone'),
        ('DESLIZ|MOVIMENTO.*MASSA', 'deslizamento'),
        ('ALAGAM', 'alagamento'), ('INUND|ENCHENT|TRANSBORD', 'enchente'),
        ('ENXURRAD', 'enxurrada'), ('VENDAV|VENTO.*FORT', 'vendaval'),
        ('TEMPEST|TEMPORAL', 'tempestade'), ('CHUVA|PRECIPIT', 'chuva_intensa')):
        if re.search(padrao, s):
            return tipo
    return None


def campo(no, nome):
    return (no.findtext('c:'+nome, '', NS) or '').strip()


def locais_info(info, cidades):
    nomes = {norm(nome): nome for nome in cidades.values()}
    locais = set()
    for area in info.findall('c:area', NS):
        desc = campo(area, 'areaDesc')
        # Geocódigos IBGE inequívocos ou nomes explicitamente marcados MG.
        for geo in area.findall('c:geocode', NS):
            sistema = norm(campo(geo, 'valueName'))
            if 'IBGE' in sistema or sistema in {'MUNICIPIO','MUNICIPIOS'}:
                for cod in re.findall(r'\b31\d{5}\b', campo(geo,'value')):
                    if cod in cidades:
                        locais.add(cidades[cod])
        for parte in re.split(r'[,;|\n]+', desc):
            m = re.fullmatch(r'\s*(.+?)\s*(?:/|-)\s*MG(?:\s*\((31\d{5})\))?\s*', parte, re.I)
            if m:
                nome, cod = m.groups()
                if cod in cidades:
                    locais.add(cidades[cod])
                elif norm(nome) in nomes:
                    locais.add(nomes[norm(nome)])
            for cod in re.findall(r'\b31\d{5}\b', parte):
                if cod in cidades:
                    locais.add(cidades[cod])
        # Uma lista com UF no final só é aceita com nomes oficiais completos.
        if re.search(r'[/\-]\s*MG\s*$', desc, re.I):
            for parte in re.split(r'[,;|\n]+', re.sub(r'[/\-]\s*MG\s*$', '', desc, flags=re.I)):
                if norm(parte) in nomes:
                    locais.add(nomes[norm(parte)])
    # O IDAP também pode publicar a relação em parâmetros estruturados.
    for par in info.findall('c:parameter', NS):
        chave = norm(campo(par, 'valueName'))
        if not re.search(r'MUNICIP|IBGE|GEOCOD', chave):
            continue
        valor = campo(par, 'value')
        for cod in re.findall(r'\b31\d{5}\b', valor):
            if cod in cidades:
                locais.add(cidades[cod])
        for parte in re.split(r'[,;|\n]+', valor):
            m = re.fullmatch(r'\s*(.+?)\s*(?:/|-)\s*MG(?:\s*\(31\d{5}\))?\s*', parte, re.I)
            if m and norm(m.group(1)) in nomes:
                locais.add(nomes[norm(m.group(1))])
    # Nomes sem UF só com área e órgão estadual inequivocamente mineiros.
    if 'MINAS GERAIS' in norm(campo(info, 'senderName')):
        for area in info.findall('c:area', NS):
            desc = campo(area, 'areaDesc')
            for parte in re.split(r'[,;|\n]+', desc):
                if norm(parte) in nomes:
                    locais.add(nomes[norm(parte)])
        for par in info.findall('c:parameter', NS):
            if 'MUNICIP' in norm(campo(par, 'valueName')):
                for parte in re.split(r'[,;|\n]+', campo(par, 'value')):
                    if norm(parte) in nomes:
                        locais.add(nomes[norm(parte)])
    return sorted(locais)


def abrangencia_mg(info):
    """Área estadual informada não equivale a todos os municípios."""
    areas = [campo(a, 'areaDesc') for a in info.findall('c:area', NS)]
    return [a for a in areas if re.fullmatch(r'(?:ESTADO DE )?MINAS GERAIS(?:\s*[/\-]\s*MG)?|MG', norm(a))]


def ler_idap(raw, cidades, agora, horas=24):
    raiz = XML.fromstring(raw)
    alertas = [raiz] if raiz.tag == '{'+NS['c']+'}alert' else raiz.findall('.//c:alert', NS)
    cancelados = set()
    for a in alertas:
        if campo(a,'status') == 'Actual' and campo(a,'msgType') in {'Cancel','Update'}:
            for ref in campo(a,'references').split():
                partes = ref.split(',')
                if len(partes) >= 2:
                    cancelados.add((partes[0], partes[1]))
    saida = []
    for a in alertas:
        try:
            aid, sender = campo(a,'identifier'), campo(a,'sender')
            if not aid or (sender,aid) in cancelados or campo(a,'status') != 'Actual' or campo(a,'scope') != 'Public' or campo(a,'msgType') not in {'Alert','Update'}:
                continue
            if 'DEFESA CIVIL' not in norm(campo(a,'source')) and 'CENAD' not in norm(sender):
                continue
            enviado = datetime.fromisoformat(campo(a,'sent'))
            if enviado.tzinfo is None or enviado > agora + timedelta(minutes=5):
                continue
            for info in a.findall('c:info', NS):
                evento = campo(info,'event')
                tipo = tipo_evento(evento)
                severidade = campo(info,'severity')
                if not tipo or severidade not in {'Moderate','Severe','Extreme'}:
                    continue
                inicio = datetime.fromisoformat(campo(info,'onset') or campo(info,'effective') or campo(a,'sent'))
                fim = datetime.fromisoformat(campo(info,'expires'))
                if inicio.tzinfo is None or fim.tzinfo is None or fim <= max(inicio,agora) or inicio > agora + timedelta(hours=horas):
                    continue
                locais = locais_info(info,cidades)
                abrangencia = abrangencia_mg(info)
                if not locais and not abrangencia:
                    continue
                saida.append(dict(id=aid,tipo=tipo,evento=evento,cidades=locais,abrangencia=abrangencia,inicio=inicio.isoformat(),
                    fim=fim.isoformat(),emitido=enviado.isoformat(),fonte='https://idap.mdr.gov.br/',
                    orgao=campo(info,'senderName') or 'Defesa Civil',severidade=severidade,
                    instrucoes=campo(info,'instruction'),descricao=campo(info,'description')))
        except (ValueError,TypeError):
            continue
    return saida


def coletar_idap(cidades, agora, horas):
    mapa = dict(cidades)
    diagnostico = 'ok'
    try:
        r = requests.get(IBGE, timeout=(10,30))
        r.raise_for_status()
        catalogo = {str(m['id']): m['nome'] for m in r.json() if str(m['id']).startswith('31')}
        if len(catalogo) != 853:
            raise ValueError('Catálogo MG incompleto')
        mapa.update(catalogo)
    except Exception:
        diagnostico = 'catalogo_parcial'
    r = requests.get(IDAP, timeout=(10,60), allow_redirects=False)
    if r.status_code != 200:
        raise RuntimeError('IDAP indisponível')
    raiz = XML.fromstring(r.content)
    if raiz.tag not in {'{http://www.w3.org/2005/Atom}feed','{'+NS['c']+'}alert'}:
        raise ValueError('Formato IDAP inesperado')
    return ler_idap(r.content,mapa,agora,horas), diagnostico
