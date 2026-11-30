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


# Um boletim estadual, não um único CAP. Cada aviso original continua no JSON.
GRAVIDADE = {'Extreme': 3, 'Severe': 2, 'Moderate': 1, 'Minor': 0}
TOTAL_MG = 853


def consolidar_avisos(avisos, agora, fontes=None):
    from scripts.alertas_idap import norm
    ativos = [a for a in avisos if datetime.fromisoformat(a['fim']) > agora]
    grupos = {}
    conjuntos = {'vigentes': {}, 'futuros': {}}
    for a in ativos:
        periodo = 'vigentes' if datetime.fromisoformat(a['inicio']) <= agora else 'futuros'
        fonte = 'INMET' if a.get('orgao') == 'INMET' else 'Defesa Civil'
        nomes = {norm(n): n for n in a['cidades']}
        conjuntos[periodo].update(nomes)
        k = (periodo, a.get('severidade',''), norm(a['evento']), fonte)
        g = grupos.setdefault(k, dict(periodo=periodo, severidade=k[1], evento=a['evento'],
                                      fonte=fonte, cidades={}, sem_lista=0, inicios=[], fins=[], urls=set()))
        g['cidades'].update(nomes)
        g['sem_lista'] += not bool(nomes)
        g['inicios'].append(a['inicio'])
        g['fins'].append(a['fim'])
        g['urls'].add(a['fonte'])
    resultado = []
    for g in grupos.values():
        g['cidades'] = sorted(g['cidades'].values(), key=norm)
        g['urls'] = sorted(g['urls'])
        g['inicios'] = sorted(set(g['inicios']))
        g['fins'] = sorted(set(g['fins']))
        resultado.append(g)
    resultado.sort(key=lambda g: (g['periodo'] != 'vigentes', -GRAVIDADE.get(g['severidade'],0),
                                  g['evento'], g['fonte']))
    return dict(checagem=agora.isoformat(), total_estado=TOTAL_MG, fontes=fontes or {},
                vigentes=sorted(conjuntos['vigentes'].values(), key=norm),
                futuros=sorted(conjuntos['futuros'].values(), key=norm), grupos=resultado)


def percentual(n):
    return f'{100*n/TOTAL_MG:.1f}'.replace('.', ',')


def chave_boletim(avisos, resumo):
    base = [sorted(chave(a) + ':' + a['inicio'] + ':' + a['fim'] for a in avisos),
            [(g['periodo'],g['evento'],g['severidade'],g['fonte']) for g in resumo['grupos']]]
    return hashlib.sha256(json.dumps(base,ensure_ascii=False).encode()).hexdigest()[:24]


