"""Monitora avisos CAP oficiais com interseção pelos códigos de municípios."""
from datetime import datetime, timedelta
import json
import hashlib
import os
import subprocess
import sys
from scripts.alertas_idap import coletar_idap, IDAP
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
                                severidade=campo(info, 'severity'), orgao='INMET',
                                instrucoes=campo(info, 'instruction')))
    return alertas


def chave(aviso, revisao=True):
    base = json.dumps([aviso.get('orgao','INMET'), aviso['id'], aviso['tipo'],
                       sorted(aviso['cidades']), aviso.get('severidade')], ensure_ascii=False)
    if revisao:
        base += '|municipios-v2'
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def roteiro_oficial(aviso):
    inicio = datetime.fromisoformat(aviso['inicio']).astimezone(estado.fuso())
    fim = datetime.fromisoformat(aviso['fim']).astimezone(estado.fuso())
    evento = aviso['evento']
    locais = aviso['cidades']
    cidades = ', '.join(locais)
    orgao = aviso.get('orgao', 'INMET')
    niveis = {'Moderate': 'moderado', 'Severe': 'severo', 'Extreme': 'extremo', 'Minor': 'baixo'}
    if orgao == 'INMET':
        niveis = {'Moderate': 'amarelo', 'Severe': 'laranja', 'Extreme': 'vermelho'}
    nivel = niveis.get(aviso.get('severidade'), 'oficial')
    periodo = f"{inicio:%d/%m às %H:%M} até {fim:%d/%m às %H:%M}"
    orientacao = ('Não atravesse áreas alagadas. Afaste-se de encostas instáveis. '
                  'Em emergência, ligue cento e noventa e nove ou cento e noventa e três.')
    if aviso['tipo'] in {'vendaval','granizo','tornado','ciclone'}:
        orientacao = ('Procure abrigo seguro, longe de janelas, árvores e postes. '
                      'Em emergência ligue cento e noventa e nove ou cento e noventa e três.')
    sem_lista = 'O aviso não informa os municípios atingidos. Isso não significa alerta para todas as cidades de Minas Gerais.'
    grupos = [locais[i:i+3] for i in range(0, len(locais), 3)]
    abertura = f'Atenção! {orgao} emitiu aviso de {evento.lower()}, nível {nivel}.'
    if locais:
        abertura = f'Atenção, {locais[0]}! {orgao} emitiu aviso de {evento.lower()}, nível {nivel}.'
    falas = [{'cena':'abertura','quem':'bia','fala':abertura}]
    for i, grupo in enumerate(grupos):
        falas.append({'cena':'cartaz','quem':'bira' if i % 2 == 0 else 'bia',
                      'rotulo':f'ÁREAS DO AVISO {i+1}/{len(grupos)}',
                      'nome':f'RISCO {nivel.upper()}',
                      **dict(zip(('onde','detalhe','quando'), grupo)),
                      'lista_municipios':'sim',
                      'fala':'Municípios no aviso: ' + ', '.join(grupo) + '.'})
    if not locais:
        falas.append({'cena':'cartaz','quem':'bira','rotulo':'ABRANGÊNCIA INFORMADA',
                      'nome':'MINAS GERAIS','onde':'Municípios não detalhados pela fonte',
                      'fala':sem_lista})
    falas.extend([
        {'cena':'alerta','quem':'bia','titulo':evento.upper(),
         'detalhe':f'Até {fim:%d/%m %H:%M}',
         'fala':f'O aviso vale até dia {fim.day} do {fim.month}, às {fim.hour} horas e {fim.minute} minutos.'},
        {'cena':'frase','quem':'bira','fala':orientacao},
        {'cena':'cta','quem':'bia','chamada':'COMPARTILHE O ALERTA','sub':orgao,
         'fala':'Compartilhe com quem mora nas áreas afetadas.'}
    ])
    lista = cidades if locais else sem_lista
    prefixo = f'Aviso de {orgao}: {evento}. Nível: {nivel}. Validade: {periodo}. Localidades: '
    sufixo = f'. {orientacao} Fonte: {aviso["fonte"]} · {estado.arroba()} · Ref. {chave(aviso)}'
    if len(prefixo + lista + sufixo) > 1900:
        lista = 'Lista integral nas telas do vídeo e no aviso oficial.'
    return {
        'tipo':'alerta','apresenta':'bia','validade':aviso['fim'],
        'titulo':f'ALERTA: {evento.upper()}',
        'etiquetas':[f'{orgao.upper()} - {nivel.upper()}',f'ATÉ {fim:%d/%m %H:%M}'],
        'fonte':aviso['fonte'],'ticker':locais or ['Municípios não informados pela fonte'],
        'falas':falas,'legenda':prefixo+lista+sufixo,
    }


