"""Quadro de cidades legível no celular, igual em toda a rede de previsão.

Letra e números maiores, cidade falada acesa até a próxima e nenhuma linha
atrás do apresentador. Troca só o quadro do `compor.py`: cenário, personagens,
abertura, legenda e cartões de cada estado continuam os do próprio canal.
Com mais de oito linhas (ou faixa regional), vale o quadro original.
"""
import math
import unicodedata

MAX_LINHAS = 8
ALTURA = 696          # do fim do título até logo acima da cabeça do apresentador


def _letras(s):
    plano = unicodedata.normalize("NFD", str(s).casefold())
    return "".join(c for c in plano if c.isalnum())


def horarios(cidades, palavras, batidas, fim):
    """Quando cada cidade é falada: lista de (início, fim) ou None.

    Casa o nome COMPLETO ("São Joaquim" não acende "São José"), os mais longos
    primeiro. A cidade fica acesa até a seguinte ser falada."""
    ditas = [w for w in palavras if w.get("b") in batidas]
    textos = [_letras(w["w"]) for w in ditas]
    livres = [True] * len(ditas)
    inicio = [None] * len(cidades)
    nomes = [[t for t in map(_letras, str(c.get("nome") or "").split()) if t] for c in cidades]
    for k in sorted(range(len(cidades)), key=lambda k: -len("".join(nomes[k]))):
        n = len(nomes[k])
        for i in range(len(ditas) - n + 1) if n else ():
            if textos[i:i + n] == nomes[k] and all(livres[i:i + n]):
                livres[i:i + n] = [False] * n
                inicio[k] = ditas[i]["s"]
                break
    ordem = sorted(t for t in inicio if t is not None)
    return [None if t is None else
            (t, next((x for x in ordem if x > t), max(t + 0.3, fim))) for t in inicio]


def numero(v, casas=0):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return None
    texto = f"{v:.{casas}f}".replace(".", ",")
    return texto[:-2] if texto.endswith(",0") else texto


def segunda_linha(c, esc):
    """Região e até dois complementos; dado ausente não aparece."""
    partes, tam = [], 0
    regiao = c.get("setor") or c.get("regiao")
    if regiao and regiao != c.get("nome"):
        partes.append(f'<i>{esc(str(regiao).upper())}</i>')
        tam += len(str(regiao))
    extras = []
    if numero(c.get("sensacao")):
        extras.append(("SENSAÇÃO", numero(c["sensacao"]) + "°"))
    if c.get("hora_chuva"):
        extras.append(("CHUVA", str(c["hora_chuva"]).upper()))
    elif numero(c.get("pico_chuva_h")) and (c.get("chuva_mm") or 0) >= 2:
        extras.append(("CHUVA", numero(c["pico_chuva_h"]) + "H"))
    elif numero(c.get("prob_chuva")):
        extras.append(("CHUVA", numero(c["prob_chuva"]) + "%"))
    if numero(c.get("umidade")):
        extras.append(("UMIDADE", numero(c["umidade"]) + "%"))
    vento = c.get("vento_kmh") if numero(c.get("vento_kmh")) else c.get("vento_medio_kmh")
    if numero(vento):
        extras.append(("VENTO", numero(vento) + " km/h"))
    for rotulo, valor in extras[:(1 if tam <= 24 else 0) if partes else 2]:   # região longa fica sozinha
        partes.append(f"{rotulo} <b>{esc(valor)}</b>")
        tam += len(rotulo) + len(valor) + 3
    return "".join(f"<span>{x}</span>" for x in partes), tam


