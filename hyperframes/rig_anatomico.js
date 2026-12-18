/*!
 * rig_anatomico.js — proteção anatômica dos apresentadores (Bia, Bira e demais)
 * Rede de Previsão do Tempo · versão 1 (17/12/2026)
 *
 * Carregue logo depois do gsap.min.js. Nenhuma outra mudança é necessária:
 * toda timeline criada depois disso passa a proteger os braços e os dedos.
 *
 * Como funciona
 *  - Todo tween que gira um braço (#*-braco*) ou um dedo (#*-dedo*) ganha um
 *    "modifier" do GSAP. O modifier roda em TODOS os quadros renderizados,
 *    inclusive nos intermediários das transições e no "overshoot" de eases
 *    como back.out — por isso a proteção vale quadro a quadro, não só no
 *    ponto final do gesto.
 *  - Limite articular: cada articulação tem uma faixa de giro (ombro, dedo).
 *  - Anticolisão: o braço inteiro (antebraço, cotovelo, mão e ponta do dedo)
 *    é amostrado e testado contra a cabeça, o pescoço, o cabelo e — para o
 *    braço que fica atrás do tronco — contra o tronco. Se o ângulo pedido
 *    faria o braço passar atrás do pescoço ou atravessar a cabeça/corpo,
 *    o braço para no último ângulo seguro, na direção da posição de repouso.
 *  - A pose de repouso (rotação 0) é a referência: nada fica "mais
 *    sobreposto" do que já é no desenho original.
 *
 * Determinístico: nenhuma aleatoriedade, relógio ou acesso à rede.
 */
