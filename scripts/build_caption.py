"""Monta a legenda do Reel.

Com `--pauta`, a legenda segue o item que o `escolher_pauta` selecionou — o
mesmo que o render desenhou e o publicador vai marcar como publicado. Sem ele,
o texto geral do dia continua valendo.
"""
import argparse
import json
from pathlib import Path

from src.previsao.publish.caption import build_caption


def finalizar_legenda(texto: str, snapshot: dict, item: dict | None) -> str:
    """Data editorial estável por turno, sem hashtags; nunca desativa a deduplicação."""
    from datetime import date
    import re

    formato = (item or {}).get('format', 'antes_de_sair')
    bloco = 'tomorrow' if formato == 'amanha_no_estado' else 'today'
    bruto = ((snapshot.get('forecast') or {}).get(bloco) or {}).get('date')
    if not bruto and bloco == 'today':
        bruto = snapshot.get('generated_at')
    if not bruto:
        raise ValueError('Legenda sem data verificável da previsão')
    dia = date.fromisoformat(str(bruto)[:10])
    rotulo = 'Previsão para amanhã' if bloco == 'tomorrow' else 'Previsão de hoje'
    if formato == 'fim_de_semana':
        rotulo = 'Edição de fim de semana'
    cabecalho = f'{rotulo}: {dia:%d/%m/%Y}.'
    # A camada boletim_util pode substituir por uma legenda sem data.
    # A data completa aqui evita colisões entre edições de dias diferentes.
    texto = re.sub(r'(?<!\w)#[\w]+', '', texto)
    texto = '\n'.join(l.rstrip() for l in texto.splitlines()).strip()
    return cabecalho + '\n\n' + texto


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument('snapshot')
    p.add_argument('saida')
    p.add_argument('--pauta', default=None,
                   help='JSON do item da fila escolhido (output/pauta.json)')
    args = p.parse_args()

    snapshot = json.loads(Path(args.snapshot).read_text(encoding='utf-8'))
    item = None
    if args.pauta and Path(args.pauta).exists():
        item = json.loads(Path(args.pauta).read_text(encoding='utf-8'))

    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    texto = None
    try:  # Boletim útil: a legenda repete os mesmos fatos do vídeo
        from src.previsao.editorial import boletim_util as _bu
        formato = (item or {}).get('format')
        if item and _bu.aplica(formato):
            from src.previsao.publish import caption as _cap
            assinatura = _cap.assinatura()
            tags = _cap.hashtags(formato)
            texto = _bu.legenda_util(snapshot, _bu.gerar(snapshot, formato),
                                     _bu.FORMATOS_BASE[formato], assinatura, tags)
            if len(texto) > 2200:
                texto = None
    except Exception as _erro:
        print(f'[boletim_util] legenda antiga ({_erro!r})')
    legenda = finalizar_legenda(texto or build_caption(snapshot, item), snapshot, item)
    if len(legenda) > 2200 and texto:
        legenda = finalizar_legenda(build_caption(snapshot, item), snapshot, item)
    try:  # aviso do INMET para amanhã no topo (só no Reel das 18h) e legenda sem emojis
        from alerta_completo import legenda_noite, sem_emoji
        noite = (item or {}).get('format') == 'amanha_no_estado'
        legenda = legenda_noite(legenda, snapshot) if noite else sem_emoji(legenda)
    except Exception as _erro:
        print(f'[alerta_amanha] legenda sem o bloco de alerta ({_erro!r})')
    if len(legenda) > 2200:
        raise ValueError('Legenda com data excede limite da Meta')
    from previsto_confirmado import na_legenda   # alerta das 18h que aconteceu
    legenda = na_legenda(legenda)
    saida.write_text(legenda, encoding='utf-8')
    print(saida)


if __name__ == '__main__':
    main()
