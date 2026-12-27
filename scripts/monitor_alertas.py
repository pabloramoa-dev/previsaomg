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
    'ONDA DE CALOR': 'onda_calor',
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
                                instrucoes=campo(info, 'instruction'),
                                descricao=campo(info, 'description')))   # vento, chuva e granizo vêm daqui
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
    if aviso['tipo'] == 'onda_calor':
        orientacao = ('Beba água e evite o sol forte. Atenção com idosos e crianças. '
                      'Em emergência ligue cento e noventa e nove ou cento e noventa e três.')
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
    base = ['editorial-v4', sorted(chave(a) + ':' + a['inicio'] + ':' + a['fim'] for a in avisos),
            [(g['periodo'],g['evento'],g['severidade'],g['fonte']) for g in resumo['grupos']]]
    return hashlib.sha256(json.dumps(base,ensure_ascii=False).encode()).hexdigest()[:24]


def roteiro_consolidado(avisos, resumo):
    fim = min(datetime.fromisoformat(a['fim']) for a in avisos)
    grupos = sorted(resumo['grupos'], key=lambda g: (-GRAVIDADE.get(g['severidade'],0),g['periodo'] != 'vigentes',g['evento'],g['fonte']))
    fontes = ' e '.join(sorted({g['fonte'] for g in grupos}))
    def area(nomes):
        return ', '.join(nomes) if len(nomes)<=10 else f'{len(nomes)} municípios'
    def dados(g):
        s = g['severidade']
        grau = {'Extreme':'extremo','Severe':'severo','Moderate':'moderado','Minor':'baixo'}.get(s,'oficial')
        cor = {'Extreme':'vermelho','Severe':'laranja','Moderate':'amarelo'}.get(s,'oficial')
        if g['fonte']=='INMET':
            grau=cor
        ds = lambda ts: sorted({datetime.fromisoformat(t).astimezone(estado.fuso()).date() for t in ts})
        di,df=ds(g['inicios']),ds(g['fins'])
        dia=lambda d:f'dia {d.day} do {d.month}'
        janela=(f'A partir do {dia(di[0])}. ' if g['periodo']=='futuros' else '')+(
            f'Até {dia(df[0])}' if len(df)==1 else f'Validades entre {dia(df[0])} e {dia(df[-1])}')
        locais=area(g['cidades']) if g['cidades'] else 'municípios não informados'
        if g['sem_lista'] and g['cidades']:
            locais += '; há também aviso sem lista municipal'
        return grau,cor,janela,locais
    # A abertura já informa o risco mais grave, sem vinheta ou total repetido.
    primeiro=grupos[0]
    grau,cor,janela,locais=dados(primeiro)
    prefixo='Atenção, Minas Gerais! '
    abertura=prefixo+f"{primeiro['evento'].capitalize()}, nível {grau}"+(' previsto' if primeiro['periodo']=='futuros' else '')+'.'
    falas=[dict(cena='abertura',quem='bia',fala=abertura,risco=primeiro['evento'],gravidade=cor)]
    linhas=['ALERTAS EM MINAS GERAIS']
    # Datas iguais podem ser anunciadas uma única vez, desde que não haja
    # avisos futuros ou janelas divergentes. Os cartões preservam cada data.
    datas={dados(g)[2] for g in grupos}
    comum=len(datas)==1 and all(g['periodo']=='vigentes' for g in grupos)
    anterior_fonte=None
    for pos,g in enumerate(grupos):
        grau,cor,janela,locais=dados(g)
        risco=g['evento'].lower()
        quem='bia' if pos%2==0 else 'bira'
        fonte=g['fonte']
        fonte_fala=(fonte+': ') if fonte!=anterior_fonte else ''
        anterior_fonte=fonte
        inicio=(f'{risco.capitalize()}, nível {grau}. ' if pos else '')
        if g['periodo']=='futuros':
            inicio='Aviso futuro: '+inicio
        cidade=g['cidades']
        lotes=[cidade[i:i+3] for i in range(0,len(cidade),3)] if 0<len(cidade)<=10 else [None]
        for i,lote in enumerate(lotes):
            texto=(fonte_fala+inicio if i==0 else '')+(', '.join(lote) if lote else locais)+'.'
            if i==len(lotes)-1:
                if lote and g['sem_lista']:
                    texto+=' Há aviso sem lista municipal.'
                if not comum:
                    texto+=' '+janela+'.'
            kw=dict(cena='cartaz',quem=quem,fala=texto,rotulo=('FUTURO' if g['periodo']=='futuros' else 'VIGENTE')+' • '+fonte,
                    nome=f"{g['evento']} — {grau}",risco=g['evento'],gravidade=cor,validade_card=janela)
            if lote:
                kw.update(lista_municipios='sim',**dict(zip(('onde','detalhe','quando'),lote)))
            else:
                kw.update(onde=locais)
            falas.append(kw)
        linhas.append(f"{fonte} | {g['periodo']} | {g['evento']} — {grau}: {locais}. {janela}.")
    if comum:
        falas[-1]['fala']+=' Todos os avisos têm validade '+next(iter(datas)).lower()+'.'
    if any(v!='ok' for v in resumo['fontes'].values()):
        falas[-1]['fala']+=' Consulta parcial.'
        linhas.append('Consulta parcial; confira as fontes oficiais.')
    riscos=' '.join(g['evento'].lower() for g in grupos)
    orient=[]
    if any(x in riscos for x in ('inunda','alag','enxurr','enchent','chuva')):
        orient.append('Evite áreas alagadas')
    if any(x in riscos for x in ('vendaval','vento','tempest','graniz','tornado')):
        orient.append('Procure abrigo seguro')
    if 'desliz' in riscos or 'massa' in riscos:
        orient.append('Afaste-se de encostas instáveis')
    if 'calor' in riscos:
        orient.append('Beba água e evite o sol forte')
    if not orient:
        orient.append('Siga a Defesa Civil')
    quem='bira' if falas[-1]['quem']=='bia' else 'bia'
    falas.append(dict(cena='frase',quem=quem,fala='. '.join(orient)+'. Emergências: cento e noventa e nove ou cento e noventa e três.'))
    falas.append(dict(cena='cta',quem='bia' if quem=='bira' else 'bira',fala='Compartilhe este alerta.',chamada='COMPARTILHE O ALERTA',sub='Defesa Civil / INMET'))
    rodape=f'\nFontes: https://avisos.inmet.gov.br/ e https://idap.mdr.gov.br/ · {estado.arroba()} · Ref. {chave_boletim(avisos,resumo)}'
    from padrao_alertas import montar as padrao, extras as dados_extras
    import re
    normalizados=[dict(a,url=a["fonte"] if str(a.get("fonte")).startswith("http") else a.get("url") or "",fonte="INMET" if a.get("orgao")=="INMET" else "Defesa Civil",
                       descricao=a.get("descricao") or a.get("description") or "") for a in avisos]
    _beats_novos, legenda, lista=padrao(normalizados,"Minas Gerais",estado.arroba(),datetime.fromisoformat(resumo["checagem"]),estado.fuso())
    _novo = False
    try:  # roteiro curto da política de alertas (3 falas)
        from padrao_alertas import cartazes as _cartazes
        if len(_beats_novos) in (3, 4):
            curtas = _cartazes(_beats_novos)
            # O renderizador em dupla exige abertura e CTA nas extremidades.
            # Preservar o texto e os apresentadores das três falas aprovadas.
            curtas[0]["cena"] = "abertura"
            curtas[-1].update(cena="cta", chamada="COMPARTILHE O ALERTA", sub="Defesa Civil / INMET")
            falas, _novo = curtas, True
    except Exception as exc:
        print('[politica_alertas] falas antigas:', repr(exc))
    # Manter os cartões e o comportamento já aprovados de Minas.
    for f in falas:
        if f.get("cena")!="cartaz": continue
        grupo=[a for a in normalizados if a.get("evento")==f.get("risco") and a["fonte"] in f.get("rotulo","")]
        extra=dados_extras(grupo)
        if extra and not f.get("lista_municipios"):
            f["detalhe"]=" · ".join(k+": "+v for k,v in extra)
    if not _novo:
        falas[-1]["fala"]="Confira sua cidade na descrição e nas fontes oficiais. Compartilhe este alerta."
    if any(v!='ok' for v in resumo['fontes'].values()):
        complemento="\nConsulta parcial; confira as fontes oficiais."
        if len(legenda)+len(complemento)<=2200: legenda+=complemento
    rodape=f'\nRef. {chave_boletim(avisos,resumo)}'
    if len(legenda)+len(rodape)>2200: rodape=''
    return dict(tipo='alerta',apresenta='bia',validade=fim.isoformat(),titulo=f"{primeiro['evento'].upper()} — {dados(primeiro)[0].upper()}",
                etiquetas=['AVISOS OFICIAIS',fontes],fonte=fontes,
                ticker=['DEFESA CIVIL 199','BOMBEIROS 193'],falas=falas,legenda=legenda+rodape)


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
    # Política de alertas (10/12/2026): só laranja/vermelho, sem repetir aviso
    # já em vigor desde ontem, no máximo 1 por dia (vermelho fura o limite).
    from politica_alertas import filtrar_oficiais
    alertas, motivo = filtrar_oficiais(
        [dict(a, fonte=a.get('fonte') or ('INMET' if a.get('orgao') == 'INMET' else 'Defesa Civil'))
         for a in alertas], agora)
    if not alertas:
        print('Sem alerta publicável:', motivo)
        return
    from alerta_amanha import completar
    alertas = completar(alertas, agora)   # opcional: sem ele o alerta sai igual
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
