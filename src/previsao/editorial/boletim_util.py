"""Boletim útil — roteiro padrão da rede de previsão (aprovado em 10/12/2026).

O que a pessoa precisa para decidir o dia, nesta ordem:
  1. grande volume de chuva (>= 50 mm)    -> abre o Reel (regra da rede)
  2. ONDE e A QUE HORAS chove              -> horário, nunca só "%"
  3. quanto calor faz de verdade           -> sensação térmica e UV, quando o dado existe
  4. o quadro das regiões                  -> a voz só diz a faixa
  5. uma dica prática                      -> protetor ou casaco
  6. CTA curto                             -> a central de atendimento responde

Regras:
  - com vários modelos (ICON/ECMWF/GFS/MET), cada número é a MEDIANA deles;
    quando discordam muito da chuva, a fala admite que pode mudar;
  - só MET Norway (canais estaduais): a chuva sai do volume HORA A HORA
    (sem "chance %"); sensação e UV só entram se o dado existir;
  - vento só com rajada >= 45 km/h (ou vento médio >= 40 km/h sem rajada);
  - sem gancho duplo de temperatura e sem destaque fixo da semana;
  - a legenda do post usa os MESMOS fatos do vídeo.

Desligar sem editar código: BOLETIM_UTIL=0 volta ao roteiro antigo.
Qualquer erro aqui também volta ao roteiro antigo (ver gerar_hf.py).
"""
from __future__ import annotations

import math
import sys
from datetime import datetime
import os
from statistics import median

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # raiz: fala_final.py
from fala_final import CHAMADA_FINAL, FALA_FINAL  # noqa: E402
from .formats import abertura_chuva_24h, batida  # noqa: E402
from .script import faixa_escrita, faixa_falada, hora_agora

try:                                   # canais estaduais (com estado.py)
    from .. import estado as _estado
except ImportError:                    # canal sem estado.py
    _estado = None

CHUVA_PROB = 50       # mediana dos modelos a partir da qual "chove ali"
CHUVA_MM = 2.0        # só MET: volume no dia a partir do qual "chove ali"
CHUVA_MM_HORA = 0.5   # só MET: hora com chuva
RAJADA_KMH = 45
RAJADA_ALERTA_KMH = 60   # abaixo disto o vento é informado sem a tela vermelha de ATENÇÃO
VENTO_MEDIO_KMH = 40
FORA_DO_GRUPO = {'regiao_dos_lagos'}   # zonas faladas à parte (RJ)
NOMES_CURTOS = {'Duque de Caxias': 'Caxias', 'Armação dos Búzios': 'Búzios'}
PREP_REGIAO = {'Centro': 'no Centro', 'Centro do Rio': 'no Centro', 'Zona Sul': 'na Zona Sul',
               'Zona Norte': 'na Zona Norte', 'Zona Oeste': 'na Zona Oeste',
               'Zona Leste': 'na Zona Leste', 'Baixada': 'na Baixada',
               'Serra': 'na Serra', 'Litoral': 'no Litoral', 'Grande BH': 'na Grande BH'}


def ligado() -> bool:
    return os.environ.get('BOLETIM_UTIL', '1').strip() != '0'


