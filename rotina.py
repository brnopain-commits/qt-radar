"""Rotina do QT Radar: o que ajuda no dia a dia, fora da busca de ofertas.

- Registro com mascaramento de credenciais conhecidas (qt_radar.log).
- Agendamento diário no Agendador de Tarefas do Windows (schtasks, sem administrador).
- Aviso na tela do Windows (notificação) ao terminar uma busca.
- Texto de diagnóstico pronto para copiar e colar no suporte.
- Trava para o modo automático não rodar junto com o usuário.

Só biblioteca padrão e independente do qt_radar.py. Programas do Windows são chamados
com lista de argumentos (nunca pelo shell) e pelo caminho completo em System32, para
não executar um arquivo de mesmo nome deixado na pasta do programa.
"""
import base64
import codecs
from contextlib import contextmanager, suppress
import csv
from datetime import datetime, timedelta, timezone
import errno
import functools
import html
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import ntpath
import os
from pathlib import Path, PureWindowsPath
import platform
import re
import subprocess
import sys
import threading
import time
from urllib.parse import quote, quote_plus
import uuid

PREFIXO = "QT Radar "             # nome das tarefas: "QT Radar 09h30"
MAX_HORARIOS = 6
LIMITE_COMANDO = 261              # limite do schtasks para /TR
NOME_LOGGER = "qt_radar"
NOME_LOG = "qt_radar.log"
TAMANHO_LOG = 512 * 1024
COPIAS_LOG = 3
NOME_TRAVA = "qt_radar.lock"
VALIDADE_TRAVA = timedelta(hours=2)
PASSO_TRAVA = 0.1                 # segundos entre tentativas de quem espera a trava
MASCARA = "****"
MIN_SEGREDO = 4                   # valores menores mascarariam o log inteiro
APP_ID_POWERSHELL = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
TEMPO_SCHTASKS = 30
TEMPO_AVISO = 15
TEMPO_CLIP = 10
TEMPO_AJUSTE = 30
_SEM_JANELA = 0x08000000          # CREATE_NO_WINDOW

_log = logging.getLogger(NOME_LOGGER + ".rotina")
logging.getLogger(NOME_LOGGER).addHandler(logging.NullHandler())  # sem log configurado: silêncio


def log():
    """Logger do programa ("qt_radar"). Grava no arquivo depois de configurar_log()."""
    return logging.getLogger(NOME_LOGGER)


class ErroRotina(ValueError):
    """Erro com mensagem pronta para mostrar ao usuário.

    É ValueError para que o tratamento genérico do programa já mostre a mensagem."""


class ForaDoWindows(ErroRotina):
    """Recurso que só existe no Windows."""


class JaEmExecucao(ErroRotina):
    """Outra execução do QT Radar está em andamento."""

    def __init__(self, mensagem, caminho=None):
        super().__init__(mensagem)
        self.caminho = caminho


# ------------------------------------------------------------------ pastas

def _e_windows():
    return os.name == "nt"


def pasta_programa():
    """Pasta do programa. No .exe é a pasta do executável, não a pasta temporária."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def pasta_dados():
    """%APPDATA%\\QT Radar no Windows. Sem APPDATA, Resultados_QT ao lado do programa."""
    base = os.environ.get("APPDATA", "").strip()
    return Path(base) / "QT Radar" if base else pasta_programa() / "Resultados_QT"


def programa_atual():
    """(executável, argumentos iniciais) para agendar este mesmo programa.

    No QT_Radar.exe é o próprio .exe. Rodando pelo Python, é o python.exe e o script."""
    if getattr(sys, "frozen", False):
        return str(Path(sys.executable).resolve()), []
    script = Path(sys.argv[0]) if sys.argv and sys.argv[0].endswith(".py") else None
    if script is None or not script.is_file():
        script = pasta_programa() / "qt_radar.py"
    return str(Path(sys.executable).resolve()), [str(script.resolve())]


# ------------------------------------------------------- segredos e registro

_segredos = set()                 # registrados fora de escopo (linha de comando)
_escopos = []                     # um conjunto por operação em curso (ver escopo_segredos)
_escopo_atual = threading.local()
_segredos_trava = threading.Lock()

# Formas comuns de segredo que escapam do registro explícito.
_CHAVES = (r"client[_-]?secret|app[_-]?(?:id|secret)|secret|segredo|senha|password|access[_-]?token"
           r"|refresh[_-]?token|session[_-]?id|token|signature|assinatura|credential|(?:x-)?api[_-]?key")
_PADROES = (
    # Campos JSON, repr de dicionários, parâmetros de URL, formas da Shopee e do Mercado Livre.
    (re.compile(rf"""(?i)(\b(?:shopee_|ml_)?(?:{_CHAVES})["']?[ \t]*[=:][ \t]*)"""
                + r"""(?:"(?:[^"\\\r\n]|\\.)*(?:"|$)|'(?:[^'\\\r\n]|\\.)*(?:'|$)|[^\s,;&}]+)"""),
     r"\1" + MASCARA),
    (re.compile(r"""(?i)(\b(?:authorization|(?:set-)?cookie)["']?[ \t]*[=:][ \t]*)[^\r\n]+"""),
     r"\1" + MASCARA),
    (re.compile(r"(?i)\b((?:bearer|basic)[ \t]+)[A-Za-z0-9._~+/=-]+"), r"\1" + MASCARA),
    (re.compile(r"\b(?:APP_USR|TG)-[0-9A-Za-z-]{10,}"), MASCARA),  # tokens do Mercado Livre
)


