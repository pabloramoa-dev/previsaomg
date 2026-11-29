"""Monitora avisos CAP oficiais com interseção pelos códigos de municípios."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import unicodedata

from defusedxml import ElementTree as SafeXML
import requests
import yaml

from src.previsao import config, estado

INMET = 'https://apiprevmet3.inmet.gov.br'
NS = {'cap': 'urn:oasis:names:tc:emergency:cap:1.2'}
TIPOS = {
    'TEMPESTADE': 'tempestade', 'GRANIZO': 'granizo', 'VENDAVAL': 'vendaval',
    'CHUVAS INTENSAS': 'chuva_intensa', 'ACUMULADO DE CHUVA': 'chuva_intensa',
    'CICLONE': 'ciclone', 'CICLONE TROPICAL': 'ciclone',
    'CICLONE SUBTROPICAL': 'ciclone', 'CICLONE EXTRATROPICAL': 'ciclone',
}


def consultar(caminho):
    resposta = requests.get(INMET + caminho, timeout=(10, 30), allow_redirects=False)
    if resposta.status_code != 200:
        raise RuntimeError(f'INMET indisponível: HTTP {resposta.status_code}')
    return resposta


def codigos(texto):
    return set(re.findall(r'\bMG\s*\((31\d{5})\)', texto))


def ler_cap(xml, cidades, agora, parametros):
    raiz = SafeXML.fromstring(xml)
    def campo(no, nome):
        return no.findtext(f'cap:{nome}', '', NS).strip()

    if (campo(raiz, 'status') != 'Actual' or campo(raiz, 'scope') != 'Public'
            or campo(raiz, 'msgType') not in {'Alert', 'Update'}
            or not campo(raiz, 'sender').lower().endswith('@inmet.gov.br')):
        return []
    identificador = campo(raiz, 'identifier')
    if not identificador:
        return []
    emitido = datetime.fromisoformat(campo(raiz, 'sent'))
    if emitido.tzinfo is None or emitido > agora + timedelta(minutes=5):
        return []
    alertas = []
    for info in raiz.findall('cap:info', NS):
        evento = campo(info, 'event')
        sem_acentos = unicodedata.normalize('NFKD', evento).encode('ascii', 'ignore').decode()
        tipo = TIPOS.get(sem_acentos.upper())
        if tipo not in parametros['accepted_events']:
            continue
        inicio = datetime.fromisoformat(campo(info, 'onset') or campo(info, 'effective'))
        fim = datetime.fromisoformat(campo(info, 'expires'))
        if (inicio.tzinfo is None or fim.tzinfo is None or fim <= max(inicio, agora)
                or inicio > agora + timedelta(hours=parametros['next_hours'])):
            continue
        municipios = set()
        nomes_oficiais = {}
        for parametro in info.findall('cap:parameter', NS):
            if campo(parametro, 'valueName').casefold() in {'municipios', 'municípios'}:
                valor = campo(parametro, 'value')
                municipios.update(codigos(valor))
                nomes_oficiais.update({codigo: nome.strip() for nome, codigo in re.findall(r'(?:^|,)\s*([^,]+?)\s*-\s*MG\s*\((31\d{5})\)', valor)})
        locais = sorted({nomes_oficiais.get(codigo) or cidades[codigo] for codigo in municipios if codigo in nomes_oficiais or codigo in cidades})
        fonte = campo(info, 'web')
        if locais and re.fullmatch(r'https://avisos\.inmet\.gov\.br/\d+/?', fonte):
            alertas.append(dict(id=identificador, tipo=tipo, evento=evento, cidades=locais,
                                inicio=inicio.isoformat(), fim=fim.isoformat(), fonte=fonte,
                                severidade=campo(info, 'severity')))
    return alertas


def roteiro_oficial(aviso):
    inicio = datetime.fromisoformat(aviso['inicio']).astimezone(estado.fuso())
    fim = datetime.fromisoformat(aviso['fim']).astimezone(estado.fuso())
    evento = aviso['evento']
    cidades = ', '.join(aviso['cidades'])
    exemplos = ', '.join(aviso['cidades'][:4])
    nivel = {'Moderate': 'amarelo', 'Severe': 'laranja', 'Extreme': 'vermelho'}.get(aviso.get('severidade'), 'oficial')
    lista = cidades if len(cidades) < 1600 else 'Veja a lista completa no aviso oficial'
    periodo = f"{inicio:%d/%m às %H:%M} até {fim:%d/%m às %H:%M}"
    return {
        'tipo': 'alerta', 'apresenta': 'bia', 'validade': aviso['fim'],
        'titulo': f'AVISO DE {evento.upper()}',
        'etiquetas': ['AVISO OFICIAL DO INMET', f'ATÉ {fim:%d/%m %H:%M}'],
        'fonte': aviso['fonte'],
        'ticker': aviso['cidades'],
        'falas': [
            {'cena': 'abertura', 'fala': f'O Inmet emitiu um aviso de {evento.lower()} em Minas Gerais. Aviso {nivel}. Entre as localidades atingidas: {exemplos}.'},
            {'cena': 'alerta', 'titulo': evento.upper(),
             'detalhe': f'{len(aviso["cidades"])} municípios sob aviso',
             'fala': f'O aviso é válido de {periodo}. Veja os municípios no rodapé e confirme os detalhes na fonte oficial.'},
            {'cena': 'cta', 'chamada': 'CONFIRA O AVISO OFICIAL', 'sub': 'INMET',
             'fala': 'Consulte o aviso do Inmet para acompanhar a atualização e as orientações para a sua cidade.'},
        ],
        'legenda': f'Aviso do INMET: {evento}. Validade: {periodo}. Municípios sob aviso: {lista}. '
                   f'Fonte: {aviso["fonte"]} · {estado.arroba()}',
    }


def main():
    agora = datetime.now(estado.fuso())
    cidades = {str(loc['ibge']): loc['name'] for loc in config.locations_by_tier(2)}
    parametros = config.load_thresholds()['severe_weather']
    ativos = consultar('/avisos/ativos').json()
    if any(not isinstance(ativos.get(dia), list) for dia in ('hoje', 'futuro')):
        raise RuntimeError('Janelas da API do INMET ausentes')
    ids = {str(item['id']) for item in ativos['hoje'] + ativos['futuro']
           if codigos(item['municipios'])}
    alertas = []
    for identificador in sorted(ids):
        if not identificador.isdecimal():
            raise ValueError('Identificador INMET inválido')
        xml = consultar('/avisos/rss/' + identificador).content
        alertas.extend(ler_cap(xml, cidades, agora, parametros))
    saida = Path('output/alertas_mg.json')
    saida.parent.mkdir(exist_ok=True)
    saida.write_text(json.dumps(dict(checagem=agora.isoformat(), alertas=alertas),
                                indent=2, ensure_ascii=False))
    print(f'{len(alertas)} avisos oficiais elegíveis em Minas Gerais')
    if alertas:
        ordem = ('ciclone', 'granizo', 'tempestade', 'chuva_intensa', 'vendaval')
        selecionado = min(alertas, key=lambda a: (-{'Extreme': 3, 'Severe': 2, 'Moderate': 1}.get(a.get('severidade'), 0), ordem.index(a['tipo']), a['inicio']))
        saida.with_name('roteiro_alerta_mg.yml').write_text(
            yaml.safe_dump(roteiro_oficial(selecionado), allow_unicode=True, sort_keys=False))


if __name__ == '__main__':
    main()