def main():
    agora = datetime.now(estado.fuso())
    cidades = {str(loc['ibge']): loc['name'] for loc in config.locations_by_tier(2)}
    parametros = config.load_thresholds()['severe_weather']
    alertas, fontes = [], {}
    try:
        ativos = consultar('/avisos/ativos').json()
        if any(not isinstance(ativos.get(dia), list) for dia in ('hoje', 'futuro')):
            raise RuntimeError('Janelas da API do INMET ausentes')
        ids = {str(item['id']) for item in ativos['hoje'] + ativos['futuro']
               if codigos(item['municipios'])}
        falhas = 0
        for identificador in sorted(ids):
            try:
                if not identificador.isdecimal():
                    raise ValueError('Identificador INMET inválido')
                alertas.extend(ler_cap(consultar('/avisos/rss/' + identificador).content, cidades, agora, parametros))
            except Exception:
                falhas += 1
        fontes['inmet'] = 'parcial' if falhas else 'ok'
    except Exception as exc:
        fontes['inmet'] = type(exc).__name__
    try:
        dc, diagnostico = coletar_idap(cidades, agora, parametros['next_hours'])
        alertas.extend(dc)
        fontes['defesa_civil'] = diagnostico
    except Exception as exc:
        fontes['defesa_civil'] = type(exc).__name__
    saida = Path('output/alertas_mg.json')
    saida.parent.mkdir(exist_ok=True)
    roteiro = saida.with_name('roteiro_alerta_mg.yml')
    roteiro.unlink(missing_ok=True)
    saida.with_name('alerta_selecionado.json').unlink(missing_ok=True)
    alertas = [a for a in alertas if datetime.fromisoformat(a['fim']) > agora]
    saida.write_text(json.dumps(dict(checagem=agora.isoformat(), fontes=fontes, alertas=alertas),
                                indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'{len(alertas)} avisos oficiais elegíveis em Minas Gerais; fontes: {fontes}')
    if not alertas:
        if fontes.get('inmet') != 'ok' or fontes.get('defesa_civil') != 'ok':
            raise RuntimeError('Consulta incompleta: ausência de aviso não comprovada')
        return
    tags = set()
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        tags = set(subprocess.check_output(['git','tag','--list','alerta-mg-*'], text=True).splitlines())
    reemitir = os.environ.get('REEMITIR_MUNICIPIOS') == 'true'
    def concluido(a):
        novo = all(f'alerta-mg-{chave(a)}-{k}' in tags for k in ('reel','story'))
        antigo = all(f'alerta-mg-{chave(a, False)}-{k}' in tags for k in ('reel','story'))
        return novo or (antigo and not reemitir)
    elegiveis = [a for a in alertas if not concluido(a)]
    if not elegiveis:
        print('Avisos já processados; nenhuma nova publicação.')
        return
    selecionado = min(elegiveis, key=lambda a: (
        -{'Extreme':3,'Severe':2,'Moderate':1}.get(a.get('severidade'),0),
        -bool(a['cidades']),
        -int(datetime.fromisoformat(a.get('emitido',a['inicio'])).timestamp())))
    roteiro.write_text(yaml.safe_dump(roteiro_oficial(selecionado), allow_unicode=True, sort_keys=False), encoding='utf-8')
    saida.with_name('alerta_selecionado.json').write_text(json.dumps(
        {'chave': chave(selecionado), 'fim': selecionado['fim'], 'aviso': selecionado},
        ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
