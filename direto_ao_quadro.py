"""Direto ao quadro — cada cidade falada uma vez e o quadro logo após a abertura.

Pedido de 30/12/2026: o Reel falava a mesma cidade na abertura, na hora da
chuva e outra vez no quadro, que demorava a aparecer, e as pessoas saíam antes.
Um lugar só: roda por último sobre o roteiro pronto, antes da narração.

  - antes do quadro ficam só o aviso do INMET e a abertura;
  - hora da chuva e sensação térmica por cidade saem da voz (estão no quadro e
    na legenda do post, que é montada à parte e continua completa);
  - tempo seco, vento e a frase da região vêm depois do quadro;
  - cidade já falada não é repetida; continua visível no quadro;
  - citar a cidade no aviso oficial do INMET não conta: ali não há previsão dela.
"""
from __future__ import annotations

import math
import re

CHUVA_MM = 2.0
_REDUNDANTE = re.compile(r'HORA DA CHUVA|CHANCE DE CHUVA|CHUVA PREVISTA|SENSAÇÃO TÉRMICA|^MÁXIMA ·', re.I)
_DEPOIS = re.compile(r'^(Tempo seco|Vento(?: forte)?:|Índice ultravioleta|Nos intervalos de sol|Os modelos não concordam)')
_GRANDE_VOLUME = re.compile(
    r'Se você mora em (?P<nomes>.+?), preste atenção! Grande volume de chuva previsto (?P<quando>hoje|amanhã): '
    r'até (?P<mm>[\d.,]+) milímetros (?:em 24 horas|no dia), com risco de alagamentos\.(?P<resto>.*)', re.S)
_MAXIMA = re.compile(r'(?:Já em|Já no|Já na|Em|No|Na|Nos|Nas) (?P<n>[^.]+?), a máxima prevista é de (?P<v>-?\d+) graus\.')
_MIN_MAX = re.compile(r'(?P<n>[^.:]+?): mínima de (?P<a>-?\d+)(?: graus?)? e máxima de (?P<b>-?\d+) graus?\.')


