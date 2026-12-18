# -*- coding: utf-8 -*-
"""
rig_anatomico.py — proteção anatômica padronizada da rede de previsão.

Injeta o rig_anatomico.js (mesma pasta) em todo HTML que usa GSAP, logo depois
do gsap.min.js. A partir daí, todo giro de braço (#*-braco*) e de dedo
(#*-dedo*) passa por limites articulares e por um teste de colisão contra a
cabeça, o pescoço, o cabelo e o tronco — em todos os quadros, inclusive nos
intermediários das transições.

Uso:
    import rig_anatomico
    html = rig_anatomico.injetar(html)        # depois de montar o HTML
    # ou, dentro de um template f-string:
    f'<script src="assets/vendor/gsap.min.js"></script>{rig_anatomico.script()}'

Padrão da rede (17/12/2026). Mesma cópia em todos os repositórios de previsão.
"""
from pathlib import Path

_JS = Path(__file__).with_name('rig_anatomico.js')
MARCA = 'data-rig-anatomico="1"'
_GSAP = '<script src="assets/vendor/gsap.min.js"></script>'


def codigo():
    return _JS.read_text(encoding='utf-8')


def script():
    """Tag <script> com a proteção (inline: não depende de copiar arquivos)."""
    return f'\n<script {MARCA}>\n{codigo()}\n</script>'


def injetar(html):
    """Coloca a proteção logo depois do GSAP. Idempotente."""
    if MARCA in html:
        return html
    i = html.find('gsap.min.js')
    if i < 0:
        raise RuntimeError('rig_anatomico: HTML sem gsap.min.js — proteção não aplicada')
    fim = html.find('</script>', i)
    if fim < 0:
        raise RuntimeError('rig_anatomico: tag do GSAP sem </script>')
    fim += len('</script>')
    return html[:fim] + script() + html[fim:]


def presente(html):
    return MARCA in html