def _n(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def consenso(loc, campo):
    vals = [m.get(campo) for m in (loc.get('models') or {}).values() if isinstance(m, dict)]
    vals = [v for v in vals if _n(v)]
    if len(vals) >= 2:
        return median(vals)
    return loc.get(campo) if _n(loc.get(campo)) else None


def _lista(nomes):
    nomes = list(nomes)
    return nomes[0] if len(nomes) == 1 else ', '.join(nomes[:-1]) + ' e ' + nomes[-1]


def _lista_em(nomes):
    """['Ipiaú','Itabela','Centro'] -> 'em Ipiaú, Itabela e no Centro' (preposição só quando muda)."""
    partes, ant = [], None
    for n in nomes:
        t = _em(n)
        prep = t.split(' ', 1)[0]
        partes.append(t.split(' ', 1)[1] if prep == ant and prep == 'em' else t)
        ant = prep
    return _lista(partes)


def _h(texto):
    return int(str(texto).split(':')[0])


def _periodo(h):
    return 'de madrugada' if h < 6 else 'pela manhã' if h < 12 else 'à tarde' if h < 18 else 'à noite'


def _em(nome):
    """'em Niterói' / 'na Zona Sul' — usa as preposições do estado quando há."""
    if nome in PREP_REGIAO:
        return PREP_REGIAO[nome]
    if nome in ('outros bairros', 'outras cidades'):
        return f'em {nome}'
    if _estado is not None:
        try:
            from ..geo.preposicao import em_local
            return em_local(nome)
        except Exception:
            pass
    else:
        try:
            from ..geo.preposicao import em_local
            return em_local(nome)
        except Exception:
            pass
    return f'em {nome}'


def _onde_geral():
    if _estado is None:
        return 'no Rio'
    try:
        return _estado.em()
    except Exception:
        return 'na região'


# ------------------------------------------------------------- chuva ---
def _tem_probabilidade(locs):
    return any(_n(consenso(l, 'rain_probability_pct')) for l in locs)


def _pico_horario(loc, data, agora):
    """Só MET: hora de maior chuva no dia (e a partir de agora)."""
    melhor = None
    for r in loc.get('hourly') or []:
        t = str(r.get('time', ''))
        if data and not t.startswith(str(data)[:10]):
            continue
        mm = r.get('precipitation')
        if not _n(mm) or mm < CHUVA_MM_HORA:
            continue
        h = _h(t[11:16]) if len(t) >= 13 else None
        if h is None or (agora is not None and h < agora):
            continue
        if melhor is None or mm > melhor[1]:
            melhor = (h, mm)
    return melhor[0] if melhor else None


def pico(loc, data, agora, com_prob):
    if com_prob:
        j = loc.get('rain_window') or {}
        if j.get('peak_hour'):
            h = _h(j['peak_hour'])
            return h if agora is None or h >= agora else None
        return None
    return _pico_horario(loc, data, agora)


PER_FALA = {'manha': 'pela manhã', 'tarde': 'à tarde', 'noite': 'à noite', 'dia': 'ao longo do dia'}
UMIDADE_SECA = 30


def _inmet_chuva(loc):
    """Períodos em que a previsão oficial do INMET indica chuva (segunda fonte)."""
    return list((loc.get('inmet') or {}).get('chuva_periodos') or [])


def chove(loc, com_prob):
    if com_prob:
        return (consenso(loc, 'rain_probability_pct') or 0) >= CHUVA_PROB
    mm = loc.get('rain_mm') if _n(loc.get('rain_mm')) else 0
    # MET com volume relevante, ou MET com algum volume confirmado pelo INMET
    return mm >= CHUVA_MM or (mm >= CHUVA_MM_HORA and bool(_inmet_chuva(loc)))


def grupos_de_chuva(locs, data, agora, destaque_ids=()):
    com_prob = _tem_probabilidade(locs)
    forca = (lambda l: -(consenso(l, 'rain_probability_pct') or 0)) if com_prob else \
            (lambda l: -(l.get('rain_mm') or 0))
    # cidades do quadro e pontos principais primeiro: o público as reconhece
    chave = lambda l: (l.get('id') not in destaque_ids, l.get('sample_tier') or 9, forca(l))
    chuvosos = sorted([l for l in locs if chove(l, com_prob)], key=chave)
    grupos = []
    for rotulo, membros in (('principal', [l for l in chuvosos if l.get('zone') not in FORA_DO_GRUPO]),
                            ('lagos', [l for l in chuvosos if l.get('zone') in FORA_DO_GRUPO])):
        if not membros:
            continue
        picos = sorted(p for p in (pico(l, data, agora, com_prob) for l in membros) if p is not None)
        jan = None
        if picos and picos[-1] - picos[0] <= 6:
            jan = (f'{picos[0]:02d}:00', f'{min(picos[-1] + 1, 23):02d}:00')
        elif picos:
            jan = ('dia', None)
        else:   # sem horário na MET: usa o período do resumo oficial do INMET
            pers = [q for l in membros for q in _inmet_chuva(l)]
            if pers:
                jan = ('periodo', max(set(pers), key=lambda q: (pers.count(q), -list(PER_FALA).index(q))))
        nomes = [NOMES_CURTOS.get(l['name'], l['name']) for l in membros[:3]]
        grupos.append({'tipo': rotulo, 'nomes': nomes, 'janela': jan, 'n': len(membros)})
    return grupos, com_prob


def _divergem(locs):
    sp = [(l.get('agreement') or {}).get('rain_probability_spread_pct') for l in locs]
    sp = [s for s in sp if _n(s)]
    return len(sp) > 0 and median(sp) >= 40 and any(len(l.get('models') or {}) >= 2 for l in locs)


# ------------------------------------------------------------- quadro ---
def enriquecer(cidades, locs, data, agora):
    """Acrescenta sensação, chance de consenso e hora da chuva às linhas."""
    com_prob = _tem_probabilidade(locs)
    for c in cidades:
        loc = next((l for l in locs if l.get('id') == c.get('id')), {})
        s = consenso(loc, 'apparent_max_c')
        if _n(s):
            c['sensacao'] = round(s)
        p = consenso(loc, 'rain_probability_pct')
        if _n(p):
            c['prob_chuva'] = round(p)
        if loc and chove(loc, com_prob):
            h = pico(loc, data, agora, com_prob)
            if h is not None:
                c['hora_chuva'] = f'{h}h'
            elif _inmet_chuva(loc):
                c['hora_chuva'] = _inmet_chuva(loc)[0].replace('manha', 'manhã')
        u = (loc.get('inmet') or {}).get('umidade_min') if loc else None
        if _n(u):
            c['umidade_min'] = u
    return cidades


# ------------------------------------------------- amanhã x hoje (18h) ---
def _media(xs):
    xs = [x for x in xs if _n(x)]
    return sum(xs) / len(xs) if xs else None


def _hoje_parcial(snapshot):
    """MET só manda as horas que faltam: coleta a partir das 9h tem o 'hoje' incompleto."""
    f = snapshot.get('forecast') or {}
    if f.get('primary_model') != 'met_no':
        return False          # Open-Meteo: valores diários do dia inteiro
    try:
        return datetime.fromisoformat(str(snapshot.get('generated_at'))).hour >= 9
    except (TypeError, ValueError):
        return True


def comparacao(snapshot):
    """Frase que compara amanhã com hoje (máxima, sensação, madrugada, chuva).

    Regra do canal (10/12/2026): o vídeo das 18h sempre compara com o dia de
    hoje, para a pessoa saber o que muda e o vídeo nunca sair igual.
    Base honesta: se os dois dias têm a previsão oficial do INMET (dia inteiro),
    a temperatura é comparada por ela; se o 'hoje' da MET está incompleto
    (coleta do fim do dia), a temperatura não é comparada.
    """
    f = snapshot.get('forecast') or {}
    hoje = {l.get('id'): l for l in (f.get('today') or {}).get('locations') or []}
    amanha = [l for l in (f.get('tomorrow') or {}).get('locations') or []
              if l.get('zone') not in FORA_DO_GRUPO and l.get('id') in hoje]
    pares = [(hoje[l['id']], l) for l in amanha]
    if not pares:
        return ''
    parcial = _hoje_parcial(snapshot)

    def delta(campo_inmet, campo):
        oficiais = [(a['inmet'][campo_inmet] - h['inmet'][campo_inmet]) for h, a in pares
                    if _n((h.get('inmet') or {}).get(campo_inmet)) and _n((a.get('inmet') or {}).get(campo_inmet))]
        if len(oficiais) >= max(1, len(pares) // 2):
            return _media(oficiais)
        if parcial:
            return None
        return _media([a.get(campo) - h.get(campo) for h, a in pares if _n(a.get(campo)) and _n(h.get(campo))])

    dmax, dmin = delta('temp_max', 'max_c'), delta('temp_min', 'min_c')
    dsen = None if parcial else _media([consenso(a, 'apparent_max_c') - consenso(h, 'apparent_max_c')
                                        for h, a in pares if _n(consenso(a, 'apparent_max_c'))
                                        and _n(consenso(h, 'apparent_max_c'))])
    max_am = _media([a.get('max_c') for _, a in pares])
    frase = ''
    if dmax is not None:
        n = round(abs(dmax))
        if dmax >= 1.5:
            frase = f"Em relação a hoje, fica mais quente: as máximas sobem cerca de {n} {'grau' if n == 1 else 'graus'}"
            if dsen is not None and dsen >= 1.5:
                frase += ', e a sensação térmica também sobe'
        elif dmax <= -1.5:
            adj = 'mais frio' if (max_am or 30) < 22 else 'menos quente'
            frase = f"Em relação a hoje, fica {adj}: as máximas caem cerca de {n} {'grau' if n == 1 else 'graus'}"
            if dsen is not None and dsen <= -1.5:
                frase += ', e a sensação térmica também diminui'
        else:
            frase = 'A temperatura fica parecida com a de hoje'
            if dsen is not None and dsen >= 2:
                frase += f', mas a sensação térmica sobe cerca de {round(dsen)} graus'
            elif dsen is not None and dsen <= -2:
                frase += f', mas a sensação térmica cai cerca de {round(abs(dsen))} graus'
        frase += '.'
        if dmin is not None and dmin <= -3:
            frase += ' A madrugada fica mais fria.'
        elif dmin is not None and dmin >= 3:
            frase += ' A madrugada fica mais quente.'
    # chuva: com 'hoje' incompleto, vale o resumo oficial do INMET para hoje
    if parcial:
        com_inmet = [h for h, _ in pares if h.get('inmet')]
        chuva_hoje = any(_inmet_chuva(h) for h in com_inmet) if com_inmet else None
    else:
        chuva_hoje = any(chove(h, _tem_probabilidade(list(hoje.values()))) for h, _ in pares)
    chuva_am = any(chove(a, _tem_probabilidade([x for _, x in pares])) for _, a in pares)
    if chuva_hoje is not None:
        if chuva_am and not chuva_hoje:
            frase += (' E, diferente de hoje, amanhã tem chuva.' if frase else 'Diferente de hoje, amanhã tem chuva.')
        elif chuva_hoje and not chuva_am:
            frase += (' E a chuva de hoje dá uma trégua.' if frase else 'A chuva de hoje dá uma trégua amanhã.')
    return frase.strip()


# ------------------------------------------------------------- roteiro ---
def batidas_util(snapshot, amanha, cidades):
    """`cidades` = as linhas do quadro que o repositório já monta (cinco_regioes)."""
    bloco = snapshot['forecast']['tomorrow' if amanha else 'today']
    locs = bloco.get('locations') or []
    data = bloco.get('date')
    quando = 'amanhã' if amanha else 'hoje'
    agora = None if amanha else hora_agora()
    principais = [l for l in locs if l.get('zone') not in FORA_DO_GRUPO] or locs

    cidades = enriquecer(cidades, locs, data, agora)
    grupos, com_prob = grupos_de_chuva(locs, data, agora, {c.get('id') for c in cidades})
    maxs = [l['max_c'] for l in principais if _n(l.get('max_c'))]
    if not maxs:
        raise ValueError('sem máximas válidas')
    sens = [round(s) for s in (consenso(l, 'apparent_max_c') for l in principais) if _n(s)]
    s_max = max(sens) if sens else None
    t_max = round(max(maxs))
    calor_sens = s_max is not None and s_max >= 32 and s_max - t_max >= 3
    calor_forte = not calor_sens and t_max >= 35
    uvs = [l['uv_index_max'] for l in locs if _n(l.get('uv_index_max'))]
    uv = max(uvs) if uvs else None

    b = []
    # 1) abertura
    alerta = abertura_chuva_24h(bloco, quando)
    if alerta:
        b.append(alerta)
    else:
        partes = []
        if not amanha and any(_n(l.get('wind_gust_max_kmh')) and l['wind_gust_max_kmh'] >= RAJADA_ALERTA_KMH
                              for l in locs):
            partes.append('vento forte')   # o lugar e a força vêm na tela de alerta
        if calor_sens:
            partes.append(f'sensação de até {s_max} graus')
        elif calor_forte:
            partes.append(f'calor forte, com até {t_max} graus')
        if grupos:
            j = grupos[0]['janela']
            if j and j[0] == 'periodo':
                partes.append('chuva ' + PER_FALA[j[1]])
            elif j and j[1]:
                partes.append('chuva ' + _periodo(_h(j[0])))
            elif j:
                partes.append('chuva em vários momentos do dia')
            else:
                partes.append('chance de pancada de chuva')
        elif not partes:
            partes.append('sem chuva significativa')
        if len(partes) == 1 and not (calor_sens or calor_forte):
            partes.insert(0, f'máximas entre {round(min(maxs))} e {t_max} graus')
        b.append(batida(f'{quando.capitalize()} {_onde_geral()}: ' + ' e '.join(partes) + '.'))

    # 1b) às 18h: sempre comparar amanhã com hoje (regra do canal)
    if amanha:
        try:
            comp = comparacao(snapshot)
        except Exception:
            comp = ''
        if comp:
            b[0] = dict(b[0], fala=b[0]['fala'] + ' ' + comp, legenda=b[0]['legenda'] + ' ' + comp)

    # 2) onde e a que horas chove (uma batida)
    if grupos:
        falas, legs, num, local = [], [], 'chuva', ''
        for g in grupos[:2 if amanha else 1]:   # de manhã, só o principal
            outros = 'outros bairros' if _estado is None else 'outras cidades'
            if g['tipo'] == 'lagos':
                onde = 'na Região dos Lagos'
            elif g['n'] > 3:
                onde = _lista_em(g['nomes'] + [outros])
            else:
                onde = _lista_em(g['nomes'])
            j = g['janela']
            if j and j[0] == 'periodo' and not falas:
                falas.append(f'{onde}, a chuva é mais provável {PER_FALA[j[1]]}')
                legs.append(falas[-1])
                num, local = j[1].replace('manha', 'manhã').upper(), g['nomes'][0].upper()
            elif j and j[0] == 'periodo':
                falas.append(f'{onde}, chuva {PER_FALA[j[1]]}')
                legs.append(falas[-1])
            elif j and j[1] and not falas:
                falas.append(f'{onde}, a chuva é mais provável {faixa_falada(*j)}')
                legs.append(f'{onde}, a chuva é mais provável {faixa_escrita(*j)}')
                num, local = f'{_h(j[0])}h', g['nomes'][0].upper()
            elif j and j[1]:
                t = f'{onde}, a partir das {_h(j[0])}h'
                falas.append(t.replace(f'{_h(j[0])}h', faixa_falada(j[0], j[1]).split(' às ')[0].split(' ', 1)[1]))
                legs.append(t)
            elif j:
                t = f'{onde}, chuva em vários momentos do dia'
                falas.append(t)
                legs.append(t)
            else:
                t = (f'{onde}, pode ter pancada, mas os modelos ainda divergem' if com_prob
                     else f'{onde}, pode chover em algum momento')
                falas.append(t)
                legs.append(t)
        f, l = '; '.join(falas) + '.', '; '.join(legs) + '.'
        sub = 'HORA DA CHUVA · ' + quando.upper()
        if num == 'chuva':   # sem horário: mostra a chance (ou o volume) do 1º local citado
            g0 = grupos[0]
            loc0 = next((x for x in locs if NOMES_CURTOS.get(x['name'], x['name']) == g0['nomes'][0]), {})
            p0, mm0 = consenso(loc0, 'rain_probability_pct'), loc0.get('rain_mm')
            if com_prob and _n(p0):
                num, sub = f'{round(p0)}%', 'CHANCE DE CHUVA · ' + quando.upper()
            elif _n(mm0):
                num, sub = f'{max(1, round(mm0))} mm', 'CHUVA PREVISTA · ' + quando.upper()
            local = g0['nomes'][0].upper()
        b.append(batida(f[0].upper() + f[1:], 'gancho', l[0].upper() + l[1:], numero=num,
                        tema='chuva', sub=sub, local=local,
                        destaque_local=True))   # protegido contra o corte de duração
    elif _divergem(locs):
        b.append(batida('Os modelos não concordam sobre chuva: pode ter pancada isolada.'))

    # 3) calor de verdade
    # De manhã a manchete já diz a sensação: aqui fica só o índice ultravioleta.
    if calor_sens and not amanha and not alerta:
        if uv is not None and uv >= 8:
            nivel_uv = 'muito alto' if uv < 11 else 'extremo'
            b.append(batida(f'Nos intervalos de sol, o índice ultravioleta fica {nivel_uv}.' if grupos
                            else f'Índice ultravioleta {nivel_uv} {quando}.', 'gancho',
                            numero=f'UV {round(uv)}', tema='calor', sub='ÍNDICE ULTRAVIOLETA · ' + quando.upper()))
    elif calor_sens:
        quentes = [(c['regiao'] if c.get('regiao') in PREP_REGIAO else c['nome']) for c in cidades
                   if c.get('sensacao', 0) >= s_max - 1]
        quentes = list(dict.fromkeys(quentes))
        onde = ('em quase toda a região' if len(quentes) >= 4 else
                _lista_em(quentes) if quentes else _onde_geral())
        fala = f'Sensação de até {s_max} graus {onde}.'
        if uv is not None and uv >= 8:
            nivel_uv = 'muito alto' if uv < 11 else 'extremo'
            # UV da MET é o de céu limpo: em dia de chuva, vale para os intervalos de sol
            fala += (f' Nos intervalos de sol, o índice ultravioleta fica {nivel_uv}.' if grupos
                     else f' Índice ultravioleta {nivel_uv}.')
        b.append(batida(fala, 'gancho', numero=f'{s_max}°', tema='calor',
                        sub='SENSAÇÃO TÉRMICA · ' + quando.upper(), destaque_local=True))
    elif calor_forte:
        quente = max(principais, key=lambda l: l.get('max_c') or -99)
        b.append(batida(f"Calor forte: até {t_max} graus {_em(quente['name'])}.", 'gancho',
                        numero=f'{t_max}°', tema='calor', sub='MÁXIMA · ' + quando.upper(),
                        local=quente['name'].upper()))

    # 3b) tempo seco (umidade mínima do INMET): vale no Centro-Oeste e no interior
    secos = sorted([l for l in principais if _n((l.get('inmet') or {}).get('umidade_min'))
                    and l['inmet']['umidade_min'] <= UMIDADE_SECA],
                   key=lambda l: l['inmet']['umidade_min'])
    if secos:
        u = secos[0]['inmet']['umidade_min']
        b.append(batida(f"Tempo seco: umidade de até {u} por cento {_em(secos[0]['name'])}.", 'gancho',
                        f"Tempo seco: umidade de até {u}% {_em(secos[0]['name'])}.",
                        numero=f'{u}%', tema='seco', sub='UMIDADE DO AR · ' + quando.upper(),
                        local=secos[0]['name'].upper()))

    # 4) vento só quando é de verdade
    raj = [(l['wind_gust_max_kmh'], l) for l in locs if _n(l.get('wind_gust_max_kmh'))]
    med = [(l['wind_max_kmh'], l) for l in locs if _n(l.get('wind_max_kmh'))]
    forte = None
    if raj and max(raj, key=lambda x: x[0])[0] >= RAJADA_KMH:
        v, l = max(raj, key=lambda x: x[0])
        forte = (f'Vento forte: rajadas de até {v:g} quilômetros por hora {_em(l["name"])}.',
                 f'rajadas de até {v:g} km/h · {l["name"]}')
    elif not raj and med and max(med, key=lambda x: x[0])[0] >= VENTO_MEDIO_KMH:
        v, l = max(med, key=lambda x: x[0])
        forte = (f'Vento forte: até {v:g} quilômetros por hora {_em(l["name"])}.',
                 f'vento de até {v:g} km/h · {l["name"]}')
    if forte and v < RAJADA_ALERTA_KMH:
        b.append(batida(forte[0].replace('Vento forte', 'Vento'), 'gancho',
                        forte[0].replace('Vento forte', 'Vento').replace(' quilômetros por hora', ' km/h'),
                        numero=f'{v:g} km/h', tema='vento',
                        sub=('RAJADAS · ' if raj else 'VENTO · ') + quando.upper(), local=l['name'].upper()))
    elif forte:
        b.append(batida(forte[0], 'alerta', titulo='VENTO FORTE', detalhe=forte[1]))

    # 5) quadro: a voz só diz a faixa
    base = [c for c in cidades if c.get('regiao') != 'Região dos Lagos'] or cidades
    if not base:
        raise ValueError('quadro vazio')
    lo, hi = round(min(c['max'] for c in base)), round(max(c['max'] for c in base))
    fala = (f'Máxima de {hi} graus em toda a região.' if lo == hi else
            f'Máximas de {lo} a {hi} graus. Confira sua região no quadro.')
    # MG: manter o quadro durante a leitura de cada cidade, na ordem da tela.
    # A faixa geral sozinha fazia as oito linhas desaparecerem em poucos segundos.
    if _estado is not None and _estado.regiao_id() == 'estado_mg':
        fala = 'Confira as temperaturas por cidade. ' + ' '.join(
            f"{c['nome']}: mínima de {round(c['min'])} e máxima de {round(c['max'])} graus."
            for c in cidades
        )
    b.append(batida(fala, 'resumo', cidades=cidades,
                    titulo=('AMANHÃ' if amanha else 'HOJE') + ' NA REGIÃO'))

    # 7) CTA curto
    b.append(batida(FALA_FINAL, 'cta',
                    chamada=CHAMADA_FINAL,
                    sub='Previsão todo dia às 6h e às 18h'))
    return b


# ------------------------------------------------------------- entrada ---
# `chove_onde` é a pauta que quase sempre vence de manhã: sem ela aqui o boletim
# útil não chegava ao Reel das 6h.
FORMATOS_BASE = {'chove_onde': False, 'rio_antes_de_sair': False, 'antes_de_sair': False,
                 'amanha_no_rio': True, 'amanha_no_estado': True}


def aplica(formato) -> bool:
    return ligado() and formato in FORMATOS_BASE


def cidades_padrao(snapshot, amanha):
    """As mesmas linhas do quadro que o repositório já monta, com a mesma assinatura."""
    import inspect
    from .cinco import cinco_regioes
    bloco = snapshot['forecast']['tomorrow' if amanha else 'today']
    params = inspect.signature(cinco_regioes).parameters
    kw = {}
    if 'data_publicacao' in params:
        kw['data_publicacao'] = snapshot['forecast']['today'].get('date')
    if 'data_previsao' in params:
        kw['data_previsao'] = bloco.get('date')
    if bloco.get('cobertura_integral_rs'):
        kw['minimo'] = 12
    return cinco_regioes(bloco.get('locations') or [], **kw)


def gerar(snapshot, formato):
    amanha = FORMATOS_BASE[formato]
    return batidas_util(snapshot, amanha, cidades_padrao(snapshot, amanha))


# ------------------------------------------------------------- legenda ---
def fonte_dos_dados(snapshot, amanha):
    bloco = snapshot['forecast']['tomorrow' if amanha else 'today']
    modelos = {m for l in bloco.get('locations', []) for m in (l.get('models') or {})}
    nomes = {'icon_seamless': 'ICON', 'ecmwf_ifs025': 'ECMWF', 'gfs_seamless': 'GFS'}
    om = sorted(nomes.get(m, m) for m in modelos if m != 'met_no')
    partes = []
    if om:
        partes.append('Open-Meteo (' + ', '.join(om) + ')')
    if 'met_no' in modelos or not partes:
        partes.append('MET Norway (met.no), CC BY 4.0')
    if any(l.get('inmet') for l in bloco.get('locations', [])):
        partes.append('INMET')
    return '📊 Dados: ' + ' e '.join(partes) + '. Não substitui alertas da Defesa Civil.'


def legenda_util(snapshot, batidas, amanha, assinatura='', hashtags=''):
    linhas = [batidas[0]['legenda'], '']
    for x in batidas[1:]:
        if x['tipo'] == 'gancho':
            linhas.append(('🌧️ ' if (x['dados'] or {}).get('tema') == 'chuva' else '🌡️ ') + x['legenda'])
        elif x['tipo'] == 'alerta':
            linhas.append('💨 ' + x['legenda'])
    res = next((x for x in batidas if x['tipo'] == 'resumo'), None)
    if res:
        linhas.append('')
        for c in res['dados']['cidades']:
            extra = f" · chuva {c['hora_chuva']}" if c.get('hora_chuva') else ''
            sens = f" · sensação {c['sensacao']}°" if c.get('sensacao') else ''
            linhas.append(f"📍 {c['nome']}: {c['min']:g}° a {c['max']:g}°{sens}{extra}")
    cta = next((x for x in batidas if x['tipo'] == 'cta'), None)
    if cta:
        linhas += ['', cta['legenda'] + ' 👇']
    linhas += ['', fonte_dos_dados(snapshot, amanha)]
    if assinatura:
        linhas += ['', assinatura]
    if hashtags:
        linhas += ['', hashtags]
    return '\n'.join(linhas)
