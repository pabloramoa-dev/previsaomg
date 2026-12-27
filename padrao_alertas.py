"""Padrão editorial aprovado para alertas regionais (Bia/Bira). Sem dependências externas."""
from datetime import datetime
from collections import defaultdict
import re
import html
import unicodedata

ORDEM={"Extreme":3,"Severe":2,"Moderate":1,"Minor":0}
CORES={"Extreme":"vermelho","Severe":"laranja","Moderate":"amarelo","Minor":"oficial"}
TEMAS={"inundacao":"inundacao","alagamento":"inundacao","enxurrada":"inundacao","chuva":"chuva","temporal":"temporal","granizo":"granizo","vento":"vento","ciclone":"ciclone"}


def _a_partir(t):
    """'as 15h de hoje' -> 'A partir das 15h de hoje' (contração correta)."""
    t = str(t)
    for a, b in (("as ", "das "), ("a ", "da "), ("o ", "do "), ("dia ", "do dia ")):
        if t.startswith(a):
            return "A partir " + b + t[len(a):]
    return "A partir de " + t

def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD",str(s)) if not unicodedata.combining(c)).casefold().strip()

def nomes_unicos(nomes):
    return sorted({norm(n):str(n).strip() for n in nomes if str(n).strip()}.values(),key=norm)

def data_fala(iso,tz=None):
    d=datetime.fromisoformat(iso)
    if tz: d=d.astimezone(tz)
    return f"dia {d.day} do {d.month}"

def extras(avisos):
    padrao=r"(?i)(?:(?:até|entre|de)\s+)?\d+(?:[,.]\d+)?(?:\s*(?:a|e|[-–])\s*\d+(?:[,.]\d+)?)?\s*(?:mm(?:\s*/\s*(?:h|dia)|\s+em\s+\d+\s*(?:h|horas?))?|km\s*/\s*h)\b"
    conjuntos=[]
    for a in avisos:
        texto=html.unescape(re.sub(r"<[^>]+>"," ",str(a.get("descricao") or "")))
        conjuntos.append({" ".join(m.group().split()) for m in re.finditer(padrao,texto)})
    comuns=set.intersection(*conjuntos) if conjuntos else set()
    saida=[]
    for unidade,rotulo in (("mm","CHUVA"),("km","VENTOS")):
        valores=" · ".join(sorted(v for v in comuns if unidade in v.lower()))
        if valores and len(valores)<=100: saida.append((rotulo,valores))
    return saida

