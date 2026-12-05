"""Versão do MP4 otimizada só para Stories, validada com FFprobe.

Uso: python -m scripts.story_otimizado <pasta_ou_mp4_origem> <saida.mp4>

Mantém áudio, personagens, duração e resolução (1080x1920); reduz o bitrate de
vídeo para ~4 Mbps (H.264 high, yuv420p, 30 fps), áudio AAC 128 kbps e
`+faststart`. Sai com erro se o resultado não cumprir os requisitos.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

DUR_MIN, DUR_MAX = 3.0, 60.0
MAX_BYTES = 100 * 1024 * 1024


def origem(caminho: Path) -> Path:
    if caminho.is_file():
        return caminho
    achados = sorted(caminho.rglob("REEL.mp4"))
    if len(achados) != 1:
        raise SystemExit(f"MP4 original ausente ou ambíguo ({len(achados)} encontrados)")
    return achados[0]


def probe(arquivo: Path) -> dict:
    saida = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_name,codec_type,width,height,pix_fmt,avg_frame_rate,bit_rate,sample_rate,channels:format=duration,size,bit_rate",
        "-of", "json", str(arquivo)], text=True)
    return json.loads(saida)


def resumo(info: dict) -> dict:
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    num, den = (v.get("avg_frame_rate") or "0/1").split("/")
    return {
        "video": v.get("codec_name"), "w": v.get("width"), "h": v.get("height"),
        "pix_fmt": v.get("pix_fmt"), "fps": round(float(num) / float(den or 1), 2),
        "video_kbps": round(int(v.get("bit_rate") or 0) / 1000),
        "audio": a and a.get("codec_name"), "audio_kbps": a and round(int(a.get("bit_rate") or 0) / 1000),
        "duracao_s": round(float(info["format"]["duration"]), 2),
        "tamanho_mb": round(int(info["format"]["size"]) / 1048576, 2),
    }


def validar(r: dict, dur_original: float) -> list[str]:
    erros = []
    if (r["w"], r["h"]) != (1080, 1920): erros.append("resolução")
    if r["video"] != "h264": erros.append("codec de vídeo")
    if r["pix_fmt"] != "yuv420p": erros.append("pixel format")
    if abs(r["fps"] - 30) > 0.5: erros.append("fps")
    if r["audio"] != "aac": erros.append("áudio ausente/não AAC")
    if not DUR_MIN <= r["duracao_s"] <= DUR_MAX: erros.append("duração fora de 3–60 s")
    if abs(r["duracao_s"] - dur_original) > 0.3: erros.append("duração alterada")
    if r["tamanho_mb"] * 1048576 > MAX_BYTES: erros.append("tamanho")
    if r["video_kbps"] > 6000: erros.append("bitrate acima do alvo")
    return erros


def main(argv: list[str]) -> int:
    src, out = origem(Path(argv[0])), Path(argv[1])
    original = resumo(probe(src))
    print("original:", json.dumps(original, ensure_ascii=False))
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", str(src),
        "-vf", "scale=1080:1920:flags=lanczos,fps=30,format=yuv420p",
        "-c:v", "libx264", "-profile:v", "high", "-level", "4.1", "-preset", "medium",
        "-b:v", "4M", "-maxrate", "5M", "-bufsize", "8M", "-g", "60",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(out)], check=True)
    final = resumo(probe(out))
    print("story:", json.dumps(final, ensure_ascii=False))
    erros = validar(final, original["duracao_s"])
    if erros:
        print("::error::Versão para Stories reprovada:", ", ".join(erros))
        return 1
    print("FFprobe: versão para Stories aprovada")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