def _variantes(segredo):
    """O segredo como aparece cru, em URL e dentro de JSON ou repr."""
    formas = {segredo, quote(segredo, safe=""), quote_plus(segredo), json.dumps(segredo)[1:-1],
              json.dumps(segredo, ensure_ascii=False)[1:-1], repr(segredo)[1:-1]}
    return {f for f in formas if len(f) >= MIN_SEGREDO}


def registrar_segredo(segredo):
    """Passa a trocar este valor por **** no log e no diagnóstico. Ignora textos curtos.

    Dentro de escopo_segredos() o valor pertence àquela operação e sai junto com ela."""
    s = "" if segredo is None else str(segredo)
    pilha = getattr(_escopo_atual, "pilha", None)
    with _segredos_trava:
        destino = pilha[-1] if pilha else _segredos
        for forma in {s, s.strip()}:
            destino.update(_variantes(forma))


@contextmanager
def escopo_segredos():
    """Segredos de uma operação (busca, visita). O fim dela não apaga os das outras em curso.

    Vale para a thread que abriu o escopo. A máscara alcança todas as threads."""
    pilha = _escopo_atual.__dict__.setdefault("pilha", [])
    meu = set()
    with _segredos_trava:
        _escopos.append(meu)
    pilha.append(meu)
    try:
        yield
    finally:
        pilha.pop()
        with _segredos_trava:
            _escopos[:] = [e for e in _escopos if e is not meu]


def esquecer_segredos():
    """Esquece os registrados fora de escopo. Os de operações em curso continuam mascarados."""
    with _segredos_trava:
        _segredos.clear()


def segredos_registrados():
    with _segredos_trava:
        return frozenset(_segredos.union(*_escopos))


def mascarar(texto, segredos):
    """Troca cada ocorrência de cada segredo por ****. Trechos sobrepostos viram um só."""
    s = "" if texto is None else str(texto)
    if isinstance(segredos, str):
        segredos = [segredos]
    trechos = []
    for seg in {str(x) for x in segredos or () if x}:
        i = s.find(seg)
        while i >= 0:
            trechos.append((i, i + len(seg)))
            i = s.find(seg, i + 1)
    if not trechos:
        return s
    juntos = []
    for ini, fim in sorted(trechos):
        if juntos and ini <= juntos[-1][1]:
            juntos[-1][1] = max(juntos[-1][1], fim)
        else:
            juntos.append([ini, fim])
    partes, pos = [], 0
    for ini, fim in juntos:
        partes += [s[pos:ini], MASCARA]
        pos = fim
    partes.append(s[pos:])
    return "".join(partes)


def _sem_pasta_usuario(s):
    casa = os.path.expanduser("~")
    if len(casa) <= 3:
        return s
    for forma in {casa, casa.replace("\\", "/")}:
        s = re.sub(re.escape(forma), "%USERPROFILE%", s, flags=re.IGNORECASE)
    return s


def limpar(texto, ocultar_pasta_usuario=False, *, extras=()):
    """Mascara os segredos registrados e formas típicas (senha=, token:, Bearer, APP_USR-)."""
    s = mascarar(texto, segredos_registrados().union(extras))
    for padrao, troca in _PADROES:
        s = padrao.sub(troca, s)
    return _sem_pasta_usuario(s) if ocultar_pasta_usuario else s


class FiltroSegredos(logging.Filter):
    """Aplica limpar() à mensagem, à exceção e à pilha antes de qualquer gravação."""

    def filter(self, record):
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001  mensagem mal formatada não pode derrubar o programa
            msg = "Evento omitido por erro de formatação."
        record.msg, record.args = limpar(msg, True), None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = limpar(record.exc_text, True)
        if record.stack_info:
            record.stack_info = limpar(record.stack_info, True)
        return True


class _FormatoSeguro(logging.Formatter):
    def format(self, record):
        return limpar(super().format(record), True)