def montar(avisos,local,canal,agora,tz=None):
    grupos=defaultdict(list)
    for a in avisos:
        if datetime.fromisoformat(a["fim"])<=agora: continue
        futuro=datetime.fromisoformat(a["inicio"])>agora
        grupos[(norm(a["evento"]),a.get("severidade"),futuro)].append(a)
    ordenados=sorted(grupos.items(),key=lambda x:(-ORDEM.get(x[0][1],0),x[0][2],x[0][0]))
    if not ordenados: raise ValueError("Nenhum aviso oficial vigente ou futuro elegível")
    # Uma única gravidade por edição, com até dez localidades confirmadas.
    maior=ORDEM.get(ordenados[0][0][1],0)
    ordenados=[(k,aa) for k,aa in ordenados if ORDEM.get(k[1],0)==maior]
    todos=nomes_unicos(n for _,aa in ordenados for a in aa for n in a.get("cidades",[]))
    prioridade={norm(n):i for i,n in enumerate(["Belo Horizonte","Uberlândia","Contagem","Juiz de Fora","Betim","Montes Claros","Uberaba","Ribeirão das Neves","Governador Valadares","Ipatinga","Sete Lagoas","Divinópolis"])}
    principais=sorted(todos,key=lambda n:(prioridade.get(norm(n),len(prioridade)),norm(n)))[:10]
    narrados=set()
    ordenados.sort(key=lambda x: (not any(norm(n) in {norm(c) for c in principais} for a in x[1] for n in a.get("cidades",[])), x[0][2], x[0][0]))
    fontes_grupos=[tuple(sorted({a["fonte"] for a in aa})) for _,aa in ordenados]
    fonte_comum=len(set(fontes_grupos))==1
    janelas=[]
    for (_,_,futuro),aa in ordenados:
        fins=sorted({datetime.fromisoformat(a["fim"]).astimezone(tz).date() if tz else datetime.fromisoformat(a["fim"]).date() for a in aa})
        inis=sorted({datetime.fromisoformat(a["inicio"]).astimezone(tz).date() if tz else datetime.fromisoformat(a["inicio"]).date() for a in aa})
        dia=lambda d:f"dia {d.day} do {d.month}"
        fim="Até "+dia(fins[0]) if len(fins)==1 else "Validades entre "+dia(fins[0])+" e "+dia(fins[-1])
        if len(inis)==len(fins)==1 and inis[0]==fins[0]:
            janela="Válido para o "+dia(inis[0])
        else:
            janela=(_a_partir(dia(inis[0]))+". " if futuro else "")+fim
        janelas.append(janela)
    comum=len(set(janelas))==1 and not any(k[2] for k,_ in ordenados)
    beats=[]; listas=[]; chave=[]; por_cidade=defaultdict(list); riscos=[]
    for i,((_,sev,futuro),aa) in enumerate(ordenados,1):
        evento=aa[0]["evento"].strip(); riscos.append(norm(evento))
        grau=CORES.get(sev,"oficial"); fonte=" e ".join(fontes_grupos[i-1]); janela=janelas[i-1]
        nomes=nomes_unicos(n for a in aa for n in a.get("cidades",[]))
        desconhecido=any(not a.get("cidades") for a in aa)
        rotulo=f"nível {grau}" if grau!="oficial" else "aviso oficial"
        selecionados=[n for n in principais if n in nomes and n not in narrados]
        narrados.update(selecionados)
        area=", ".join(selecionados) if selecionados else "localidades não informadas"
        if desconhecido and nomes: area+="; há aviso sem lista municipal"
        titulo=f"{evento} — {grau}"
        fonte_fala="" if fonte_comum else f" Fonte: {fonte}."
        complemento=fonte_fala+("" if comum else " "+janela+".")
        prefixo=(f"Atenção, {local}! " if i==1 else "")+("Aviso futuro: " if futuro else "")+evento.capitalize()+(f", {rotulo}" if i==1 else "")
        lotes=[selecionados[j:j+3] for j in range(0,len(selecionados),3)] if selecionados else ([None] if not todos and i==1 else [])
        for j,lote in enumerate(lotes):
            trecho=", ".join(lote[:-1])+" e "+lote[-1] if lote and len(lote)>1 else lote[0] if lote else area
            fala=(prefixo+": " if j==0 else "Em ")+trecho+"."
            if j==len(lotes)-1:
                if desconhecido and lote: fala+=" Há aviso sem lista municipal."
                fala+=complemento
            dados=dict(titulo=evento,detalhe=trecho,grau_alerta=grau.upper(),fonte_painel=fonte,
                       validade_painel=janela,extras_painel=extras(aa),tema=TEMAS.get(aa[0].get("tipo"),""),
                       estado_aviso="FUTURO" if futuro else "VIGENTE")
            beats.append(dict(tipo="alerta",fala=fala,legenda=fala,dados=dados,quem="bia" if i%2 else "bira"))
        chave.append(f"{i}. {titulo} ({fonte}) · {janela}")
        listas.append(chave[-1]+": "+(", ".join(nomes) if nomes else "localidades não informadas")+(" [há aviso sem lista]" if desconhecido and nomes else ""))
        for n in nomes: por_cidade[n].append(str(i))
    rod=f"\nDefesa Civil 199 | Bombeiros 193.\n{canal}\nSua cidade está na lista? Comente. Siga {canal} e envie para alguém da região."
    cab=f"ALERTA — {local.upper()}\n"
    direta=cab+"\n\n".join(listas)+rod
    grupos_cidades=defaultdict(list)
    for n,cods in por_cidade.items(): grupos_cidades[tuple(cods)].append(n)
    compacta=cab+"Números dos avisos:\n"+"\n".join(chave)+"\nMunicípios por aviso:\n"+"\n".join("["+ ",".join(c)+"] "+", ".join(nomes_unicos(ns)) for c,ns in grupos_cidades.items())+rod
    completa=True
    if len(direta)<=2200: legenda=direta
    elif len(compacta)<=2200: legenda=compacta
    else:
        uniao=cab+"Municípios com aviso:\n"+", ".join(nomes_unicos(por_cidade))+"\nTipos e níveis:\n"+"\n".join(chave)+rod
        if len(uniao)<=2200: legenda=uniao; completa=False
        else:
            completa=False
            linhas=[cab.rstrip()]
            final="\nLista completa e horários: https://avisos.inmet.gov.br/ e https://idap.mdr.gov.br/"+rod
            for linha in listas:
                if len("\n".join(linhas+[linha])+final)<=2200: linhas.append(linha)
            if len(linhas)==1:
                for linha in chave:
                    if len("\n".join(linhas+[linha])+final)<=2200: linhas.append(linha)
            legenda="\n".join(linhas)+final
    fala=("Fonte: "+" e ".join(fontes_grupos[0])+". " if fonte_comum else "")+(janelas[0]+". " if comum else "")
    if completa and por_cidade: fala+="Confira sua cidade na descrição do vídeo. "
    elif por_cidade: fala+="Confira as listas nas fontes oficiais indicadas na descrição. "
    riscos=" ".join(riscos)
    if any(x in riscos for x in ("inunda","alag","enxurr","enchent","chuva")): fala+="Não atravesse áreas alagadas. "
    if any(x in riscos for x in ("vendaval","vento","tempest","graniz","tornado")): fala+="Procure abrigo seguro. "
    if "desliz" in riscos or "massa" in riscos: fala+="Afaste-se de encostas instáveis. "
    fala+="Emergência: Defesa Civil um nove nove, Bombeiros um nove três. Sua cidade está na lista? Comente, siga nosso perfil e compartilhe."
    beats.append(dict(tipo="alerta",fala=fala,legenda=fala,quem="bira" if beats[-1]["quem"]=="bia" else "bia",dados=dict(titulo="ORIENTAÇÕES",detalhe="DEFESA CIVIL 199 · BOMBEIROS 193",extras_painel=[])))
    return beats,legenda,"\n\n".join(listas)