def _n(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def ja_dita(nome, texto) -> bool:
    """A cidade já foi falada? 'Rio Grande' não é 'Rio Grande do Sul'."""
    return re.search(rf"(?<!\w){re.escape(nome)}(?!\w)(?!\s+d[aeo]s?\s+[A-ZÀ-Ý])", texto or '') is not None


def _trocar(b, fala):
    novo = dict(b, fala=fala)
    if 'legenda' in b:
        novo['legenda'] = fala
    return novo


def _dados(b):
    return b.get('dados') or {}


def _e_aviso(b):
    return bool(_dados(b).get('fonte_painel') or _dados(b).get('aviso_breve'))


def _abertura_curta(b):
    """(abertura de alagamento enxuta, comparação com hoje que vinha colada nela)."""
    m = _GRANDE_VOLUME.fullmatch(b['fala'].strip())
    if not m:
        return b, ''
    nomes = _dados(b).get('localidades')
    if not nomes:
        nomes = [x for x in m['nomes'].replace(' e outras localidades', ', +').split(', ') if x]
    nomes = [str(x) for x in nomes]
    texto = ' ou '.join(nomes) if len(nomes) <= 2 else ', '.join(nomes[:2]) + ' e outras cidades'
    return _trocar(b, f"Se você mora em {texto}, preste atenção! Até {m['mm']} milímetros de chuva "
                      f"{m['quando']}, com risco de alagamentos."), m['resto'].strip()


def _lista_de_cidades(cidades, ditas):
    """Até cinco cidades: as de chuva relevante e, completando, as mais quentes."""
    linhas = list({c['nome']: c for c in cidades if c.get('nome') and not ja_dita(c['nome'], ditas)}.values())
    chuva = sorted((c for c in linhas if _n(c.get('chuva_mm')) and round(c['chuva_mm']) >= CHUVA_MM),
                   key=lambda c: (-c['chuva_mm'], c['nome']))[:5]
    calor = sorted((c for c in linhas if c not in chuva and _n(c.get('max'))),
                   key=lambda c: (-c['max'], c['nome']))[:5 - len(chuva)]
    frases = []
    for rotulo, itens, campo, unidade in (('Chuva prevista', chuva, 'chuva_mm', 'milímetros'),
                                          ('Máximas', calor, 'max', 'graus')):
        if itens:
            partes = [f"{c['nome']}, {round(c[campo])}" for c in itens]
            partes[0] += ' ' + unidade
            frases.append(f"{rotulo}: {'; '.join(partes)}.")
    return ' '.join(frases)


def _enxugar(fala):
    """Mesmas cidades, ordem e números; o rótulo e a unidade são ditos uma vez só."""
    for regra, rotulo, valor in ((_MAXIMA, 'Máximas', lambda m: m['v']),
                                 (_MIN_MAX, 'Mínima e máxima', lambda m: f"{m['a']} e {m['b']}")):
        achados = list(regra.finditer(fala))
        if len(achados) < 2:
            continue
        partes = [f"{m['n'].strip()}, {valor(m)}" for m in achados]
        partes[0] += ' graus'
        resto = re.sub(r'\s{2,}', ' ', regra.sub(' ', fala)).strip()
        resto = resto.replace('Confira as temperaturas por cidade.', '').strip()
        return f"{rotulo}: {'; '.join(partes)}. {resto}".strip()
    return fala


def _quadro(b, ditas):
    cidades = _dados(b).get('cidades') or []
    nomes = sorted({c['nome'] for c in cidades if c.get('nome')}, key=len, reverse=True)
    fala = b['fala']
    if 'no quadro' in fala or 'em toda a região' in fala:      # só a faixa: fala as cidades
        lista = _lista_de_cidades(cidades, ditas)
        return _trocar(b, lista) if lista and not re.match(r'Confira (no|as outras)', fala) else b
    ficam = []
    for frase in re.findall(r'[^.]+(?:\.(?=\d)[^.]+)*\.?', fala):
        frase = frase.strip()
        citadas = [n for n in nomes if ja_dita(n, frase)]
        if frase and not (citadas and all(ja_dita(n, ditas) for n in citadas)):
            ficam.append(frase)
            ditas += ' ' + frase
    if not ficam:
        return _trocar(b, 'Confira as outras cidades no quadro.')
    return _trocar(b, _enxugar(' '.join(ficam)))


def _sem_cidade_repetida(b, ditas):
    """'Tempo seco: umidade de até 20 por cento em Floresta.' -> sem o lugar já dito."""
    if not re.match(r'(Tempo seco|Vento(?: forte)?:)', b['fala']):
        return b
    novo = dict(b)
    for campo in ('fala', 'legenda'):
        m = re.search(r' (?:em|no|na|nos|nas) ([A-ZÀ-Ý][^.]*)(?=\.)', b.get(campo) or '')
        if m and ja_dita(m[1], ditas):
            novo[campo] = b[campo][:m.start()] + b[campo][m.end():]
    return novo


def direto(batidas):
    """Roteiro reorganizado. Não altera a lista recebida; sem quadro, devolve igual."""
    quadros = [i for i, b in enumerate(batidas) if b.get('tipo') == 'resumo' and _dados(b).get('cidades')]
    if not quadros:
        return batidas
    antes, depois, abriu = [], [], False
    for b in batidas[:quadros[0]]:
        rotulo = f"{_dados(b).get('sub', '')}\n{_dados(b).get('titulo', '')}"
        if _e_aviso(b):
            antes.append(b)
        elif not abriu:
            abriu = True
            b, comparacao = _abertura_curta(b)
            antes.append(b)
            if comparacao:
                depois.append({'fala': comparacao, 'legenda': comparacao, 'tipo': 'nenhum', 'dados': {}})
        elif _dados(b).get('regional') or _DEPOIS.match(b['fala']):
            depois.append(b)
        elif b.get('tipo') == 'gancho' and any(_REDUNDANTE.search(x) for x in rotulo.split('\n')):
            continue
        else:
            antes.append(b)
    fim = quadros[-1] + 1
    ditas, saida = '', []
    for b in antes + list(batidas[quadros[0]:fim]) + depois + list(batidas[fim:]):
        if _dados(b).get('cidades') and b.get('tipo') == 'resumo':
            b = _quadro(b, ditas)
        else:
            b = _sem_cidade_repetida(b, ditas)
        if not _e_aviso(b):
            ditas += ' ' + b['fala']
        saida.append(b)
    return saida