def cena(ns, p, cena_, bat, original):
    dados = bat[cena_["batidas"][0]]["dados"]
    cidades = dados["cidades"]
    if not cidades or len(cidades) > MAX_LINHAS or any(c.get("faixa_regional") for c in cidades):
        return original(p, cena_, bat)
    esc, icone = ns["esc"], ns["icone_local"]
    falas = horarios(cidades, p.get("palavras") or [], set(cena_["batidas"]),
                     max(bat[i].get("fim", 0) for i in cena_["batidas"]))
    alto = min(150 if len(cidades) <= 4 else 118, ALTURA // len(cidades))
    com_mm = any(numero(c.get("chuva_mm")) for c in cidades)
    largura = 948 - 356 - 40 if com_mm else 948 - 2 * 124 - 40
    linhas = []
    for c, hora in zip(cidades, falas):
        extra, tam = segunda_linha(c, esc)
        nome = str(c["nome"])
        f_nome = min(alto * .5, (largura - alto * .5) / (.45 * max(1, len(nome))))
        f_extra = min(alto * .39, largura / (.43 * max(1, tam)))
        mm = ""
        if com_mm:
            v = numero(c.get("chuva_mm"), 1)
            mm = f'<span class="ql-mm">{v or "—"}{"<small>mm</small>" if v else ""}</span>'
        fala = f' data-ini="{hora[0]}" data-fim="{hora[1]}"' if hora else ""
        linhas.append(f'''
  <div class="qd-linha ql-linha"{fala}>
   <div class="ql-info"><div class="qd-cidade ql-cidade" data-nome="{esc(nome)}" style="font-size:{f_nome:.1f}px">{icone(c)} {esc(nome.upper())}</div>
   <div class="ql-extra" style="font-size:{f_extra:.1f}px">{extra}</div></div>
   <div class="ql-cels"><span class="ql-min">{numero(c.get("min")) or "—"}°</span><span class="ql-max">{numero(c.get("max")) or "—"}°</span>{mm}</div>
  </div>''')
    titulo = str(dados.get("titulo", "NA REGIÃO"))
    colunas = "<b>MÍN</b><b>MÁX</b>" + ("<b>CHUVA</b>" if com_mm else "")
    miolo = f'''{ns["paisagem"](p["ceu"], "qd" + cena_["id"])}
 <div class="qd-veu"></div>
 <div class="qd-topo ql-topo"><span class="ql-check">✓</span><span class="ql-titulo" style="font-size:{min(62, 1150 // max(1, len(titulo)))}px">{esc(titulo)}</span></div>
 <div class="ql-cols{" ql-tres" if com_mm else ""}">{colunas}</div>
 <div class="qd-painel ql-painel{" ql-tres" if com_mm else ""}" style="--h:{alto}px">{"".join(linhas)}
 </div>'''
    return ns["_scene"](cena_, p, ns["NAVY2"], miolo)


CSS = """
/* ---------- quadro legível (quadro_legivel.py) ---------- */
.qd-topo.ql-topo { position:absolute;top:240px;left:56px;right:auto;display:flex;align-items:center;justify-content:flex-start;gap:16px; }
.ql-check { display:flex;align-items:center;justify-content:center;width:58px;height:58px;border-radius:30px;background:#0e8a86;border:4px solid #10202e;font-size:36px;font-weight:900;color:#fff; }
.ql-titulo { font-family:"BarlowC",sans-serif;color:#fff;text-shadow:0 5px 0 #10202e;white-space:nowrap; }
.ql-cols { position:absolute;top:266px;right:66px;display:flex;font-family:"BarlowCB",sans-serif;font-size:34px;color:#FFD166;letter-spacing:1px; }
.ql-cols b { width:124px;text-align:center;font-weight:700; }
.ql-tres b:nth-child(1), .ql-tres .ql-min { width:100px !important; }
.ql-tres b:nth-child(2), .ql-tres .ql-max { width:118px !important; }
.ql-tres b:nth-child(3), .ql-tres .ql-mm { width:138px !important; }
.qd-painel.ql-painel { position:absolute;top:312px;left:40px;right:40px;bottom:auto;height:auto;padding:0;background:#0e1d2c;border:6px solid #10202e;border-radius:22px;box-shadow:0 8px 0 #10202e; }
.qd-linha.ql-linha { position:relative;display:flex;align-items:center;height:var(--h);padding:0 20px 0 26px;box-sizing:border-box;border:0;border-top:2px solid #22364a;border-radius:14px; }
.qd-linha.ql-linha:first-child { border-top-color:transparent; }
.ql-linha::before { content:"";position:absolute;left:4px;top:17%;width:8px;height:66%;background:#FFD166;border-radius:5px; }
.ql-info { flex:1;min-width:0; }
.ql-cidade { font-family:"BarlowC",sans-serif;line-height:1.04;color:#fff;white-space:nowrap; }
.ql-extra { display:flex;gap:22px;font-family:"BarlowCB",sans-serif;line-height:1.1;color:#c6d7e5;white-space:nowrap; }
.ql-extra i { font-style:normal;color:#FFD166; }
.ql-extra b { color:#fff;font-weight:700; }
.ql-cels { display:flex;align-items:baseline;font-family:"BarlowC",sans-serif;line-height:1; }
.ql-cels span { width:124px;text-align:center;white-space:nowrap; }
.ql-min { color:#9fd8ff;font-size:min(64px, calc(var(--h)*.52)); }
.ql-max { color:#FFD166;font-size:min(84px, calc(var(--h)*.7)); }
.ql-mm { color:#8ccfff;font-size:min(54px, calc(var(--h)*.43)); }
.ql-mm small { font-size:.5em;margin-left:3px; }
.qd-linha.ql-falada { background:#FFD166;border-color:#FFD166;z-index:2; }
.ql-falada::before { background:#d63a2f; }
.ql-falada .ql-cidade, .ql-falada .ql-extra, .ql-falada .ql-extra i, .ql-falada .ql-extra b, .ql-falada .ql-cels span { color:#10202e; }
"""

JS = """
  // Quadro legível: cidade falada acesa até a próxima (horários prontos do Python).
  D.cenas.forEach(function (c) {
    var painel = q(c.id, ".ql-painel");
    if (!painel) return;
    // As linhas terminam acima da cabeça: o apresentador pode ficar na tela.
    tl.set("#ap-wrap", { autoAlpha: 1 }, c.ini);
    qa(c.id, ".ql-linha[data-ini]").forEach(function (ln) {
      var t0 = parseFloat(ln.getAttribute("data-ini")), t1 = parseFloat(ln.getAttribute("data-fim"));
      tl.set(ln, { attr: { "class": "qd-linha ql-linha ql-falada" } }, t0);
      tl.set(ln, { attr: { "class": "qd-linha ql-linha" } }, t1);
      tl.fromTo(ln, { scale: 1 }, { scale: 1.03, duration: 0.18, ease: "back.out(3)", immediateRender: false }, Math.max(t0, c.ini + 0.9));
      tl.to(ln, { scale: 1, duration: 0.12 }, Math.max(c.ini + 1.1, t1 - 0.12));
    });
  });
"""


def instalar(ns):
    """Chamado no fim do compor.py com globals()."""
    original, compor = ns["FAB"]["quadro"], ns["compor"]
    ns["FAB"]["quadro"] = lambda p, c, bat: cena(ns, p, c, bat, original)

    def compor_legivel(p):
        pagina = compor(p)
        if "ql-painel" not in pagina:
            return pagina
        fim = 'window.__timelines["main"] = tl;'
        if "</style>" not in pagina or fim not in pagina:
            raise ValueError("compor.py mudou: quadro legível sem ponto de encaixe")
        pagina = pagina.replace("</style>", CSS + "</style>", 1)
        # O brilho antigo da linha brigaria com o destaque novo; o gesto do braço fica.
        pagina = pagina.replace('qa(id, ".qd-cidade").forEach', 'qa(id, ".qd-cidade:not(.ql-cidade)").forEach')
        pagina = pagina.replace('qa(id, ".qd-linha[data-ini]").forEach', 'qa(id, ".qd-linha[data-ini]:not(.ql-linha)").forEach')
        pagina = pagina.replace('var linhas = qa(id, ".qd-linha");', 'var linhas = qa(id, ".qd-linha:not(.ql-linha)");')
        pagina = pagina.replace('tl.fromTo(lins[a.k]', 'if (!lins[a.k].classList.contains("ql-linha")) tl.fromTo(lins[a.k]')
        return pagina.replace(fim, JS + "  " + fim, 1)
    ns["compor"] = compor_legivel
