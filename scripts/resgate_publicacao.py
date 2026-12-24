"""Resgate de publicação: escolhe o turno pendente, dispara e CONFERE o resultado.

Antes, o resgate só pedia um `gh workflow run` e terminava verde, sem saber se
o Reel saiu. Agora:

1. decide o turno pela hora de Brasília (America/Sao_Paulo), dentro de janelas
   seguras — nunca publica previsão vencida;
2. lê data/editorial_queue.json da ponta da main: se o turno de hoje já tem
   `media_id`, encerra sem falar com a Meta (a trava do Reel continua valendo);
3. limita as tentativas de resgate por turno e por dia;
4. dispara o workflow do turno, acompanha a execução até o fim e relê a fila;
5. só termina com sucesso se houver `media_id` novo do turno; senão, ::error.

Uso no Actions: python -m scripts.resgate_publicacao [--evento schedule --cron "40 12 * * *"]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, time as hora
from pathlib import Path
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")
FILA = Path("data/editorial_queue.json")
WORKFLOW = {"manha": "reel_manha.yml", "noite": "reel_noite.yml"}
# Janelas seguras (hora local), por canal via JANELA_MANHA / JANELA_NOITE
# ("HH:MM-HH:MM"). Padrão do PR (prazos 14:00 e 23:00).
def _janela(env: str, padrao: str) -> tuple[hora, hora]:
    ini, fim = os.environ.get(env, padrao).split("-")
    return (hora(*map(int, ini.split(":"))), hora(*map(int, fim.split(":"))))


JANELA = {"manha": _janela("JANELA_MANHA", "06:00-13:30"),
          "noite": _janela("JANELA_NOITE", "17:50-22:45")}
MAX_TENTATIVAS = 2


def turno_do_cron(cron: str) -> str | None:
    """Turno pelo horário UTC do cron: 09-17 UTC = manhã; 20-23/00-01 UTC = noite."""
    try:
        h = int(cron.split()[1])
    except (IndexError, ValueError):
        return None
    if 9 <= h <= 17:
        return "manha"
    if h >= 20 or h <= 1:
        return "noite"
    return None


def turno_do_item(item: dict) -> str:
    """Mesmo critério da trava 'Já saiu Reel hoje?' dos workflows."""
    if item.get("turno") in ("manha", "noite"):
        return item["turno"]
    return "noite" if item.get("format") == "amanha_no_estado" else "manha"


def publicado(itens: list[dict], turno: str, dia: str) -> dict | None:
    for item in reversed(itens):
        if (item.get("status") == "published" and item.get("media_id")
                and str(item.get("published_at", ""))[:10] == dia
                and turno_do_item(item) == turno):
            return item
    return None


def escolher_turno(agora: datetime, evento: str = "", cron: str = "") -> tuple[str | None, str]:
    """Quem manda é a hora REAL de Brasília, não a hora nominal do cron.
    Cron entregue atrasado resgata o turno vigente, nunca o vencido."""
    agora = agora.astimezone(FUSO)
    vigente = next((t for t, (ini, fim) in JANELA.items() if ini <= agora.time() <= fim), None)
    if evento == "schedule":
        turno = turno_do_cron(cron)
        if turno is None:
            return None, f"cron de resgate desconhecido: {cron!r}"
        if vigente == turno:
            return turno, f"cron {cron} → turno {turno}"
        if vigente:
            return vigente, (f"cron do turno {turno} atrasado às {agora:%H:%M}; "
                             f"resgate de previsão nova do turno {vigente}")
        ini, fim = JANELA[turno]
        return None, (f"cron do turno {turno} entregue às {agora:%H:%M}, fora da janela "
                      f"{ini:%H:%M}-{fim:%H:%M}: nada publicado (previsão vencida)")
    if vigente:
        return vigente, f"{agora:%H:%M} dentro da janela do turno {vigente}"
    return None, f"{agora:%H:%M} fora das janelas seguras: nada publicado"


ESPERA_MAX_S = 60 * 60


def segundos_ate_abertura(agora: datetime) -> int:
    """Quanto falta para a próxima janela abrir, se for em até 1 h; senão 0.

    O Reel é preparado ANTES do horário. Quando ele quebra no preparo (ex.: às
    05:45), o resgate acorda na hora, mas a janela só abre às 06:00. Antes ele
    encerrava "sem ação" e o turno se perdia (24/12/2026); agora espera abrir.
    """
    agora = agora.astimezone(FUSO)
    for ini, _ in JANELA.values():
        falta = (agora.replace(hour=ini.hour, minute=ini.minute, second=0, microsecond=0) - agora).total_seconds()
        if 0 < falta <= ESPERA_MAX_S:
            return int(falta) + 1
    return 0


def indefinido(itens: list[dict], turno: str, dia: str) -> dict | None:
    """Item que a Meta PODE ter publicado sem confirmar: nunca repetir sozinho."""
    for item in reversed(itens):
        if (item.get("status") in ("unknown", "publishing")
                and str(item.get("claimed_at", ""))[:10] == dia
                and turno_do_item(item) == turno):
            return item
    return None


def _gh(*args: str) -> str:
    # Consulta ("gh api") aceita nova tentativa em falha passageira; disparo, não.
    vezes = 3 if args and args[0] == "api" else 1
    for n in range(vezes):
        try:
            return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout
        except subprocess.CalledProcessError as exc:
            if n + 1 == vezes or "HTTP 4" in (exc.stderr or ""):
                raise
            time.sleep(5 * (n + 1))
    raise AssertionError("inalcançável")


def _ler_remoto(repo: str, caminho: str):
    """JSON da ponta da main, ou None se o arquivo não existe."""
    try:
        bruto = _gh("api", f"repos/{repo}/contents/{caminho}?ref=main",
                    "-H", "Accept: application/vnd.github.raw")
    except subprocess.CalledProcessError as exc:
        # Só ausência real do arquivo permite tratar o turno como pendente.
        # Falha de rede, autorização ou rate limit não pode causar duplicação.
        if "HTTP 404" in (exc.stderr or ""):
            return None
        raise RuntimeError(f"Não foi possível verificar registro de publicação: {caminho}") from exc
    return json.loads(bruto)


def fila_remota(repo: str) -> list[dict]:
    """Fila da ponta da main (a execução do Reel persiste nela)."""
    return _ler_remoto(repo, FILA.as_posix()) or []


# ---- Adaptadores: cada canal registra a publicação de um jeito -------------
# ADAPTADOR=fila (padrão): data/editorial_queue.json
# ADAPTADOR=turnos_por_data: data/publicacoes.json {"AAAA-MM-DD:turno": {status, media_id}}
# ADAPTADOR=registro_formatos: data/registro_formatos.json [{quando, media_id, publicado_em_utc}]
# ADAPTADOR=arquivo_por_edicao: data/instagram/<data da previsão>-<hoje|amanhã>-REELS.json

def _publicado_turnos_por_data(registro, turno, dia):
    item = (registro or {}).get(f"{dia}:{turno}") or {}
    return item if item.get("status") == "publicado" and item.get("media_id") else None


def _publicado_registro_formatos(registro, turno, dia):
    quando = "hoje" if turno == "manha" else "amanhã"
    for item in reversed(registro or []):
        em = item.get("publicado_em_utc")
        if not (item.get("media_id") and em and item.get("quando") == quando):
            continue
        if datetime.fromisoformat(em.replace("Z", "+00:00")).astimezone(FUSO).date().isoformat() == dia:
            return item
    return None


def _publicado_arquivo_por_edicao(registro, turno, dia):
    item = registro or {}
    return item if item.get("published") and item.get("media_id") else None


def publicado_no_canal(repo: str, turno: str, dia: str) -> dict | None:
    adaptador = os.environ.get("ADAPTADOR", "fila")
    if adaptador == "turnos_por_data":
        return _publicado_turnos_por_data(_ler_remoto(repo, "data/publicacoes.json"), turno, dia)
    if adaptador == "registro_formatos":
        return _publicado_registro_formatos(_ler_remoto(repo, "data/registro_formatos.json"), turno, dia)
    if adaptador == "arquivo_por_edicao":
        from datetime import timedelta
        alvo = date_from(dia) + timedelta(days=0 if turno == "manha" else 1)
        quando = "hoje" if turno == "manha" else "amanhã"
        caminho = urllib_quote(f"data/instagram/{alvo.isoformat()}-{quando}-REELS.json")
        return _publicado_arquivo_por_edicao(_ler_remoto(repo, caminho), turno, dia)
    return publicado(fila_remota(repo), turno, dia)


def date_from(dia: str):
    from datetime import date
    return date.fromisoformat(dia)


def urllib_quote(caminho: str) -> str:
    from urllib.parse import quote
    return quote(caminho)


def workflow_do_turno(turno: str) -> str:
    return os.environ.get("WORKFLOW_MANHA" if turno == "manha" else "WORKFLOW_NOITE") or WORKFLOW[turno]


def campos_extras(turno: str) -> list[str]:
    """Entradas extras do disparo, ex.: DISPATCH_NOITE="turno=amanhã"."""
    bruto = os.environ.get("DISPATCH_MANHA" if turno == "manha" else "DISPATCH_NOITE", "")
    args = []
    for par in filter(None, (x.strip() for x in bruto.split(";"))):
        args += ["-f", par]
    return args


def tentativas_hoje(repo: str, workflow: str, dia: str, desde: hora = hora(0)) -> int:
    """Disparos manuais/resgate do dia a partir de `desde` (abertura do turno):
    tentativas da manhã não consomem as da noite quando o workflow é o mesmo."""
    saida = _gh("api", f"repos/{repo}/actions/workflows/{workflow}/runs?event=workflow_dispatch&per_page=30",
                "-q", ".workflow_runs[].created_at")
    n = 0
    for linha in saida.split():
        criado = datetime.fromisoformat(linha.replace("Z", "+00:00")).astimezone(FUSO)
        if criado.date().isoformat() == dia and criado.time() >= desde:
            n += 1
    return n


def em_andamento(repo: str, workflow: str) -> dict | None:
    for estado in ("in_progress", "queued", "waiting"):
        dados = json.loads(_gh("api", f"repos/{repo}/actions/workflows/{workflow}/runs?status={estado}&per_page=5"))
        if dados.get("workflow_runs"):
            return dados["workflow_runs"][0]
    return None


def acompanhar(repo: str, run: dict, limite_s: int = 70 * 60) -> dict:
    print(f"acompanhando {run['html_url']}")
    prazo = time.monotonic() + limite_s
    while time.monotonic() < prazo:
        r = json.loads(_gh("api", f"repos/{repo}/actions/runs/{run['id']}"))
        if r["status"] == "completed":
            return r
        time.sleep(30)
    raise SystemExit(f"::error::execução {run['html_url']} não terminou em {limite_s // 60} min")


def disparar_e_acompanhar(repo: str, workflow: str, limite_s: int = 70 * 60, extras: list[str] | None = None) -> dict:
    # Já há uma execução do turno rodando: acompanhar essa, nunca abrir outra.
    atual = em_andamento(repo, workflow)
    if atual:
        return acompanhar(repo, atual, limite_s)
    inicio = datetime.now(tz=FUSO)
    _gh("workflow", "run", workflow, "--repo", repo, "--ref", "main", "-f", "publicar=true", *(extras or []))
    run = None
    for _ in range(30):  # até ~5 min para a execução aparecer
        time.sleep(10)
        dados = json.loads(_gh("api", f"repos/{repo}/actions/workflows/{workflow}/runs?event=workflow_dispatch&per_page=5"))
        for r in dados.get("workflow_runs", []):
            if datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) >= inicio.replace(microsecond=0):
                run = r
                break
        if run:
            break
    if not run:
        raise SystemExit("::error::a execução disparada não apareceu no Actions")
    return acompanhar(repo, run, limite_s)


def resumo(texto: str) -> None:
    print(texto)
    caminho = os.environ.get("GITHUB_STEP_SUMMARY")
    if caminho:
        with open(caminho, "a", encoding="utf-8") as f:
            f.write(texto + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    ap.add_argument("--evento", default=os.environ.get("GITHUB_EVENT_NAME", ""))
    ap.add_argument("--cron", default=os.environ.get("SCHEDULE_CRON", ""))
    a = ap.parse_args(argv)

    # Erro de autorização da Meta não se resolve repetindo: com a trava
    # ativa, o resgate não dispara nada (aviso administrativo e sai).
    if Path("data/meta_auth_bloqueio.json").exists():
        print("::error title=Resgate suspenso::Trava de autorização da Meta ativa "
              "(data/meta_auth_bloqueio.json). Renove o token e rode o Health.")
        resumo("### Resgate suspenso\n\nTrava de autorização da Meta ativa; nenhum turno disparado.")
        return 1

    agora = datetime.now(tz=FUSO)
    espera = segundos_ate_abertura(agora)
    if espera:
        resumo(f"### Resgate antecipado\n\n{agora:%H:%M}: a janela do turno abre em "
               f"{espera // 60 + 1} min; aguardando para conferir e resgatar.")
        sys.stdout.flush()
        time.sleep(espera)
        agora = datetime.now(tz=FUSO)
    dia = agora.date().isoformat()
    turno, motivo = escolher_turno(agora, a.evento, a.cron)
    if turno is None:
        resumo(f"### Resgate sem ação\n\n{motivo}")
        if a.evento != "schedule":
            return 0
        # Cron atrasado (o GitHub chega a atrasar horas). Só é vermelho se o
        # turno a que ele se referia ficou de fato SEM publicação; se já saiu,
        # o atraso não teve consequência e o resgate encerra verde.
        alvo = turno_do_cron(a.cron)
        if alvo:
            from datetime import timedelta
            # Dia do turno a que o cron se referia: o último cuja janela JÁ
            # abriu (manhã antes das 06h ou noite antes das 17h50 = ontem).
            abertura = (6, 0) if alvo == "manha" else (17, 50)
            ref = agora if (agora.hour, agora.minute) >= abertura else agora - timedelta(days=1)
            try:
                feito = publicado_no_canal(a.repo, alvo, ref.date().isoformat())
            except Exception as exc:  # leitura do registro falhou: não mascarar
                print(f"::warning::registro de publicação ilegível: {type(exc).__name__}")
                feito = None
            if feito:
                resumo(f"- turno {alvo} de {ref:%d/%m} já publicado: media_id `{feito.get('media_id')}`")
                return 0
        print("::error::cron atrasado e o turno correspondente ficou sem publicação")
        return 1

    ja = publicado_no_canal(a.repo, turno, dia)
    if ja:
        resumo(f"### Turno {turno} de {dia} já publicado\n\n- media_id: `{ja['media_id']}`\n- formato: `{ja.get('format')}`")
        return 0

    if os.environ.get("ADAPTADOR", "fila") == "fila":
        duvida = indefinido(fila_remota(a.repo), turno, dia)
        if duvida:
            resumo(f"### Resgate suspenso\n\nItem do turno {turno} em estado `{duvida['status']}`: a Meta pode "
                   "ter publicado. Confira o perfil antes de repetir.")
            print("::error::publicação sem confirmação da Meta; resgate não repete para não duplicar")
            return 1

    workflow = workflow_do_turno(turno)
    feitas = tentativas_hoje(a.repo, workflow, dia, JANELA[turno][0])
    if feitas >= MAX_TENTATIVAS and not em_andamento(a.repo, workflow):
        resumo(f"### Resgate bloqueado\n\n{feitas} tentativas manuais/resgate de `{workflow}` hoje "
               f"(limite {MAX_TENTATIVAS}). Turno {turno} continua SEM publicação: verificar manualmente.")
        print("::error::limite de tentativas de resgate atingido sem publicação confirmada")
        return 1

    resumo(f"### Resgate do turno {turno} ({motivo})\n\nDisparando `{workflow}` com publicar=true.")
    run = disparar_e_acompanhar(a.repo, workflow, extras=campos_extras(turno))
    novo = publicado_no_canal(a.repo, turno, dia)
    if novo:
        resumo(f"- execução: {run['html_url']} ({run['conclusion']})\n- **media_id confirmado:** `{novo['media_id']}`")
        return 0
    resumo(f"- execução: {run['html_url']} ({run['conclusion']})\n- **sem media_id do turno {turno} na fila**")
    print("::error::resgate terminou sem publicação confirmada pela Meta")
    return 1


if __name__ == "__main__":
    sys.exit(main())
