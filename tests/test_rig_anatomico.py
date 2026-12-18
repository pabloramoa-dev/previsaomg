# -*- coding: utf-8 -*-
"""Regressão: braços de Bia e Bira nunca passam atrás do pescoço nem
atravessam a cabeça ou o tronco (padrão da rede, 17/12/2026).

1. Estáticos (sempre rodam): a proteção é injetada no HTML, o gesto de dado
   do braço dobrado não usa mais o -128° do braço reto e o braço esquerdo
   gesticula para fora do corpo.
2. Navegador (rodam quando há Chrome + video/node_modules): monta o HTML real
   dos pacotes de Bia e Bira (inclusive um pacote "estressado" com todos os
   gestos no máximo) e audita TODOS os quadros a 30 fps — penetração na
   cabeça/pescoço/tronco, limite articular e velocidade angular.
   Controle negativo: sem a proteção e com o -128° antigo, a auditoria
   TEM de reprovar (prova que o teste enxerga o defeito).
"""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
HF = RAIZ / 'hyperframes'
VIDEO = RAIZ / 'video'
FIX = Path(__file__).resolve().parent / 'fixtures' / 'anatomia'
for _p in (str(RAIZ), str(HF)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

compor_mod = pytest.importorskip('compor')
import rig_anatomico  # noqa: E402

PERSONAGENS = sorted(p.stem.split('_', 1)[1] for p in FIX.glob('pacote_*.json'))


def _pacote(nome):
    return json.loads((FIX / f'pacote_{nome}.json').read_text(encoding='utf-8'))


def _estressado(p):
    """Todos os gestos no máximo e todas as cenas de dado: pior caso."""
    p = copy.deepcopy(p)
    for d in p.get('direcao') or []:
        d['gesto'] = 'alertar'
        d['energia'] = 1.6
    return p


def _html(p):
    return compor_mod.compor(p)


# ------------------------------------------------------------- estáticos ---
@pytest.mark.parametrize('nome', PERSONAGENS)
def test_protecao_injetada(nome):
    h = _html(_pacote(nome))
    assert rig_anatomico.presente(h)
    assert h.index('gsap.min.js') < h.index(rig_anatomico.MARCA) < h.index('gsap.timeline')


def test_braco_dobrado_nao_usa_angulo_do_braco_reto():
    src = (HF / 'compor.py').read_text(encoding='utf-8')
    dobrado = 'Q430 474' in src or 'ap-segmentoD' in src
    if dobrado:
        assert not re.search(r'#ap-bracoD"[^\n]*rotation:\s*-1[0-4]\d', src), \
            'braço dobrado girando ~-128°: a mão passa atrás do pescoço'


def test_braco_esquerdo_gesticula_para_fora():
    src = (HF / 'compor.py').read_text(encoding='utf-8')
    if 'graus[d.gesto]' in src:
        assert 'Math.abs(graus[d.gesto]' in src
    if 'angulos[dr.gesto]' in src:
        assert 'Math.abs(angulos[dr.gesto]' in src


def test_js_da_protecao_e_deterministico():
    js = (HF / 'rig_anatomico.js').read_text(encoding='utf-8')
    assert 'Math.random' not in js and 'Date.now' not in js and 'fetch(' not in js


# ------------------------------------------------------------- navegador ---
def _chrome():
    if os.environ.get('HYPERFRAMES_BROWSER_PATH'):
        return os.environ['HYPERFRAMES_BROWSER_PATH']
    cli = VIDEO / 'node_modules/hyperframes/bin/hyperframes.mjs'
    if not cli.is_file() or not shutil.which('node'):
        return None
    try:
        out = subprocess.run(['node', str(cli), 'browser', 'path'], capture_output=True, text=True, timeout=60)
        cam = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else ''
        return cam if cam and Path(cam).exists() else None
    except Exception:
        return None


CHROME = _chrome()
GSAP = VIDEO / 'node_modules/gsap/dist/gsap.min.js'
navegador = pytest.mark.skipif(not (CHROME and GSAP.is_file() and (VIDEO / 'node_modules/puppeteer-core').exists()),
                               reason='sem Chrome/node_modules (roda no CI de validação)')


def _auditar(tmp_path, html):
    (tmp_path / 'assets/vendor').mkdir(parents=True, exist_ok=True)
    shutil.copy(GSAP, tmp_path / 'assets/vendor/gsap.min.js')
    (tmp_path / 'index.html').write_text(html, encoding='utf-8')
    env = dict(os.environ, HYPERFRAMES_BROWSER_PATH=CHROME)
    env.pop('PREVISAO_ANATOMIA_ESTRITA', None)
    subprocess.run(['node', str(VIDEO / 'validate-anatomy.mjs'), str(tmp_path)], check=True, env=env, timeout=300)
    return json.loads((tmp_path / 'anatomy-check.json').read_text(encoding='utf-8'))


@navegador
@pytest.mark.parametrize('estresse', [False, True])
@pytest.mark.parametrize('nome', PERSONAGENS)
def test_nenhum_quadro_com_braco_atras_do_pescoco(tmp_path, nome, estresse):
    p = _pacote(nome)
    if estresse:
        p = _estressado(p)
    r = _auditar(tmp_path, _html(p))
    assert r.get('bracos'), r
    assert not r['erros'], r['erros'][:5]
    for b in r['bracos'].values():
        assert b['maxVelGrausQuadro'] <= 30


_PIOR_GESTO = r"""
  (function () {
    // Gesto "sabotado": gira o braço direito até o ângulo que MAIS invade
    // cabeça/pescoço neste rig (o defeito de 17/12/2026, generalizado).
    var b = document.getElementById("ap-bracoD") || Array.prototype.filter.call(document.querySelectorAll('[id*="braco"]'), function (e) { return !/(E|esq)$/i.test(e.id); })[0];
    var oo = RigAnatomico.origem(b), o = oo[0] + " " + oo[1];
    var pior = 0, ang = 0;
    for (var a = -180; a <= 180; a += 2) { var p = RigAnatomico.penetracao(b, a, 0); if (p > pior) { pior = p; ang = a; } }
    tl.to(b, { rotation: ang, svgOrigin: o, duration: 0.3, ease: "power1.inOut" }, 1.0);
    tl.to(b, { rotation: 0, svgOrigin: o, duration: 0.3, ease: "power1.inOut" }, 2.2);
  })();
"""


def _sabotar(h, desligar):
    h2, n = re.subn(r'(\n\s*window\.__timelines\[[^\]]+\]\s*=\s*tl;)', lambda m: _PIOR_GESTO + m.group(1), h, count=1)
    assert n, 'timeline principal não encontrada'
    if desligar:
        h2 = h2.replace(f'<script {rig_anatomico.MARCA}>', '<script>window.__rigAnatomicoDesligado=true;</script>'
                        f'<script {rig_anatomico.MARCA}>', 1)
    return h2


@navegador
def test_controle_negativo_auditoria_enxerga_o_defeito(tmp_path):
    r = _auditar(tmp_path, _sabotar(_html(_pacote(PERSONAGENS[0])), desligar=True))
    assert r['erros'], 'a auditoria deveria reprovar o braço atrás do pescoço'


@navegador
def test_protecao_segura_o_defeito_mesmo_se_voltar(tmp_path):
    r = _auditar(tmp_path, _sabotar(_html(_pacote(PERSONAGENS[0])), desligar=False))
    assert not [e for e in r['erros'] if e.get('problema') != 'movimento_brusco'], r['erros'][:5]


def test_comunicado_em_dupla_continua_encaixando_no_compor():
    """O comunicado em dupla injeta código no HTML do compor por trechos
    fixos; a correção dos braços não pode quebrar esses pontos de encaixe."""
    duplas = [HF / n for n in ('comunicado_dupla.py', 'gerar_dupla.py') if (HF / n).exists()]
    if not duplas:
        pytest.skip('sem comunicado em dupla')
    h = _html(_pacote(PERSONAGENS[0]))
    for dupla in duplas:
        _encaixes(dupla, h)


def _encaixes(dupla, h):
    src = dupla.read_text(encoding='utf-8')
    for literal in re.findall(r"\(\s*'((?:[^'\\]|\\.)*)',\s*\n", src[src.find('trocas = ['):src.find('for antes, depois in trocas')]):
        antes = literal.encode('utf-8').decode('unicode_escape').encode('latin-1').decode('utf-8')
        assert antes in h, f'ponto de encaixe do comunicado em dupla sumiu: {antes[:50]!r}'


def test_protecao_nao_dispara_o_lint_do_hyperframes():
    """O lint do HyperFrames reprova qualquer <script> com o texto da criação
    de timeline sem registro em window.__timelines (e o render de produção
    roda o lint antes). A proteção não pode conter esse texto."""
    js = (HF / 'rig_anatomico.js').read_text(encoding='utf-8')
    assert 'gsap.' + 'timeline' not in js
