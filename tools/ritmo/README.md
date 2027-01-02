# Ritmo e som do Reel

`relatorio.py` mede o MP4 pronto: trechos em que quase nada muda na tela, pico e
volume do som. Roda depois do acabamento no `reel_manha.yml` e no `reel_noite.yml`, aparece no
resumo da execução e **nunca barra nem publica nada**.

    python tools/ritmo/relatorio.py output/REEL.mp4 --pacote output/work_bira/pacote_hyperframes.json --out output/ritmo

Pouco movimento pode ser tempo de leitura: o número diz onde olhar, não dá nota.

`cinetic/` são cópias sem alteração de https://github.com/Leonxlnx/cinetic
(versão 3.1, commit 07e41b2), licença MIT em `cinetic/LICENSE.txt`.
