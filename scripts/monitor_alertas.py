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
IDAP = 'https://idapfile.mdr.gov.br/idap/api/rss/cap'
CAP_NS = {'c': 'urn:oasis:names:tc:emergency:cap:1.2'}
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


def chave(aviso):
    base = json.dumps([aviso.get('orgao','INMET'), aviso['id'], aviso['tipo'],
                       sorted(aviso['cidades']), aviso.get('severidade')], ensure_ascii=False)
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def normal(s):
    return unicodedata.normalize('NFKD', str(s)).encode('ascii','ignore').decode().upper().strip()

def ler_idap(content, agora, municipios):
    """CAP oficial IDAP; só aceita localidades de MG identificadas por IBGE ou área textual explícita."""
    raiz=SafeXML.fromstring(content)
    alertas=[raiz] if raiz.tag == "{"+CAP_NS["c"]+"}alert" else raiz.findall(".//c:alert",CAP_NS)
    if not alertas and raiz.tag.split("}")[-1] not in ("feed","rss"):
        raise ValueError("Resposta IDAP não reconhecida")
    saida=[]
    cancelados=set()
    for a in alertas:
        def f(k): return a.findtext("c:"+k,"",CAP_NS)
        if f("status")=="Actual" and f("msgType") in ("Cancel","Update"):
            cancelados.update(x.split(",")[1] for x in f("references").split() if len(x.split(","))==3)
    for a in alertas:
        def f(k): return a.findtext("c:"+k,"",CAP_NS)
        if f("status")!="Actual" or f("msgType") not in ("Alert","Update") or f("scope")!="Public":
            continue
        if not f("identifier") or f("identifier") in cancelados or not f("sender"): continue
        try: sent=datetime.fromisoformat(f("sent"))
        except ValueError: continue
        if sent.tzinfo is None or sent>agora+timedelta(minutes=5): continue
        for info in a.findall("c:info",CAP_NS):
            def v(k): return info.findtext("c:"+k,"",CAP_NS)
            if v("language") and not v("language").lower().startswith("pt"): continue
            if "DEFESA CIVIL" not in normal(v("senderName")+" "+f("sender")).replace("_"," ").replace("-"," "): continue
            evento=normal(v("event"))
            if not evento or re.search(r"\b(TESTE|SIMULADO|DEMONSTRACAO|EXERCICIO)\b",evento+" "+normal(v("headline"))): continue
            tipos=(("TORNADO","tornado"),("DESLIZAMENTO","deslizamento"),("MOVIMENTO DE MASSA","deslizamento"),
                   ("ENXURRADA","enxurrada"),("INUNDAC","inundacao"),("TRANSBORDAMENTO","inundacao"),
                   ("ALAGAMENTO","alagamento"),("CICLONE","ciclone"),("GRANIZO","granizo"),
                   ("TEMPESTADE","temporal"),("TEMPORAL","temporal"),("CHUVA","chuva"),
                   ("VENDAVAL","vento"),("VENTO","vento"))
            tipo=next((t for k,t in tipos if k in evento),None)
            if not tipo: continue
            try:
                inicio=datetime.fromisoformat(v("onset") or v("effective") or f("sent"))
                fim=datetime.fromisoformat(v("expires"))
            except ValueError: continue
            if not inicio.tzinfo or not fim.tzinfo or fim<=agora or inicio>=fim or inicio>agora+timedelta(hours=24): continue
            locais=set()
            for area in info.findall("c:area",CAP_NS):
                desc=area.findtext("c:areaDesc","",CAP_NS).strip()
                for geo in area.findall("c:geocode",CAP_NS):
                    chave=normal(geo.findtext("c:valueName","",CAP_NS))
                    cod=geo.findtext("c:value","",CAP_NS).strip()
                    if ("IBGE" in chave or "MUNICIP" in chave) and cod in municipios:
                        locais.add(municipios[cod])
                # Sem código, só aceitar municípios explicitamente acompanhados de MG/Minas Gerais.
                for parte in re.split(r"[;\n]",desc):
                    for nome in municipios.values():
                        if re.search(r"(?<!\w)"+re.escape(normal(nome))+r"\s*[-/,()]\s*(?:MG|MINAS GERAIS)\b",normal(parte)):
                            locais.add(nome)
            if not locais: continue
            saida.append({"id":"idap:"+f("identifier"),"fonte":"Defesa Civil","url":"https://idap.mdr.gov.br/",
                "tipo":tipo,"evento":v("event"),"severidade":v("severity"),
                "cidades":sorted(locais,key=normal),"inicio":inicio.isoformat(),"fim":fim.isoformat(),
                "emitido_em":sent.isoformat(),"descricao":v("description"),"instrucoes":v("instruction")})
    return saida


