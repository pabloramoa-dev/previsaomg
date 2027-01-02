"""Relatório de ritmo e som de um Reel pronto. Só informa: não barra nem publica.

    python tools/ritmo/relatorio.py REEL.mp4 [--pacote pacote.json] --out pasta_nova
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
FERRAMENTAS = AQUI / "cinetic"
PICO_MAX = -1.0  # dBTP: acima disso a recompressão do Instagram pode distorcer


def num(x, casas=1):
    return f"{x:.{casas}f}".replace(".", ",")


def pct(x):
    return num(x * 100) + "%"


def falas(batidas, ini, fim):
    """Batidas do roteiro que cruzam o trecho, na ordem da fala."""
    return [b for b in batidas if b["ini"] < fim and b["fim"] > ini]


def descrever(trecho, batidas):
    achadas = falas(batidas, trecho["start"], trecho["end"])
    if not achadas:
        return "sem fala (pausa ou encerramento)"
    textos = []
    for b in achadas:
        fala = " ".join(str(b.get("legenda") or b.get("fala") or "").split())
        fala = (fala[:90] + "...") if len(fala) > 90 else fala
        textos.append(f"{b.get('tipo', 'cena')}: {fala}".replace("|", "/"))
    return " + ".join(textos)


def tabela(trechos, batidas):
    linhas = ["| Trecho | Tela que muda (média) | O que passa ali |", "| --- | --- | --- |"]
    for t in trechos:
        linhas.append(f"| {num(t['start'])} s a {num(t['end'])} s | {pct(t['mean_area'])} "
                      f"| {descrever(t, batidas)} |")
    return linhas


def montar(nome, ritmo, tecnico, batidas):
    parados = sorted(ritmo["quiet_runs"], key=lambda t: t["start"])
    total = sum(t["end"] - t["start"] for t in parados)
    som = tecnico.get("audio") or {}
    pico, volume = som.get("true_peak_dbtp"), som.get("integrated_lufs")
    md = [f"## Ritmo e som: {nome}", "",
          f"- Duração: {num(ritmo['seconds'])} s",
          f"- Trechos quase parados: {len(parados)}, somando {num(total)} s "
          f"({pct(total / ritmo['seconds'])} do vídeo)"]
    if pico is None:
        md.append("- Som: não foi possível medir")
    else:
        aviso = ("ATENÇÃO, estourado" if pico > 0 else
                 "ATENÇÃO, perto de estourar" if pico > PICO_MAX else "ok")
        md.append(f"- Pico do som: {num(pico)} dBTP ({aviso}; referência: até {num(PICO_MAX)})")
        if volume is not None:
            md.append(f"- Volume médio: {num(volume)} LUFS")
    # O pico já tem linha própria; aqui ficam os outros avisos da conferência.
    erros = [e for e in tecnico.get("errors", []) if "dBTP" not in e]
    md.append("- Conferência técnica: " + ("; ".join(erros) if erros else "nada a apontar"))
    if parados:
        md += ["", "### Trechos quase parados", "", *tabela(parados, batidas)]
    md += ["", "### Onde menos coisa muda (rever primeiro)", "",
           *tabela(ritmo["inspect"], batidas),
           "", "### Trecho mais movimentado (para comparar)", "",
           *tabela([ritmo["strongest"]], batidas),
           "", "Pouco movimento pode ser tempo de leitura. O número diz onde olhar, não dá nota.", ""]
    return "\n".join(md)


def rodar(cmd):
    return subprocess.run([sys.executable, *map(str, cmd)], capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("video", type=Path)
    ap.add_argument("--pacote", type=Path, help="pacote.json do render, para mostrar as falas")
    ap.add_argument("--out", type=Path, required=True, help="pasta nova")
    ap.add_argument("--nome")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=False)

    r = rodar([FERRAMENTAS / "tempo.py", a.video, "--out", a.out / "ritmo.json"])
    if r.returncode:
        raise SystemExit("tempo.py falhou: " + r.stderr[-1500:])
    ritmo = json.loads((a.out / "ritmo.json").read_text(encoding="utf-8"))[0]

    # Sai com código 1 quando há apontamentos: o que vale é o report.json.
    r = rodar([FERRAMENTAS / "review.py", a.video, "--out", a.out / "conferencia",
               "--size", "1080x1920", "--fps", "30", "--max-peak", PICO_MAX])
    saida = a.out / "conferencia" / "report.json"
    if not saida.is_file():
        raise SystemExit("review.py falhou: " + r.stderr[-1500:])
    tecnico = json.loads(saida.read_text(encoding="utf-8"))

    batidas = []
    if a.pacote:
        batidas = json.loads(a.pacote.read_text(encoding="utf-8")).get("batidas", [])
    texto = montar(a.nome or a.video.name, ritmo, tecnico, batidas)
    (a.out / "RELATORIO.md").write_text(texto, encoding="utf-8")
    print(texto)


if __name__ == "__main__":
    main()