def cartazes(beats):
    """Converte para o estúdio em dupla de comunicados (MG/RS/BA)."""
    falas=[]
    for b in beats:
        d=b["dados"]
        if d.get("fonte_painel"):
            f=dict(cena="cartaz",quem=b["quem"],fala=b["fala"],nome=d["titulo"]+" — "+d["grau_alerta"].lower(),
                   rotulo=d["estado_aviso"]+" • "+d["fonte_painel"],onde=d["detalhe"],quando=d["validade_painel"],
                   gravidade=d["grau_alerta"].lower(),risco=d["titulo"])
            if d["extras_painel"]: f["detalhe"]=" · ".join(k+": "+v for k,v in d["extras_painel"])
        else:
            f=dict(cena="frase",quem=b["quem"],fala=b["fala"])
        falas.append(f)
    return falas


def painel_html(d,icone=""):
    """Painel do alerta apenas, não muda cenas da previsão normal."""
    if not d.get("fonte_painel"): return None
    esc=lambda v:html.escape(str(v),quote=True)
    grau=d.get("grau_alerta","OFICIAL")
    cor={"VERMELHO":"#bd2828","LARANJA":"#f28c28","AMARELO":"#f5ce39"}.get(grau,"#d63a2f")
    txt="#14283b" if grau in ("AMARELO","LARANJA") else "#ffffff"
    linhas=[("ONDE",d["detalhe"]),("VALIDADE",d["validade_painel"])]+[tuple(v) for v in d.get("extras_painel",[])]
    rows="".join(f'<div style="display:flex;align-items:flex-start;gap:14px;padding:10px 0;border-top:2px dashed #b5c3cf;line-height:1.12"><b style="flex:0 0 160px;font-size:29px;color:#006c72">{esc(k)}</b><span style="flex:1;background:none;border:none;border-radius:0;font-size:36px;color:#14283b;padding:0;text-align:left;max-width:none;line-height:1.12;overflow-wrap:anywhere">{esc(v)}</span></div>' for k,v in linhas)
    titulo=esc(d["titulo"])
    fonte=esc(d.get("estado_aviso","AVISO")+" · "+d["fonte_painel"]+" · "+grau)
    return f'''<div class="al-fundo"></div><div style="position:absolute;top:245px;left:55px;right:110px;padding:26px 30px 28px;background:#f8fafc;border:6px solid #14283b;border-radius:26px;box-shadow:0 12px 0 #14283b;color:#14283b;">
<div class="al-carimbo" data-layout-allow-overlap="true" style="position:relative;top:auto;left:auto;right:auto;display:flex;justify-content:flex-start;margin-bottom:14px"><span style="background:{cor};color:{txt};font-size:30px;max-width:730px;padding:7px 16px;border:3px solid #14283b;box-shadow:none">{fonte}</span></div>
<div class="al-titulo" style="position:relative;top:auto;left:auto;right:auto;text-align:left;max-width:680px;min-height:60px;color:#14283b;text-shadow:none;font-size:61px;line-height:1.05;padding-bottom:12px">{titulo}</div>
<div class="al-icone" style="position:absolute;top:78px;left:auto;right:15px;width:92px;height:92px">{icone}</div>
<div class="al-det" style="position:relative;top:auto;left:auto;right:auto;display:block">{rows}</div><div class="al-janela" style="display:none"></div></div>'''

