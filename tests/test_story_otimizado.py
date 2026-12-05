import shutil, subprocess
import pytest
from scripts import story_otimizado as so

BASE = {"video": "h264", "w": 1080, "h": 1920, "pix_fmt": "yuv420p", "fps": 30.0,
        "video_kbps": 3980, "audio": "aac", "audio_kbps": 128, "duracao_s": 34.8, "tamanho_mb": 17.1}


def test_aprova_versao_dentro_dos_requisitos():
    assert so.validar(dict(BASE), 34.8) == []


@pytest.mark.parametrize("campo,valor", [("pix_fmt", "yuv444p"), ("audio", None), ("video_kbps", 11500),
                                         ("w", 720), ("duracao_s", 61.0), ("fps", 60.0)])
def test_reprova_fora_dos_requisitos(campo, valor):
    r = dict(BASE); r[campo] = valor
    assert so.validar(r, r["duracao_s"] if campo == "duracao_s" else 34.8)


def test_reprova_duracao_alterada():
    assert "duração alterada" in so.validar(dict(BASE), 30.0)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="sem ffmpeg")
def test_transcodifica_de_ponta_a_ponta(tmp_path):
    src = tmp_path / "REEL.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30",
                    "-f", "lavfi", "-i", "sine=f=440", "-t", "4", "-c:v", "libx264", "-b:v", "11M",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True)
    assert so.main([str(src), str(tmp_path / "STORY.mp4")]) == 0