class _ArquivoLog(RotatingFileHandler):
    """Falha no log (disco cheio, arquivo preso por outro programa) nunca derruba a busca."""

    def doRollover(self):
        with suppress(OSError):  # no Windows, outro processo com o arquivo aberto impede o rodízio
            super().doRollover()

    def handleError(self, record):
        pass


def configurar_log(pasta=None, nivel=logging.INFO):
    """Grava em <pasta>/qt_radar.log (até ~512 KB, mais 3 cópias antigas), em UTF-8.

    Pode ser chamada de novo: troca o arquivo sem duplicar linhas. Se a pasta não puder
    ser criada, devolve o logger sem arquivo e o programa segue."""
    logger = logging.getLogger(NOME_LOGGER)
    logger.setLevel(nivel)
    logger.propagate = False
    for h in [h for h in logger.handlers if isinstance(h, _ArquivoLog)]:
        logger.removeHandler(h)
        h.close()
    try:
        pasta = Path(pasta) if pasta else pasta_dados()
        pasta.mkdir(parents=True, exist_ok=True)
        arquivo = _ArquivoLog(pasta / NOME_LOG, maxBytes=TAMANHO_LOG, backupCount=COPIAS_LOG,
                              encoding="utf-8", errors="replace", delay=True)
    except OSError:
        return logger
    arquivo.setFormatter(_FormatoSeguro("%(asctime)s [%(process)d] %(levelname)s %(message)s",
                                        "%Y-%m-%d %H:%M:%S"))
    arquivo.addFilter(FiltroSegredos())
    logger.addHandler(arquivo)
    return logger


# ------------------------------------------------------ programas do Windows

def _sistema(*partes):
    raiz = os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR") or r"C:\Windows"
    return ntpath.join(raiz, "System32", *partes)


def _rodar(cmd, tempo, entrada=None):
    extra = {"creationflags": _SEM_JANELA} if os.name == "nt" else {}
    if entrada is None:
        extra["stdin"] = subprocess.DEVNULL
    return subprocess.run(cmd, input=entrada, capture_output=True, timeout=tempo, check=False, **extra)


_ACENTOS = {c: 2 for c in "áàâãéêíóôõúüç"} | {c: 1 for c in "ÁÀÂÃÉÊÍÓÔÕÚÜÇ"}