def roteiro_consolidado(avisos, resumo):
    agora = datetime.fromisoformat(resumo['checagem']).astimezone(estado.fuso())
    fim = min(datetime.fromisoformat(a['fim']) for a in avisos)
    n = len(resumo['vigentes'])
    nf = len(resumo['futuros'])
    total = len(set(resumo['vigentes']) | set(resumo['futuros']))
    fontes = ', '.join(sorted({g['fonte'] for g in resumo['grupos']}))
    if n:
        abertura = f'Atenção, Minas Gerais! {n} dos 853 municípios têm avisos vigentes identificados. São {percentual(n)} por cento do estado, segundo {fontes}.'
    else:
        abertura = f'Atenção, Minas Gerais! Há avisos oficiais de {fontes}.'
    if not n and nf:
        abertura += f' Há avisos futuros para {nf} municípios.'
    if not n and not nf:
        abertura += ' A fonte não detalhou os municípios.'
    if any(v != 'ok' for v in resumo['fontes'].values()):
        abertura += ' A consulta foi parcial.'
    falas = [{'cena':'abertura','quem':'bia','fala':abertura}]
    def fala(cena, texto, **kw):
        falas.append(dict(cena=cena, quem='bira' if len(falas)%2 else 'bia', fala=texto, **kw))
    if n:
        fala('cartaz', f'São {n} municípios com avisos vigentes, sem contar a mesma cidade duas vezes.',
             rotulo='MINAS GERAIS', nome=f'{n} DE 853', onde=f'{percentual(n)}% dos municípios')
    for g in resumo['grupos']:
        cidades = g['cidades']
        q = len(cidades)
        grau = {'Extreme':'extremo','Severe':'severo','Moderate':'moderado','Minor':'baixo'}.get(g['severidade'],'oficial')
        if g['fonte'] == 'INMET':
            grau = {'Extreme':'vermelho','Severe':'laranja','Moderate':'amarelo'}.get(g['severidade'],grau)
        futuro = g['periodo'] == 'futuros'
        inicio = min(datetime.fromisoformat(t) for t in g['inicios']).astimezone(estado.fuso())
        fim_g = min(datetime.fromisoformat(t) for t in g['fins']).astimezone(estado.fuso())
        janela = (f'A partir de {inicio:%d/%m %H:%M}. ' if futuro else '') + (
                  f'Até {fim_g:%d/%m %H:%M}' if len(g['fins']) == 1 else f'Validades variam; primeira até {fim_g:%d/%m %H:%M}')
        titulo = f"{g['evento']} — {grau}"
        texto = f"{g['fonte']}: {'aviso futuro' if futuro else 'aviso vigente'} de {g['evento'].lower()}, nível {grau}."
        if q:
            texto += f' {q} municípios, {percentual(q)} por cento do estado.'
        if g['sem_lista']:
            texto += ' Há aviso sem identificação municipal.'
        fala('cartaz', texto, rotulo=('FUTURO' if futuro else 'VIGENTE') + ' • ' + g['fonte'],
             nome=titulo, onde=f'{q} municípios identificados' if q else 'Municípios não informados', detalhe=janela)
        # Menos de dez no total: todos. Para avisos graves extensos, resumir
        # e citar exemplos, sem dar a entender que sejam as únicas localidades.
        destacar = cidades if total < 10 or (GRAVIDADE.get(g['severidade'],0) >= 2 and q < 10) else (
            cidades[:3] if GRAVIDADE.get(g['severidade'],0) >= 2 else [])
        for i in range(0,len(destacar),3):
            lote = destacar[i:i+3]
            parcial = len(destacar) < q
            fala('cartaz', ('Entre os municípios afetados: ' if parcial else 'Municípios: ') + ', '.join(lote) + '.',
                 rotulo=('EXEMPLOS' if parcial else 'MUNICÍPIOS') + ' • ' + grau.upper(),
                 nome=g['evento'], lista_municipios='sim', **dict(zip(('onde','detalhe','quando'),lote)))
    if nf and n:
        fala('frase', f'Além disso, há avisos futuros para {nf} municípios. As áreas podem se sobrepor.')
    fala('frase','Não atravesse áreas alagadas. Em caso de tempestade, procure abrigo longe de árvores e janelas. Emergências: Defesa Civil, cento e noventa e nove, ou bombeiros, cento e noventa e três.')
    fala('cta','Compartilhe e confira o aviso oficial da sua cidade.', chamada='COMPARTILHE O ALERTA', sub='Defesa Civil / INMET')
    linhas = [f'Minas Gerais: {n} de {TOTAL_MG} municípios com avisos vigentes identificados ({percentual(n)}%).',
              f'Avisos futuros: {nf} municípios; união das duas janelas: {total}.']
    if any(v != 'ok' for v in resumo['fontes'].values()):
        linhas.append('Consulta parcial; os totais podem estar incompletos.')
    for g in resumo['grupos']:
        q=len(g['cidades'])
        linhas.append(f"{g['fonte']} | {g['periodo']} | {g['evento']} ({g['severidade']}): {q} municípios" +
                      (', ' + ', '.join(g['cidades']) if q and q < 10 else '') +
                      ('; há aviso sem lista municipal' if g['sem_lista'] else '') + '.')
    rodape = f'\nFontes: https://avisos.inmet.gov.br/ e https://idap.mdr.gov.br/ · {estado.arroba()} · Ref. {chave_boletim(avisos,resumo)}'
    legenda = '\n'.join(linhas)
    if len(legenda)+len(rodape)>1950:
        legenda = legenda[:1700].rsplit('\n',1)[0]+'\nDemais avisos detalhados no vídeo e fontes oficiais.'
    return dict(tipo='alerta', apresenta='bia', validade=fim.isoformat(), titulo='ALERTAS EM MINAS GERAIS',
                etiquetas=[f'{n} MUNICÍPIOS VIGENTES',f'{percentual(n)}% DO ESTADO'], fonte=fontes,
                ticker=[f'{g["fonte"]}: {g["evento"]} — {len(g["cidades"])} municípios ({g["periodo"]})' for g in resumo['grupos']],
                falas=falas, legenda=legenda+rodape)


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
    resumo = consolidar_avisos(alertas, agora, fontes)
    saida.with_name('resumo_alertas_mg.json').write_text(json.dumps(resumo,ensure_ascii=False,indent=2),encoding='utf-8')
    identificador = chave_boletim(alertas,resumo)
    if all(f'alerta-mg-{identificador}-{k}' in tags for k in ('reel','story')):
        print('Boletim consolidado já processado.')
        return
    r = roteiro_consolidado(alertas,resumo)
    roteiro.write_text(yaml.safe_dump(r, allow_unicode=True, sort_keys=False),encoding='utf-8')
    saida.with_name('alerta_selecionado.json').write_text(json.dumps(
        {'chave':identificador,'fim':r['validade'],'avisos':alertas},ensure_ascii=False),encoding='utf-8')
    print(f"Boletim consolidado: {len(resumo['vigentes'])} municípios vigentes; {len(resumo['futuros'])} futuros; {len(resumo['grupos'])} grupos.")


if __name__ == '__main__':
    main()