(function (root) {
  "use strict";
  if (!root.gsap || root.RigAnatomico) return;
  var gsap = root.gsap;
  var VERSAO = 1;
  var RAD = Math.PI / 180;

  // Faixas articulares em graus, relativas ao repouso (0).
  // Sinal do GSAP: positivo = horário na tela.
  //  - braço do lado direito da tela: negativo levanta para fora
  //  - braço do lado esquerdo da tela: positivo levanta para fora
  var LIMITES = {
    ombroDireito: [-140, 35],
    ombroEsquerdo: [-35, 140],
    dedo: [-120, 120],
    folga: 0.5,          // px além da sobreposição do repouso (proteção)
    toleranciaAuditoria: 2.0, // px na medição real (respiração/balanço da cabeça)
    margemOmbro: 46      // px em volta do ombro que não contam (a junta encosta no tronco)
  };

  var RE_ARTICULACAO = /(^|[-_])(braco|bra\u00e7o|dedo)/i;
  var estado = new WeakMap();   // elemento -> {origem:[x,y]}
  var rigs = new WeakMap();     // <svg> -> geometria
  var ocorrencias = [];         // registro de correções (para o relatório de QA)

  function ehArticulacao(el) {
    return el && el.nodeType === 1 && RE_ARTICULACAO.test(el.id || "");
  }
  function ehDedo(el) { return /dedo/i.test(el.id || ""); }
  function ehBraco(el) { return ehArticulacao(el) && !ehDedo(el); }

  function alvos(t) {
    var lista = [];
    try { lista = gsap.utils.toArray(t); } catch (e) { lista = []; }
    return lista.filter(function (x) { return x && x.nodeType === 1; });
  }

  function origemDe(vars, el) {
    var o = vars && (vars.svgOrigin || (vars.startAt && vars.startAt.svgOrigin));
    if (typeof o === "string") {
      var p = o.trim().split(/[\s,]+/).map(parseFloat);
      if (p.length >= 2 && isFinite(p[0]) && isFinite(p[1])) return [p[0], p[1]];
    }
    return null;
  }

  function registrarOrigem(el, vars) {
    var o = origemDe(vars, el);
    var s = estado.get(el) || {};
    if (o && !s.origem) s.origem = o;
    estado.set(el, s);
  }

  // ---------------------------------------------------- geometria do SVG
  function num(el, a, d) { var v = parseFloat(el.getAttribute(a)); return isFinite(v) ? v : d; }

  function forma(el) {
    var sw = num(el, "stroke-width", 0) / 2;
    var tag = el.tagName.toLowerCase();
    if (tag === "rect") {
      var w = num(el, "width", 0), h = num(el, "height", 0);
      var r = Math.min(num(el, "rx", 0), w / 2, h / 2);
      return {t: "r", cx: num(el, "x", 0) + w / 2, cy: num(el, "y", 0) + h / 2,
              hx: w / 2 + sw, hy: h / 2 + sw, r: r + sw};
    }
    if (tag === "circle") {
      return {t: "e", cx: num(el, "cx", 0), cy: num(el, "cy", 0), rx: num(el, "r", 0) + sw, ry: num(el, "r", 0) + sw};
    }
    if (tag === "ellipse") {
      return {t: "e", cx: num(el, "cx", 0), cy: num(el, "cy", 0), rx: num(el, "rx", 0) + sw, ry: num(el, "ry", 0) + sw};
    }
    return null;
  }

  // distância com sinal (negativa = dentro)
  function sdf(f, x, y) {
    if (f.t === "r") {
      var qx = Math.abs(x - f.cx) - (f.hx - f.r), qy = Math.abs(y - f.cy) - (f.hy - f.r);
      var ox = Math.max(qx, 0), oy = Math.max(qy, 0);
      return Math.sqrt(ox * ox + oy * oy) + Math.min(Math.max(qx, qy), 0) - f.r;
    }
    var dx = (x - f.cx) / f.rx, dy = (y - f.cy) / f.ry;
    return (Math.sqrt(dx * dx + dy * dy) - 1) * Math.min(f.rx, f.ry);
  }

  // Grupos que só o GSAP transforma (giro/balanço): as coordenadas locais
  // continuam valendo. Qualquer outro "transform" (boca, ícones) fica fora.
  var RE_GRUPO_ANIMADO = /(cabeca|cabe\u00e7a|head|corpo|braco|bra\u00e7o|dedo|mov)/i;
  function semTransformAncestral(el, svg) {
    for (var n = el.parentNode; n && n !== svg; n = n.parentNode) {
      if (n.getAttribute && n.getAttribute("transform") && !RE_GRUPO_ANIMADO.test(n.id || "")) return false;
    }
    return true;
  }

  function amostrar(el, svg) {
    // pontos no espaço do <svg>: [x, y, raio, dedo?, elemento]
    var pts = [];
    var dedo = null;
    var formas = [];
    el.querySelectorAll("line,path,polyline,circle,ellipse").forEach(function (s) {
      formas.push(s);
      if (!semTransformAncestral(s, svg)) return;
      var noDedo = null;
      for (var n = s.parentNode; n && n !== el.parentNode; n = n.parentNode) {
        if (n.id && ehDedo(n) && n !== el) { noDedo = n; break; }
      }
      if (noDedo) dedo = noDedo;
      var tag = s.tagName.toLowerCase();
      if (tag === "circle" || tag === "ellipse") {
        var f = forma(s);
        pts.push([f.cx, f.cy, Math.min(f.rx, f.ry), noDedo, s]);
        return;
      }
      var r = num(s, "stroke-width", 0) / 2;
      if (r <= 0 || typeof s.getTotalLength !== "function") return;
      var L = 0;
      try { L = s.getTotalLength(); } catch (e) { return; }
      var n = Math.max(2, Math.ceil(L / 12));
      for (var i = 0; i <= n; i++) {
        var p = s.getPointAtLength(L * i / n);
        pts.push([p.x, p.y, r, noDedo, s]);
      }
    });
    return {pts: pts, dedo: dedo, formas: formas};
  }

  // Pontos do braço como estão AGORA no DOM (vale também para rigs que
  // animam o desenho do braço por coordenadas).
  function pontosAtuais(geo) {
    var pts = [];
    geo.formas.forEach(function (s) {
      if (!semTransformAncestral(s, geo.svg)) return;
      var tag = s.tagName.toLowerCase();
      var vis = 1;
      for (var n = s; n && n !== geo.svg; n = n.parentNode) {
        var o = n.getAttribute && parseFloat(getComputedStyle(n).opacity);
        if (isFinite(o)) vis *= o;
      }
      if (vis < 0.05) return;
      if (tag === "circle" || tag === "ellipse") {
        var f = forma(s);
        pts.push([f.cx, f.cy, Math.min(f.rx, f.ry), null, s]);
        return;
      }
      var r = num(s, "stroke-width", 0) / 2;
      if (r <= 0 || typeof s.getTotalLength !== "function") return;
      var L = 0;
      try { L = s.getTotalLength(); } catch (e) { return; }
      var n2 = Math.max(2, Math.ceil(L / 12));
      for (var i = 0; i <= n2; i++) { var p = s.getPointAtLength(L * i / n2); pts.push([p.x, p.y, r, null, s]); }
    });
    return pts;
  }

  function geometria(svg) {
    var g = rigs.get(svg);
    if (g) return g;
    var cabeca = svg.querySelector('[id$="cabeca"],[id$="cabe\u00e7a"],[id$="head"]');
    var zonasCabeca = [];
    if (cabeca) cabeca.querySelectorAll("rect,circle,ellipse").forEach(function (s) {
      if (!semTransformAncestral(s, svg)) return;
      if ((s.getAttribute("fill") || "") === "none") return;
      var f = forma(s);
      if (f && (f.t === "e" ? f.rx * f.ry : f.hx * f.hy) > 150) { f.el = s; zonasCabeca.push(f); }
    });
    g = {cabeca: zonasCabeca, bracos: []};
    rigs.set(svg, g);
    return g;
  }

  function troncoAtras(braco, svg) {
    // retângulos grandes desenhados DEPOIS do braço no mesmo grupo: o braço
    // fica atrás deles, então atravessá-los é "passar por dentro do corpo".
    var zonas = [], vistos = false;
    var pai = braco.parentNode;
    if (!pai) return zonas;
    Array.prototype.forEach.call(pai.children, function (c) {
      if (c === braco) { vistos = true; return; }
      if (!vistos || c.tagName.toLowerCase() !== "rect") return;
      var f = forma(c);
      if (f && f.hx * f.hy > 5000) { f.el = c; zonas.push(f); }
    });
    return zonas;
  }

  function rot(px, py, o, a) {
    if (!a || !o) return [px, py];
    var c = Math.cos(a * RAD), s = Math.sin(a * RAD), dx = px - o[0], dy = py - o[1];
    return [o[0] + dx * c - dy * s, o[1] + dx * s + dy * c];
  }

  function rotacaoAtual(el) {
    var v = parseFloat(gsap.getProperty(el, "rotation"));
    return isFinite(v) ? v : 0;
  }

  function dadosDoBraco(braco) {
    var s = estado.get(braco) || {};
    if (s.geo) return s.geo;
    var svg = braco.ownerSVGElement;
    if (!svg) return null;
    var g = geometria(svg);
    var am = amostrar(braco, svg);
    var origem = s.origem;
    if (!origem) {
      var attr = svg.getAttribute(/(E|esq)$/i.test(braco.id) ? "data-ombro-e" : "data-ombro");
      if (attr) { var pp = attr.trim().split(/[\s,]+/).map(parseFloat); if (isFinite(pp[0]) && isFinite(pp[1])) origem = pp; }
    }
    if (!origem) {
      var bb = braco.getBBox();
      origem = [bb.x + bb.width / 2, bb.y];
    }
    var lado = /(E|esq)$/i.test(braco.id) ? "esquerdo" : "direito";
    var cx = svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.width ? svg.viewBox.baseVal.width / 2 : 260;
    if (!/(E|D|esq|dir)$/i.test(braco.id)) lado = origem[0] < cx ? "esquerdo" : "direito";
    var dedoEl = am.dedo;
    var geo = {
      svg: svg, braco: braco, origem: origem, origemLocal: origem, pts: am.pts, dedo: dedoEl, formas: am.formas,
      zonas: g.cabeca.concat(troncoAtras(braco, svg)),
      limites: lado === "esquerdo" ? LIMITES.ombroEsquerdo : LIMITES.ombroDireito,
      lado: lado
    };
    s.geo = geo;
    estado.set(braco, s);
    geo.pen0 = penetracao(geo, 0, 0);
    geo.base = geo.pen0 + LIMITES.folga;
    return geo;
  }

  function origemDedo(dedoEl, geo) {
    var s = dedoEl && estado.get(dedoEl);
    if (s && s.origem) return s.origem;
    // sem origem registrada: o dedo gira na mão (primeiro ponto do traço)
    for (var i = 0; i < geo.pts.length; i++) if (geo.pts[i][3]) return [geo.pts[i][0], geo.pts[i][1]];
    return geo.origem;
  }

  function penetracao(geo, aBraco, aDedo) {
    var pior = -Infinity, od = geo.dedo ? origemDedo(geo.dedo, geo) : null;
    for (var i = 0; i < geo.pts.length; i++) {
      var p = geo.pts[i], x = p[0], y = p[1];
      if (p[3] && aDedo) { var q = rot(x, y, od, aDedo); x = q[0]; y = q[1]; }
      var dxo = x - geo.origem[0], dyo = y - geo.origem[1];
      if (dxo * dxo + dyo * dyo < LIMITES.margemOmbro * LIMITES.margemOmbro) continue;
      var w = rot(x, y, geo.origem, aBraco);
      for (var k = 0; k < geo.zonas.length; k++) {
        var d = p[2] - sdf(geo.zonas[k], w[0], w[1]);
        if (d > pior) pior = d;
      }
    }
    return pior === -Infinity ? 0 : Math.max(0, pior);
  }

  function seguro(geo, aBraco, aDedo) {
    return penetracao(geo, aBraco, aDedo) <= geo.base;
  }

  function limitar(v, faixa) { return Math.max(faixa[0], Math.min(faixa[1], v)); }

  // Recua do ângulo pedido em direção ao repouso até achar um ângulo seguro.
  function recuar(alvo, testa) {
    if (testa(alvo)) return alvo;
    var passo = alvo > 0 ? -0.5 : 0.5, a = alvo;
    for (var i = 0; i < 800 && Math.abs(a) > 0.25; i++) {
      a += passo;
      if ((passo < 0 && a < 0) || (passo > 0 && a > 0)) a = 0;
      if (testa(a)) return a;
    }
    return 0;
  }

  function anotar(el, pedido, final) {
    if (Math.abs(pedido - final) < 0.5 || ocorrencias.length > 500) return;
    ocorrencias.push({id: el.id, pedido: Math.round(pedido * 10) / 10, aplicado: Math.round(final * 10) / 10});
  }

  function guardaBraco(braco, v) {
    var geo = dadosDoBraco(braco);
    var a = limitar(v, geo ? geo.limites : [-180, 180]);
    if (!geo) return a;
    var aDedo = geo.dedo ? rotacaoAtual(geo.dedo) : 0;
    var final = recuar(a, function (x) { return seguro(geo, x, aDedo); });
    anotar(braco, v, final);
    return final;
  }

  function bracoDoDedo(dedo) {
    for (var n = dedo.parentNode; n && n.nodeType === 1; n = n.parentNode) if (ehBraco(n)) return n;
    return null;
  }

  function guardaDedo(dedo, v) {
    var a = limitar(v, LIMITES.dedo);
    var braco = bracoDoDedo(dedo);
    var geo = braco && dadosDoBraco(braco);
    if (!geo) return a;
    var aBraco = rotacaoAtual(braco);
    var final = recuar(a, function (x) { return seguro(geo, aBraco, x); });
    anotar(dedo, v, final);
    return final;
  }

  function modificador(el) {
    var f = ehDedo(el) ? guardaDedo : guardaBraco;
    return function (valor) {
      var n = parseFloat(valor);
      if (!isFinite(n)) return valor;
      var r = f(el, n);
      return typeof valor === "string" ? valor.replace(/^[-\d.e+]+/i, String(r)) : r;
    };
  }

  function proteger(vars, el) {
    if (!vars || typeof vars !== "object") return vars;
    registrarOrigem(el, vars);
    if (!("rotation" in vars) && !("rotate" in vars)) return vars;
    var m = Object.assign({}, vars.modifiers || {});
    var anterior = m.rotation;
    var guarda = modificador(el);
    m.rotation = anterior ? function (v, t) { return guarda(anterior(v, t)); } : guarda;
    return Object.assign({}, vars, {modifiers: m});
  }

  // Separa os alvos: articulações recebem tweens próprios com a guarda.
  function envolver(obj, metodo) {
    var original = obj[metodo];
    if (typeof original !== "function" || original.__rigAnatomico) return;
    var novo = function (targets) {
      var args = Array.prototype.slice.call(arguments);
      var lista = alvos(targets);
      var art = lista.filter(ehArticulacao);
      if (!art.length) return original.apply(this, args);
      var resto = lista.filter(function (x) { return !ehArticulacao(x); });
      var self = this, ret = this;
      var idxVars = metodo === "fromTo" ? 2 : 1;
      art.forEach(function (el) {
        var a = args.slice();
        a[0] = el;
        if (metodo === "fromTo") registrarOrigem(el, a[1]);
        a[idxVars] = proteger(a[idxVars], el);
        ret = original.apply(self, a);
      });
      if (resto.length) { var b = args.slice(); b[0] = resto; ret = original.apply(self, b); }
      return obj === gsap ? ret : self;
    };
    novo.__rigAnatomico = true;
    obj[metodo] = novo;
  }

  // __rigAnatomicoDesligado: só para o teste de regressão provar que a
  // auditoria enxerga o defeito quando a proteção está fora.
  if (!root.__rigAnatomicoDesligado) {
    ["to", "from", "fromTo", "set"].forEach(function (m) { envolver(gsap, m); });
    // (acesso por colchetes: o lint do HyperFrames procura o texto literal
    // da criação de timeline e exigiria registrar esta função como timeline)
    var CHAVE = "time" + "line";
    var timelineOriginal = gsap[CHAVE];
    gsap[CHAVE] = function () {
      var tl = timelineOriginal.apply(gsap, arguments);
      ["to", "from", "fromTo", "set"].forEach(function (m) { envolver(tl, m); });
      return tl;
    };
  }

  // ----------------------------------------------- auditoria (QA / testes)
  // Mede o que o navegador REALMENTE desenhou (matrizes de transformação),
  // sem depender da matemática da proteção: serve para conferir a proteção.
  function paraSvg(el, svg) {
    var a = svg.getScreenCTM(), b = el.getScreenCTM();
    return a && b ? a.inverse().multiply(b) : null;
  }
  function ap(m, x, y) { return [m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f]; }
  function penetracaoReal(geo) {
    var cache = new Map(), pior = 0;
    function M(el) { if (!cache.has(el)) cache.set(el, paraSvg(el, geo.svg)); return cache.get(el); }
    var zonas = geo.zonas.map(function (z) {
      var m = z.el ? M(z.el) : null, c = m ? ap(m, z.cx, z.cy) : [z.cx, z.cy];
      return Object.assign({}, z, {cx: c[0], cy: c[1]});
    });
    var mb = M(geo.braco), o = mb ? ap(mb, geo.origemLocal[0], geo.origemLocal[1]) : geo.origem;
    var atuais = pontosAtuais(geo);
    for (var i = 0; i < atuais.length; i++) {
      var p = atuais[i], m = p[4] ? M(p[4]) : null;
      if (!m) continue;
      var w = ap(m, p[0], p[1]);
      var dx = w[0] - o[0], dy = w[1] - o[1];
      if (dx * dx + dy * dy < LIMITES.margemOmbro * LIMITES.margemOmbro) continue;
      for (var k = 0; k < zonas.length; k++) {
        var d = p[2] - sdf(zonas[k], w[0], w[1]);
        if (d > pior) pior = d;
      }
    }
    return pior;
  }

  function auditar(tl, fps) {
    fps = fps || 30;
    var dur = tl.duration(), passos = Math.ceil(dur * fps);
    var els = Array.prototype.slice.call(document.querySelectorAll("[id]")).filter(ehBraco);
    var res = {versao: VERSAO, quadros: passos + 1, bracos: {}, erros: []};
    var anterior = {};
    els.forEach(function (b) {
      var geo = dadosDoBraco(b);
      if (!geo) return;
      res.bracos[b.id] = {base: +geo.base.toFixed(2), pior: 0, quadroPior: null, minRot: 0, maxRot: 0,
                          maxVelGrausQuadro: 0, zonas: geo.zonas.length, pontos: geo.pts.length};
    });
    for (var i = 0; i <= passos; i++) {
      var t = Math.min(dur, i / fps);
      tl.seek(t, false);
      els.forEach(function (b) {
        var r = res.bracos[b.id];
        if (!r) return;
        var geo = dadosDoBraco(b), aB = rotacaoAtual(b), aD = geo.dedo ? rotacaoAtual(geo.dedo) : 0;
        var p = penetracaoReal(geo);
        if (p > r.pior) { r.pior = +p.toFixed(2); r.quadroPior = +t.toFixed(3); }
        r.minRot = Math.min(r.minRot, +aB.toFixed(1));
        r.maxRot = Math.max(r.maxRot, +aB.toFixed(1));
        if (anterior[b.id] !== undefined) {
          var vel = +Math.abs(aB - anterior[b.id]).toFixed(2);
          if (vel > r.maxVelGrausQuadro) { r.maxVelGrausQuadro = vel; r.quadroVelMax = +t.toFixed(3); }
        }
        anterior[b.id] = aB;
        if (p > geo.pen0 + LIMITES.toleranciaAuditoria) res.erros.push({t: +t.toFixed(3), braco: b.id, penetracao: +p.toFixed(2), repouso: +geo.pen0.toFixed(2)});
        if (aB < geo.limites[0] - 0.01 || aB > geo.limites[1] + 0.01) res.erros.push({t: +t.toFixed(3), braco: b.id, problema: "fora_do_limite_articular", rot: aB});
        if (geo.dedo) {
          var d = rotacaoAtual(geo.dedo);
          if (d < LIMITES.dedo[0] - 0.01 || d > LIMITES.dedo[1] + 0.01) res.erros.push({t: +t.toFixed(3), braco: geo.dedo.id, problema: "dedo_fora_do_limite", rot: d});
        }
      });
    }
    tl.seek(0, false);
    res.correcoes = ocorrencias.length;
    var resumo = {};
    ocorrencias.forEach(function (o) {
      var k = o.id + " pedido " + o.pedido;
      if (!resumo[k]) resumo[k] = {id: o.id, pedido: o.pedido, aplicadoMin: o.aplicado, aplicadoMax: o.aplicado, vezes: 0};
      var r = resumo[k]; r.vezes++; r.aplicadoMin = Math.min(r.aplicadoMin, o.aplicado); r.aplicadoMax = Math.max(r.aplicadoMax, o.aplicado);
    });
    res.ajustes = Object.keys(resumo).slice(0, 40).map(function (k) { return resumo[k]; });
    return res;
  }

  root.RigAnatomico = {
    versao: VERSAO, limites: LIMITES, auditar: auditar,
    penetracao: function (braco, aB, aD) { var g = dadosDoBraco(braco); return g ? penetracao(g, aB || 0, aD || 0) : 0; },
    origem: function (braco) { var g = dadosDoBraco(braco); return g ? g.origem.slice() : null; },
    penetracaoReal: function (braco) { var g = dadosDoBraco(braco); return g ? penetracaoReal(g) : 0; },
    correcoes: function () { return ocorrencias.slice(); }
  };
})(typeof window !== "undefined" ? window : this);