def _decodificar(dados):
    """Saída de programa do Windows: UTF-8, UTF-16 ou a página de código do console (cp850/cp1252)."""
    if not dados:
        return ""
    if isinstance(dados, str):
        return dados
    if dados.startswith(codecs.BOM_UTF8):
        return dados[3:].decode("utf-8", "replace")
    if dados.startswith(codecs.BOM_UTF16_LE) or (len(dados) > 3 and dados[1::2].count(0) > len(dados) // 4):
        return dados.decode("utf-16-le", "replace").lstrip("\ufeff")
    try:
        return dados.decode("utf-8")
    except UnicodeDecodeError:
        pass
    melhor = []
    for cod in ("cp850", "cp1252"):
        t = dados.decode(cod, "replace")
        nota = sum(peso * t.count(c) for c, peso in _ACENTOS.items()) - 5 * t.count("\ufffd")
        melhor.append((nota, cod == "cp850", t))  # empate: cp850, o padrão do console em pt-BR
    return max(melhor)[2]


def _resumo(dados, limite=300):
    t = _decodificar(dados)
    t = re.sub(r"#< CLIXML|<[^>]*>|_x000D_|_x000A_", " ", t)
    return limpar(" ".join(t.split()))[:limite]


def _codificar_ps(script):
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def _powershell(script, tempo):
    """Roda um script do Windows PowerShell. Devolve True se deu certo; nunca levanta erro."""
    cmd = [_sistema("WindowsPowerShell", "v1.0", "powershell.exe"),
           "-NoProfile", "-NonInteractive", "-EncodedCommand", _codificar_ps(script)]
    try:
        r = _rodar(cmd, tempo)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        _log.warning("PowerShell não rodou: %s", e)
        return False
    if r.returncode != 0:
        _log.warning("PowerShell falhou (código %s): %s", r.returncode, _resumo(r.stderr or r.stdout))
        return False
    return True


# -------------------------------------------------------------- agendamento

def _exigir_windows():
    if not _e_windows():
        raise ForaDoWindows("O agendamento automático só funciona no Windows.")


def normalizar_horario(h):
    """'9:30', '09:30', '9h30' ou '18h' viram 'HH:MM'. Erro amigável se inválido."""
    m = re.fullmatch(r"\s*([0-9]{1,2})\s*(?::\s*([0-9]{2})|[hH]\s*([0-9]{2})?)\s*", str(h or ""))
    if m:
        hh, mm = int(m.group(1)), int(m.group(2) or m.group(3) or 0)
        if hh <= 23 and mm <= 59:
            return f"{hh:02d}:{mm:02d}"
    raise ErroRotina(f"Horário inválido: {str(h or '')[:20]!r}. Use HH:MM, de 00:00 a 23:59 (ex.: 09:30).")


def validar_horarios(horarios):
    """Lista de horários 'HH:MM' sem repetição, em ordem. Aceita texto '09:00, 18:30'."""
    if isinstance(horarios, str):
        horarios = [h for h in re.split(r"[,;\s]+", horarios) if h]
    horas = sorted({normalizar_horario(h) for h in horarios or ()})
    if not horas:
        raise ErroRotina("Escolha pelo menos um horário (ex.: 09:00).")
    if len(horas) > MAX_HORARIOS:
        raise ErroRotina(f"Escolha no máximo {MAX_HORARIOS} horários por dia.")
    return horas


def nome_tarefa(horario):
    hh, mm = normalizar_horario(horario).split(":")
    return f"{PREFIXO}{hh}h{mm}"


def linha_comando(exe, argumentos=()):
    """Comando da tarefa: caminho do programa entre aspas e os argumentos."""
    exe = str(exe or "").strip()
    if not exe or '"' in exe or any(ord(c) < 32 for c in exe) or not PureWindowsPath(exe).is_absolute():
        raise ErroRotina("Caminho do programa inválido para agendar. Use o caminho completo do QT_Radar.exe.")
    args = [str(a) for a in argumentos or ()]
    if any('"' in a or any(ord(c) < 32 for c in a) for a in args):
        raise ErroRotina("Os temas agendados não podem ter aspas duplas nem quebras de linha.")
    linha = f'"{exe}"' + (" " + subprocess.list2cmdline(args) if args else "")
    if len(linha) > LIMITE_COMANDO:
        raise ErroRotina(f"O comando ficou longo demais para o Agendador do Windows ({len(linha)} de "
                         f"{LIMITE_COMANDO} caracteres). Use menos temas ou guarde o programa numa "
                         "pasta de caminho mais curto.")
    return linha


def _schtasks(argumentos, acao):
    try:
        return _rodar([_sistema("schtasks.exe")] + list(argumentos), TEMPO_SCHTASKS)
    except FileNotFoundError:
        raise ErroRotina("Não encontrei o Agendador de Tarefas do Windows (schtasks.exe).") from None
    except subprocess.TimeoutExpired:
        raise ErroRotina(f"O Agendador de Tarefas demorou demais para {acao}. Tente de novo.") from None
    except OSError as e:
        raise ErroRotina(f"Não consegui {acao}: {e}") from None


def _nome_nosso(nome):
    return re.fullmatch(re.escape(PREFIXO) + r"([01][0-9]|2[0-3])h([0-5][0-9])", nome)


def agendar(exe, horarios, argumentos=(), *, substituir=True, ajustar_energia=True):
    """Cria uma tarefa diária 'QT Radar HHhMM' por horário. Devolve os nomes criados.

    substituir: depois de criar, apaga as tarefas 'QT Radar ...' que não estão na lista nova.
    ajustar_energia: tenta deixar rodar também na bateria e logo que o PC ligar se perdeu o
    horário (melhor esforço; se o Windows recusar, a tarefa continua criada)."""
    _exigir_windows()
    horas = validar_horarios(horarios)
    linha = linha_comando(exe, argumentos)
    criadas = []
    for h in horas:
        nome = nome_tarefa(h)
        r = _schtasks(["/Create", "/TN", nome, "/TR", linha, "/SC", "DAILY", "/ST", h, "/F"],
                      f"criar o agendamento das {h}")
        if r.returncode != 0:
            raise ErroRotina(f"Não consegui criar o agendamento das {h}. O Windows respondeu: "
                             f"{_resumo(r.stderr or r.stdout) or 'sem detalhes'}")
        criadas.append(nome)
        _log.info("Agendado %s", nome)
    if substituir:
        _remover_outras(criadas)
    if ajustar_energia:
        _ajustar_energia(criadas)
    return criadas


def _remover_outras(manter):
    try:
        antigas = [t["nome"] for t in listar_agendamentos() if t["nome"] not in manter]
    except ErroRotina as e:
        _log.warning("Não consegui conferir agendamentos antigos: %s", e)
        return
    for nome in antigas:
        if not _apagar(nome):
            _log.warning("Não consegui apagar o agendamento antigo %s", nome)


def _ajustar_energia(nomes):
    """Bateria e horário perdido. Os nomes são ASCII fixos, seguros entre aspas simples."""
    nomes = [n for n in nomes if _nome_nosso(n)]
    if not nomes:
        return False
    lista = ", ".join(f"'{n}'" for n in nomes)
    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "$ProgressPreference = 'SilentlyContinue'\n"
        f"foreach ($n in @({lista})) {{\n"
        "  $t = Get-ScheduledTask -TaskPath '\\' -TaskName $n\n"
        "  $t.Settings.DisallowStartIfOnBatteries = $false\n"
        "  $t.Settings.StopIfGoingOnBatteries = $false\n"
        "  $t.Settings.StartWhenAvailable = $true\n"
        "  $t.Settings.ExecutionTimeLimit = 'PT2H'\n"
        "  Set-ScheduledTask -InputObject $t | Out-Null\n"
        "}\n")
    ok = _powershell(script, TEMPO_AJUSTE)
    if not ok:
        _log.warning("Agendamentos criados, mas sem o ajuste de bateria (só rodam na tomada).")
    return ok


