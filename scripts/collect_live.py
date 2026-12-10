"""Coleta ao vivo e grava o snapshot do dia.

Uso:
    python -m scripts.collect_live output/snapshot.json [--tier 1] [--previous output/anterior.json]

Fase 1 do Plano Mestre: previsao multi-modelo + observacao (quando ligada) +
score de confianca, tudo com procedencia. Nao publica nada.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.previsao import config
from src.previsao.collectors import met_no, observations, open_meteo, marine
from src.previsao.normalizers import snapshot as snap


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", nargs="?", default="output/snapshot.json")
    parser.add_argument("--tier", type=int, default=2,
                        help="1 = ancoras do Reel-base; 2 inclui as zonas de apoio")
    parser.add_argument("--previous", help="snapshot anterior, para consistencia temporal")
    args = parser.parse_args()

    locations = config.locations_by_tier(args.tier)
    if not locations:
        raise SystemExit(f"nenhum local no tier {args.tier}")

    collected = open_meteo.fetch_all_models(locations)
    # Provedor independente entra como mais um "modelo": e o que faz a
    # concordancia da secao 5.2 medir divergencia entre PROVEDORES, e nao so
    # entre modelos servidos pelo mesmo lugar.
    collected.update(met_no.collect(locations))
    observed = observations.collect(locations)

    previous = None
    if args.previous and Path(args.previous).exists():
        previous = json.loads(Path(args.previous).read_text(encoding="utf-8"))

    document = snap.build(collected, locations,
                          previous_snapshot=previous, observed=observed, marine=marine.collect(locations))

    import yaml
    event_path = config.config_dir() / "eventos_manuais.yaml"
    if event_path.exists():
        document["events"] = (yaml.safe_load(event_path.read_text()) or {}).get("events", [])

    # Segunda fonte (10/12/2026): previsão oficial do INMET por município —
    # período da chuva, umidade mínima e rajadas. Falha não derruba a coleta.
    try:
        from src.previsao import estado as _estado
        from src.previsao.collectors import inmet_previsao
        _ua = f"{_estado.handle()}/1.0 github.com/{_estado.carregar()['repo']}"
        _n = inmet_previsao.anexar(document, inmet_previsao.coletar(locations, user_agent=_ua))
        print(f"inmet_previsao: {_n} locais/dia com resumo oficial")
        _hoje = document["forecast"]["today"]["locations"]
        print(f"met_no complete: sensação em {sum(1 for l in _hoje if l.get('apparent_max_c') is not None)}"
              f"/{len(_hoje)} locais, UV em {sum(1 for l in _hoje if l.get('uv_index_max') is not None)}"
              f"/{len(_hoje)}; ex.: " + ", ".join(
                  f"{l['name']} máx {l.get('max_c')}° sens {l.get('apparent_max_c')}° UV {l.get('uv_index_max')}"
                  f" INMET {((l.get('inmet') or {}).get('chuva_periodos'))} umid {((l.get('inmet') or {}).get('umidade_min'))}%"
                  for l in _hoje[:3]))
    except Exception as _erro:
        print(f"inmet_previsao: indisponível ({_erro!r})")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")

    confidence = document["confidence"]
    print(f"{out}")
    print(f"locais: {len(document['forecast']['today']['locations'])} "
          f"({', '.join(document['coverage'])})")
    print(f"modelos: {', '.join(document['forecast']['models'])} "
          f"| principal: {document['forecast']['primary_model']}")
    print(f"confianca: {confidence['score']}/{confidence['max_possible']} "
          f"({confidence['level']}) | linguagem categorica: "
          f"{'sim' if confidence['gates']['allow_categorical_language'] else 'nao'}")
    for source in document["sources"]:
        flag = " [fallback]" if source.get("fallback_used") else ""
        print(f"  - {source['name']}: {source['status']}{flag}")


if __name__ == "__main__":
    main()
