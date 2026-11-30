"""Publicador separado por formato; reserva durável antes de enviar à Meta."""
import json
import os
import subprocess
from pathlib import Path
from datetime import datetime
from src.previsao import estado
from src.previsao.publish import instagram as ig


def gh(*args):
    return subprocess.run(['gh','api',*args],capture_output=True,text=True,check=True)


def main():
    dados = json.loads(Path('output/alerta_selecionado.json').read_text())
    chave = dados['chave']
    fim = datetime.fromisoformat(dados['fim'])
    url = os.environ['ALERTA_VIDEO_URL']
    repo = os.environ['GITHUB_REPOSITORY']
    caption = Path('output/LEGENDA.txt').read_text().strip()
    if estado.arroba() not in caption.casefold():
        raise RuntimeError('Marca ausente')
    ig.verify_destination()
    falhas = []
    recibos = {}
    for kind in ('reel','story'):
        tag = f'alerta-mg-{chave}-{kind}'
        try:
            # git fetch foi concluído no início do workflow; a reserva é
            # permanente e evita reenvio ambíguo após erro de media_publish.
            if subprocess.run(['git','show-ref','--verify','--quiet','refs/tags/'+tag]).returncode == 0:
                print(f'{kind}: reserva já existente; conferir recibo antes de repetir')
                continue
            if datetime.now(estado.fuso()) >= fim:
                print('Aviso vencido: publicação bloqueada')
                break
            if kind == 'reel' and ig.already_published_caption(caption):
                print('Reel equivalente já publicado; bloqueado')
                continue
            container = ig.create_reel(url,caption) if kind == 'reel' else ig.create_story(url)
            ig.wait_ready(container)
            if datetime.now(estado.fuso()) >= fim:
                print('Aviso venceu antes do envio')
                break
            gh('--method','POST',f'repos/{repo}/git/refs','-f','ref=refs/tags/'+tag,'-f','sha='+os.environ['GITHUB_SHA'])
            mid = ig.publish(container)
            if not mid:
                raise RuntimeError('Resposta sem media_id')
            recibos[kind] = {'media_id':mid,'chave':chave}
            Path('output/recibos_alerta.json').write_text(json.dumps(recibos,indent=2))
            print(f'{kind}_media_id={mid}')
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
                print(f'\n- {kind} publicado: {mid}',file=f)
        except Exception as exc:
            # Não expor URLs com credenciais; reservas ambíguas exigem revisão.
            print(f'::error::{kind}: {type(exc).__name__}; verificar reserva e recibo')
            falhas.append(kind)
    if falhas:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