def ler_csv_schtasks(texto):
    """Linhas de 'schtasks /Query /FO CSV /NH' com o prefixo do QT Radar, por horário."""
    texto = str(texto or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    vistos, tarefas = set(), []
    for linha in csv.reader(io.StringIO(texto)):
        if not linha:
            continue
        nome = linha[0].strip().lstrip("\\")
        m = _nome_nosso(nome)
        if not m or nome in vistos:
            continue
        vistos.add(nome)
        tarefas.append({"nome": nome, "horario": f"{m[1]}:{m[2]}",
                        "proxima": linha[1].strip() if len(linha) > 1 else "",
                        "status": linha[2].strip() if len(linha) > 2 else ""})
    return sorted(tarefas, key=lambda t: (t["horario"] or "99:99", t["nome"]))


def listar_agendamentos():
    """[{nome, horario, proxima, status}] das tarefas do QT Radar."""
    _exigir_windows()
    r = _schtasks(["/Query", "/FO", "CSV", "/NH"], "consultar os agendamentos")
    saida = _decodificar(r.stdout)
    if r.returncode != 0 and not saida.strip():
        raise ErroRotina("Não consegui consultar os agendamentos. O Windows respondeu: "
                         f"{_resumo(r.stderr) or 'sem detalhes'}")
    if r.returncode != 0:
        _log.warning("schtasks /Query terminou com código %s: %s", r.returncode, _resumo(r.stderr))
    return ler_csv_schtasks(saida)


def _apagar(nome):
    if not _nome_nosso(nome):
        raise ErroRotina("A tarefa não corresponde ao padrão do QT Radar.")
    r = _schtasks(["/Delete", "/TN", nome, "/F"], f"apagar o agendamento {nome}")
    if r.returncode != 0:
        _log.warning("Falha ao apagar %s: %s", nome, _resumo(r.stderr or r.stdout))
        return False
    _log.info("Agendamento apagado: %s", nome)
    return True


def desagendar():
    """Apaga só as tarefas 'QT Radar ...'. Devolve quantas apagou."""
    _exigir_windows()
    apagadas, falhas = 0, []
    for t in listar_agendamentos():
        if _apagar(t["nome"]):
            apagadas += 1
        else:
            falhas.append(t["nome"])
    if falhas:
        raise ErroRotina(f"Apaguei {apagadas} agendamento(s), mas não consegui apagar: {', '.join(falhas)}. "
                         "Abra o Agendador de Tarefas do Windows e apague manualmente.")
    return apagadas


# ------------------------------------------------------------------- aviso

def _xml(texto, limite):
    """Texto para XML só com ASCII: acentos, emojis e aspas viram referências numéricas.

    Sem aspas simples nem caracteres de fora do ASCII, o XML pode ir entre aspas simples
    no PowerShell sem risco (o PowerShell também trata ' ' como aspas)."""
    s = "".join(c for c in str(texto or "")
                if c in "\t\n" or (ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF and c not in "\ufffe\uffff"))
    s = s.strip()[:limite]
    return html.escape(s, quote=True).encode("ascii", "xmlcharrefreplace").decode("ascii")


def _uri_arquivo(caminho):
    p = PureWindowsPath(str(caminho))
    if not p.is_absolute():
        p = PureWindowsPath(os.path.abspath(str(caminho)))
    return p.as_uri()  # ValueError se não for caminho completo do Windows


def xml_aviso(titulo, texto, uri=None, botao="Abrir painel"):
    clique = acoes = ""
    if uri:
        u = _xml(uri, 2000)
        clique = f' activationType="protocol" launch="{u}"'
        acoes = (f'<actions><action content="{_xml(botao, 40)}" activationType="protocol" '
                 f'arguments="{u}"/></actions>')
    return (f'<toast duration="long"{clique}><visual><binding template="ToastGeneric">'
            f"<text>{_xml(titulo, 100)}</text><text>{_xml(texto, 300)}</text>"
            f"</binding></visual>{acoes}</toast>")


def script_aviso(xml):
    if "'" in xml or not xml.isascii():
        raise ValueError("XML do aviso precisa ser ASCII sem aspas simples")
    return (
        "$ErrorActionPreference = 'Stop'\n"
        "$ProgressPreference = 'SilentlyContinue'\n"
        "try {\n"
        "  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] | Out-Null\n"
        "  [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, "
        "ContentType = WindowsRuntime] | Out-Null\n"
        "  $doc = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        f"  $doc.LoadXml('{xml}')\n"
        "  $aviso = New-Object Windows.UI.Notifications.ToastNotification $doc\n"
        f"  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID_POWERSHELL}')"
        ".Show($aviso)\n"
        "} catch {\n"
        "  [Console]::Error.WriteLine($_.Exception.Message)\n"
        "  exit 1\n"
        "}\n")


def notificar(titulo, texto, arquivo_para_abrir=None):
    """Aviso no canto da tela do Windows. Com arquivo, o clique tenta abri-lo (file:///).

    Nunca levanta erro: falhas vão para o log. Fora do Windows não faz nada (devolve False)."""
    if not _e_windows():
        return False
    try:
        uri = None
        if arquivo_para_abrir:
            try:
                uri = _uri_arquivo(arquivo_para_abrir)
            except ValueError as e:
                _log.warning("Aviso sem clique (caminho inválido): %s", e)
        script = script_aviso(xml_aviso(limpar(titulo, True), limpar(texto, True), uri))
    except Exception as e:  # noqa: BLE001  aviso é opcional, nunca derruba a busca
        _log.warning("Aviso não montado: %s", e)
        return False
    return _powershell(script, TEMPO_AVISO)


# ------------------------------------------------------------- diagnóstico

def _linha(v, limite=300):
    s = "".join(c if c.isprintable() else " " for c in str("" if v is None else v))
    return " ".join(s.split())[:limite]


def _nome_sistema():
    try:
        nome, versao = platform.system(), platform.version()
        if nome == "Windows":
            build = versao.rsplit(".", 1)[-1]
            rel = "11" if platform.release() in ("10", "11") and build.isdigit() and int(build) >= 22000 \
                else platform.release()
            nome = f"Windows {rel}"
        else:
            nome = f"{nome} {platform.release()}"
        modo = "QT_Radar.exe" if getattr(sys, "frozen", False) else "código-fonte"
        return (f"{nome} (versão {versao}, {platform.machine() or '?'}) | Python "
                f"{platform.python_version()} | {modo}")
    except Exception:  # noqa: BLE001
        return sys.platform


def _linhas_motivos(motivos, linha):
    if not motivos:
        return ["  (nenhum)"]
    if isinstance(motivos, dict):
        pares = sorted(motivos.items(), key=lambda kv: -kv[1] if isinstance(kv[1], int) else 0)
    else:
        pares = [(m[0], m[1]) if isinstance(m, (list, tuple)) and len(m) == 2 else (m, None)
                 for m in motivos]
    linhas = [f"  - {linha(k)}" + ("" if n is None else f": {linha(n, 20)}") for k, n in pares[:40]]
    if len(pares) > 40:
        linhas.append(f"  ... e mais {len(pares) - 40}")
    return linhas


def _linhas_testes(diagnostico, linha):
    linhas = []
    for d in diagnostico or ():
        if isinstance(d, dict):
            nome, ok, det = d.get("nome"), d.get("ok"), d.get("detalhe")
        elif isinstance(d, (list, tuple)) and len(d) >= 3:
            nome, ok, det = d[0], d[1], d[2]
        else:
            nome, ok, det = d, None, ""
        marca = "OK  " if ok is True else "ERRO" if ok is False else "--  "
        linhas.append(f"  {marca}  {linha(nome, 80)}" + (f": {linha(det)}" if det not in (None, "") else ""))
    return linhas or ["  (não executado)"]


def _linhas_extras(extras, linha):
    if not extras:
        return []
    pares = extras.items() if isinstance(extras, dict) else (
        e if isinstance(e, (list, tuple)) and len(e) == 2 else (e, None) for e in extras)
    return ["", "Extras:"] + [f"  {linha(k, 60)}" + ("" if v is None else f": {linha(v)}")
                              for k, v in pares]


def texto_diagnostico(versao, plataforma, motivos, diagnostico, extras=None, *, segredos=(), agora=None):
    """Bloco de texto simples para colar no suporte. Senhas, tokens e a pasta do usuário saem ocultos."""
    agora = (agora or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if isinstance(segredos, str):
        segredos = [segredos]
    proprios = {v for s in segredos or () if s for v in _variantes(str(s))}

    def linha(valor, limite=300):
        # Ocultar antes de cortar evita deixar um prefixo do segredo ao final da linha.
        return _linha(limpar(valor, True, extras=proprios), limite)

    linhas = [
        "=== QT Radar | diagnóstico (senhas e tokens aparecem como ****) ===",
        f"Programa: QT Radar {linha(versao, 20)} | {linha(plataforma, 40)}",
        f"Sistema: {_nome_sistema()}",
        f"Hora UTC: {agora:%Y-%m-%d %H:%M:%S} | relógio do computador: {agora.astimezone():%d/%m/%Y %H:%M:%S %z}",
        "",
        "Motivos:",
        *_linhas_motivos(motivos, linha),
        "",
        "Teste da conexão:",
        *_linhas_testes(diagnostico, linha),
        *_linhas_extras(extras, linha),
        "=== fim ===",
    ]
    return limpar("\n".join(linhas), ocultar_pasta_usuario=True, extras=proprios)


def _crlf(texto):
    return str(texto or "").replace("\r\n", "\n").replace("\n", "\r\n")


def copiar_area_transferencia(texto):
    """Copia o texto (com acentos) para colar com Ctrl+V. True se deu certo; só no Windows."""
    if not _e_windows():
        return False
    texto = _crlf(texto)
    dados = codecs.BOM_UTF16_LE + texto.encode("utf-16-le", "replace")
    try:
        r = _rodar([_sistema("clip.exe")], TEMPO_CLIP, entrada=dados)
        if r.returncode == 0:
            return True
        _log.warning("clip.exe falhou (código %s): %s", r.returncode, _resumo(r.stderr))
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        _log.warning("clip.exe não rodou: %s", e)
    b64 = base64.b64encode(texto.encode("utf-8", "replace")).decode("ascii")
    if len(b64) > 11000:  # a linha de comando do Windows tem limite de 32767 caracteres
        return False
    return _powershell("Set-Clipboard -Value ([Text.Encoding]::UTF8.GetString("
                       f"[Convert]::FromBase64String('{b64}')))", TEMPO_CLIP)


# ------------------------------------------------------------------- trava

@functools.lru_cache(maxsize=1)
def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetExitCodeProcess.restype = wintypes.BOOL
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k.GetProcessTimes.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def _abrir_processo(pid):
    """Handle do processo, ou None com o código de erro do Windows."""
    import ctypes
    h = _kernel32().OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    return (h, 0) if h else (None, ctypes.get_last_error())


def _criacao(h):
    import ctypes
    from ctypes import wintypes
    t = [wintypes.FILETIME() for _ in range(4)]
    if not _kernel32().GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
        return None
    return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime


def _criacao_processo(pid):
    """Momento de criação do processo (Windows), para não confundir PID reaproveitado."""
    if os.name != "nt":
        return None
    try:
        h, _ = _abrir_processo(pid)
        if not h:
            return None
        try:
            return _criacao(h)
        finally:
            _kernel32().CloseHandle(h)
    except Exception:  # noqa: BLE001
        return None


def _processo_vivo(pid, criado=None):
    if pid == os.getpid():
        return True
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True  # existe, mas é de outro usuário
        return True
    # No Windows, os.kill(pid, 0) mandaria Ctrl+C. Consulta pelo sistema.
    try:
        import ctypes
        from ctypes import wintypes
        h, erro = _abrir_processo(pid)
        if not h:
            return erro == 5  # acesso negado: existe, de outro usuário
        try:
            codigo = wintypes.DWORD()
            if _kernel32().GetExitCodeProcess(h, ctypes.byref(codigo)) and codigo.value != 259:
                return False  # 259 = ainda rodando
            # Criação diferente: o número foi reaproveitado por outro programa.
            return not (criado and _criacao(h) not in (None, criado))
        finally:
            _kernel32().CloseHandle(h)
    except Exception:  # noqa: BLE001  na dúvida, considera vivo; a validade de 2 h resolve
        return True


def _ficha(bruto):
    try:
        d = json.loads(bruto.decode("utf-8"))
        return d if isinstance(d, dict) else None
    except (ValueError, AttributeError):
        return None


def _data(v):
    try:
        d = datetime.fromisoformat(str(v))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _ler(caminho):
    try:
        return caminho.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        return b""


def _apagar_ficha(caminho):
    """Apaga a ficha. No Windows, insiste um pouco se outro programa estiver lendo o arquivo."""
    for _ in range(5):
        try:
            caminho.unlink()
            return
        except PermissionError:
            time.sleep(0.02)
        except OSError:
            return


def _bloquear_arquivo(fd):
    """Trava nativa de tentativa única, liberada pelo sistema se o processo cair."""
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Trava:
    """Trava nativa e ficha compatível com as versões anteriores.

    O arquivo .guard é permanente. O bloqueio dura apenas enquanto seu descritor está aberto.
    Assim uma rodada demorada não perde a exclusividade por causa do relógio.
    A ficha com "guarda" foi escrita por quem segurava o .guard. Se o .guard está livre, ela é sobra
    (no Windows, apagar falha se alguém estiver lendo) e não pode prender o programa por 2 horas.
    """

    def __init__(self, pasta, validade=VALIDADE_TRAVA):
        self.caminho = Path(pasta) / NOME_TRAVA
        self.validade = validade
        self.ficha = None
        self._guard = None

    def _idade(self, info):
        inicio = _data(info.get("inicio")) if info else None
        if inicio is None:
            try:
                inicio = datetime.fromtimestamp(self.caminho.stat().st_mtime, timezone.utc)
            except OSError:
                return None
        return max(datetime.now(timezone.utc) - inicio, timedelta(0))

    def velha(self, bruto):
        """Trava abandonada: mais velha que a validade, PID que não existe ou arquivo ilegível antigo."""
        info = _ficha(bruto)
        if info and info.get("guarda") is True:
            return True
        idade = self._idade(info)
        if idade is None:
            return False
        if idade > self.validade:
            return True
        pid = info.get("pid") if info else None
        if not isinstance(pid, int) or isinstance(pid, bool) or not 0 < pid < 2**31:
            return idade > timedelta(seconds=30)  # pode estar sendo escrita agora
        return not _processo_vivo(pid, info.get("criado"))

    def _mensagem(self, bruto):
        inicio = _data((_ficha(bruto or b"") or {}).get("inicio"))
        quando = f" desde {inicio.astimezone():%d/%m às %H:%M}" if inicio else ""
        return (f"O QT Radar já está rodando{quando}. Espere essa busca terminar (ou feche a outra "
                "janela do QT Radar) e tente de novo em alguns minutos.")

    def adquirir(self):
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        # Serializa também a retomada de fichas abandonadas entre duas novas execuções.
        if self._guard is not None:
            raise JaEmExecucao(self._mensagem(_ler(self.caminho)), self.caminho)
        guard = self.caminho.with_name(self.caminho.name + ".guard")
        fd = os.open(guard, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                _bloquear_arquivo(fd)
            except OSError as e:
                if e.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                raise JaEmExecucao(self._mensagem(_ler(self.caminho)), self.caminho) from None
            self._registrar()
            self._guard = fd
            return self
        finally:
            if self._guard is None:
                os.close(fd)

    def _registrar(self):
        ficha = {"pid": os.getpid(), "inicio": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "criado": _criacao_processo(os.getpid()), "marca": uuid.uuid4().hex, "guarda": True}
        bruto = None
        for tentativa in (1, 2):
            try:
                fd = os.open(self.caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                bruto = _ler(self.caminho)
                if bruto is None:
                    continue  # sumiu agora: tenta criar de novo
                if tentativa == 1 and self.velha(bruto):
                    if _ler(self.caminho) == bruto:  # ninguém mexeu desde a leitura
                        with suppress(FileNotFoundError):
                            self.caminho.unlink()
                        _log.info("Trava antiga retomada.")
                    continue
                break
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as h:
                    json.dump(ficha, h)
            except OSError:
                with suppress(OSError):
                    self.caminho.unlink()
                raise
            self.ficha = ficha
            return
        raise JaEmExecucao(self._mensagem(bruto), self.caminho)

    def liberar(self):
        """Apaga a trava só se ainda for nossa (outra execução pode tê-la retomado)."""
        if self._guard is None:
            return
        try:
            bruto = _ler(self.caminho)
            if bruto and (_ficha(bruto) or {}).get("marca") == self.ficha["marca"]:
                _apagar_ficha(self.caminho)
        finally:
            os.close(self._guard)
            self._guard = self.ficha = None


def _adquirir_com_espera(t, espera, cancelar):
    """Tenta por até `espera` segundos. Sem espera, uma tentativa só, com o erro dela."""
    limite = time.monotonic() + max(0.0, float(espera or 0))
    while True:
        try:
            return t.adquirir()
        except (JaEmExecucao, PermissionError):  # no Windows, a ficha sendo apagada dá PermissionError
            resta = limite - time.monotonic()
            if resta <= 0 or (cancelar is not None and cancelar.is_set()):
                raise
            pausa = min(PASSO_TRAVA, resta)
            if cancelar is None:
                time.sleep(pausa)
            elif cancelar.wait(pausa):
                raise


@contextmanager
def trava(pasta, validade=VALIDADE_TRAVA, espera=0, cancelar=None):
    """with trava(pasta): ... impede duas buscas ao mesmo tempo (JaEmExecucao na segunda).

    espera: por até quantos segundos insistir antes do JaEmExecucao. Zero é uma tentativa só.
    cancelar: threading.Event. Se for acionado durante a espera, desiste com JaEmExecucao."""
    t = _adquirir_com_espera(Trava(pasta, validade), espera, cancelar)
    try:
        yield t
    finally:
        t.liberar()
