"""Volume do Reel: ajusta para -14 LUFS e nunca derruba o vídeo."""
import importlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ), str(RAIZ / 'hyperframes')]


@pytest.fixture
def som():
    pytest.importorskip('numpy')        # o CI leve não instala o motor de vídeo
    return importlib.import_module('gerar_hf')


def test_falha_ao_medir_o_som_nao_derruba_o_reel(som):
    assert som.filtro_volume('nao_existe.wav') == ''


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='sem ffmpeg')
def test_volume_chega_ao_alvo(tmp_path, som):
    wav = tmp_path / 'a.wav'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=400:d=6,volume=2dB', str(wav)], check=True)
    assert abs(som.medir_som(wav, som.filtro_volume(wav)) - som.ALVO_LUFS) < 0.5