def icone_inundacao():
    return '<svg viewBox="0 0 120 120" width="92" height="92"><path d="M20 58 L60 18 L100 58 H90 V88 H30 V58 Z" fill="#fff" stroke="#14283b" stroke-width="5"/><path d="M10 83 Q25 70 40 83 T70 83 T100 83 T120 83 M10 102 Q25 89 40 102 T70 102 T100 102 T120 102" fill="none" stroke="#60a5fa" stroke-width="9" stroke-linecap="round"/></svg>'


# --- Política de alertas (10/12/2026): roteiro curto de 3 falas -----------------
# Nível e significado; quando começa/termina e o que esperar; uma orientação.
# A legenda e a lista completa continuam as do padrão acima. Qualquer erro volta
# às falas antigas.
_montar_original = montar


def montar(avisos, local, canal, agora, tz=None):
    beats, legenda, lista = _montar_original(avisos, local, canal, agora, tz)
    try:
        from politica_alertas import refazer_falas
        beats = refazer_falas(beats, avisos, agora, tz)
    except Exception as exc:  # pragma: no cover
        print("[politica_alertas] falas antigas:", repr(exc))
    # Alerta completo (27/12/2026): vento, chuva, granizo, validade, pico e cidades
    # na fala, no painel e na legenda. Qualquer erro mantém o texto anterior.
    try:
        from alerta_completo import refazer
        beats, legenda = refazer(beats, legenda, avisos, local, canal, agora, tz)
    except Exception as exc:  # pragma: no cover
        print("[alerta_completo] texto anterior mantido:", repr(exc))
    # Normalização editorial final, inclusive no roteiro de contingência.
    # Não altera a severidade técnica, os critérios ou os dados oficiais.
    for beat in beats:
        for campo in ("fala", "legenda"):
            if isinstance(beat.get(campo), str):
                beat[campo] = re.sub(
                    r"\b(?:n[ií]vel\s+de\s+)?severidade\s+severa\b",
                    "perigo elevado", beat[campo], flags=re.IGNORECASE)
    # Uma única orientação telefônica por roteiro, preservando os painéis.
    contatos = re.compile(r"(?<!\w)(?:199|193|um nove nove|um nove tr[eê]s)(?!\w)", re.I)
    indices = [i for i, b in enumerate(beats) if contatos.search(str(b.get("fala", "")))]
    if len(indices) > 1:
        for i in indices[:-1]:
            b = beats[i]
            for campo in ("fala", "legenda"):
                if isinstance(b.get(campo), str):
                    b[campo] = " ".join(s for s in re.split(r"(?<=[.!?])\s+", b[campo]) if not contatos.search(s))
    # Telefones são lidos dígito a dígito, somente na fala.
    digitos = "zero um dois três quatro cinco seis sete oito nove".split()
    telefone = re.compile(r"(?<![\d.,])(?:\+55[ -]?)?(?:\(\d{2}\)[ -]?|\d{2}[ -])?\d{4,5}-?\d{4}(?![\d.,])")
    contexto = re.compile(r"(?i)(\b(?:ligue|telefone|telefones|whatsapp|contato|defesa civil|bombeiros|emergência)\b[^\d.!?]{0,40})(\d{3})(?!\d|\s*(?:mm|km|°))")
    def soletrar(valor):
        return ", ".join(digitos[int(c)] for c in valor if c in "0123456789")
    for beat in beats:
        if isinstance(beat.get("fala"), str):
            fala = telefone.sub(lambda m: soletrar(m.group()), beat["fala"])
            beat["fala"] = contexto.sub(lambda m: m.group(1) + soletrar(m.group(2)), fala)
    # Elimina sufixos de plural editorial que o TTS lê como letra S.
    for beat in beats:
        for campo in ("fala", "legenda"):
            if isinstance(beat.get(campo), str):
                beat[campo] = re.sub(r"\b(\d+)\s+(munic[ií]pios?|cidades?)\s*\(s\)", lambda m: m.group(1) + " " + (m.group(2).rstrip("s") if int(m.group(1)) == 1 else m.group(2).rstrip("s") + "s"), beat[campo], flags=re.I)
                beat[campo] = re.sub(r"\b(munic[ií]pios|cidades)\s*\(s\)", r"\1", beat[campo], flags=re.I)
    return beats, legenda, lista