def avisos_defesa(agora):
    r = requests.get('https://servicodados.ibge.gov.br/api/v1/localidades/estados/31/municipios', timeout=(10,30))
    r.raise_for_status()
    cidades = {str(x['id']):x['nome'] for x in r.json() if str(x['id']).startswith('31')}
    if len(cidades) != 853:
        raise ValueError('Cadastro MG incompleto')
    r = requests.get(IDAP, timeout=(10,30), allow_redirects=False)
    if r.status_code != 200:
        raise ValueError('IDAP indisponível')
    tipos = {'temporal':'tempestade','chuva':'chuva_intensa','vento':'vendaval'}
    return [dict(a, tipo=tipos.get(a['tipo'],a['tipo']), orgao='Defesa Civil', fonte=IDAP)
            for a in ler_idap(r.content, agora, cidades)]

def roteiro_oficial(aviso):
    inicio = datetime.fromisoformat(aviso['inicio']).astimezone(estado.fuso())
    fim = datetime.fromisoformat(aviso['fim']).astimezone(estado.fuso())
    evento = aviso['evento']
    orgao = aviso.get('orgao', 'INMET')
    cidades = ', '.join(aviso['cidades'])
    exemplos = ', '.join(aviso['cidades'][:5])
    orgao = aviso.get('orgao', 'INMET')
    niveis = {'Moderate': 'moderado', 'Severe': 'severo', 'Extreme': 'extremo', 'Minor': 'baixo'}
    if orgao == 'INMET':
        niveis = {'Moderate': 'amarelo', 'Severe': 'laranja', 'Extreme': 'vermelho'}
    nivel = niveis.get(aviso.get('severidade'), 'oficial')
    periodo = f"{inicio:%d/%m às %H:%M} até {fim:%d/%m às %H:%M}"
    orientacao = ('Evite atravessar áreas alagadas e fique longe de encostas instáveis. '
                  'Em caso de risco, procure um lugar seguro. Ligue cento e noventa e nove para a Defesa Civil '
                  'ou cento e noventa e três para os bombeiros.')
    if aviso['tipo'] in {'vendaval','granizo','tornado','ciclone'}:
        orientacao = ('Procure abrigo em uma construção segura, longe de janelas, árvores e postes. '
                      'Em emergência ligue cento e noventa e nove ou cento e noventa e três.')
    lista = cidades if len(cidades) < 1300 else 'Confira todos os municípios no aviso oficial. Exemplos: ' + exemplos
    return {
        'tipo': 'alerta', 'apresenta': 'bia', 'validade': aviso['fim'],
        'titulo': f'ALERTA: {evento.upper()}',
        'etiquetas': [f'{orgao.upper()} - {nivel.upper()}', f'ATÉ {fim:%d/%m %H:%M}'],
        'fonte': aviso['fonte'], 'ticker': aviso['cidades'],
        'falas': [
            {'cena': 'abertura', 'quem': 'bia', 'fala': f'Atenção, {exemplos}! {orgao} emitiu aviso de {evento.lower()}, nível {nivel}.'},
            {'cena': 'alerta', 'quem': 'bira', 'titulo': evento.upper(),
             'detalhe': f'{len(aviso["cidades"])} localidades identificadas',
             'fala': f'O aviso vale até dia {fim.day} do {fim.month}, às {fim.hour} horas e {fim.minute} minutos. Confira as localidades na tela e na fonte oficial.'},
            {'cena': 'frase', 'quem': 'bia', 'fala': orientacao},
            {'cena': 'cta', 'quem': 'bira', 'chamada': 'COMPARTILHE O ALERTA', 'sub': orgao,
             'fala': 'Envie este aviso a quem mora nas áreas afetadas e acompanhe as orientações oficiais.'},
        ],
        'legenda': f'Aviso de {orgao}: {evento}. Nível: {nivel}. Validade: {periodo}. Localidades: {lista}. '
                   f'{orientacao} Fonte: {aviso["fonte"]} · {estado.arroba()} · Ref. {chave(aviso)}',
    }


def main():
    agora = datetime.now(estado.fuso())
    cidades = {str(loc['ibge']): loc['name'] for loc in config.locations_by_tier(2)}
    parametros = config.load_thresholds()['severe_weather']
    alertas, fontes = [], {}
    try:
        alertas = []
    try:
        alertas.extend(avisos_defesa(agora))
    except Exception as exc:
        print('Defesa Civil indisponível:', type(exc).__name__)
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
    except Exception as exc:
        print('INMET indisponível:', type(exc).__name__)
        if not alertas:
            raise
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
    elegiveis = [a for a in alertas if not all(f'alerta-mg-{chave(a)}-{k}' in tags for k in ('reel','story'))]
    if not elegiveis:
        print('Avisos já processados; nenhuma nova publicação.')
        return
    selecionado = min(elegiveis, key=lambda a: (
        -{'Extreme':3,'Severe':2,'Moderate':1}.get(a.get('severidade'),0),
        -int(datetime.fromisoformat(a.get('emitido',a['inicio'])).timestamp())))
    roteiro.write_text(yaml.safe_dump(roteiro_oficial(selecionado), allow_unicode=True, sort_keys=False), encoding='utf-8')
    saida.with_name('alerta_selecionado.json').write_text(json.dumps(
        {'chave': chave(selecionado), 'fim': selecionado['fim'], 'aviso': selecionado},
        ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
