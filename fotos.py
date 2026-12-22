"""Fotos dos produtos: baixa uma por vez, reduz para o cartão e guarda em cache.

Só fala com os servidores de imagem da Shopee, por HTTPS, sem seguir redirecionamento e sem enviar
credencial. Qualquer problema vira silêncio: o cartão funciona igual sem a foto.
"""

from collections import OrderedDict
from contextlib import suppress
import hashlib
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QSize, Qt, Signal
from PySide6.QtGui import QImage, QImageReader

import qt_radar as qt

LADO = 240                         # px do maior lado
TEMPO = 8                          # segundos, no total
MAXIMO = 2 * 1024 * 1024           # bytes baixados por foto
PIXELS = 40_000_000                # imagem minúscula em bytes, gigante depois de aberta
LIMITE_CACHE = 50 * 1024 * 1024
NOVA_TENTATIVA = 10 * 60           # segundos sem repetir uma URL que falhou
NA_MEMORIA = 200                   # fotos já abertas (cerca de 230 KB cada, no máximo)
FILA = 400
ESPERA_FIM = 0.3
FORMATOS = {"jpeg", "jpg", "png", "webp", "gif"}
_NOSSO = re.compile(r"[0-9a-f]{64}\.(?:jpg|png|parcial)")


def endereco_ok(url):
    """HTTPS em *.shopee.com.br ou *.susercontent.com, sem porta, usuário ou caractere estranho."""
    if not isinstance(url, str) or len(url) > 2048 or not re.fullmatch(r"https://[\x21-\x7e]+", url):
        return False
    try:
        u = urlsplit(url)
        host = (u.hostname or "").lower()
        return (not (u.username or u.password or u.port) and bool(re.fullmatch(r"[a-z0-9.-]+", host))
                and host.endswith((".shopee.com.br", ".susercontent.com")))
    except ValueError:
        return False


def reduzir(dados):
    """Bytes de uma imagem comum em QImage de até 240 px. None se não for imagem."""
    bruto = QByteArray(dados)
    fonte = QBuffer(bruto)
    fonte.open(QIODevice.ReadOnly)
    leitor = QImageReader(fonte)
    leitor.setDecideFormatFromContent(True)
    if not leitor.canRead() or bytes(leitor.format()).decode("ascii", "replace").lower() not in FORMATOS:
        return None
    tamanho = leitor.size()
    if not tamanho.isValid() or tamanho.isEmpty() or tamanho.width() * tamanho.height() > PIXELS:
        return None
    if max(tamanho.width(), tamanho.height()) > LADO:
        menor = tamanho.scaled(QSize(LADO, LADO), Qt.KeepAspectRatio)
        leitor.setScaledSize(menor.expandedTo(QSize(1, 1)))
    leitor.setAutoTransform(True)
    imagem = leitor.read()
    return None if imagem.isNull() else imagem


class Fotos(QObject):
    pronta = Signal(str, QImage)     # url, imagem com até 240 px

    def __init__(self, cache: Path, parent=None, abrir=None):
        """abrir(req, timeout=8) troca a rede nos testes. Devolve um objeto como o do urllib."""
        super().__init__(parent)
        self._cache = Path(cache)
        self._abrir = abrir
        self._trava = threading.Lock()
        self._fila = OrderedDict()
        self._memoria = OrderedDict()
        self._falhas = {}
        self._atual = ""
        self._fim = False
        self._tarefa = None
        self._ocupado = None          # bytes em disco, contados na primeira gravação

    # ------------------------------------------------------ chamados da janela

    def pedir(self, url: str) -> QImage | None:
        """A foto, se já está na memória. Senão devolve None e, se der certo, `pronta` avisa."""
        if not endereco_ok(url):
            return None
        with self._trava:
            if url in self._memoria:
                self._memoria.move_to_end(url)
                return QImage(self._memoria[url])
            if self._fim or url == self._atual or url in self._fila or len(self._fila) >= FILA:
                return None
            falhou = self._falhas.get(url)
            if falhou is not None and time.monotonic() - falhou < NOVA_TENTATIVA:
                return None
            self._fila[url] = True
            if self._tarefa is None:  # a thread só existe enquanto há fila
                self._tarefa = threading.Thread(target=self._trabalhar, name="qt-fotos", daemon=True)
                self._tarefa.start()
        return None

    def encerrar(self) -> None:
        """Volta em até 0,5 s, mesmo com um download preso. Depois disso nada é emitido."""
        with self._trava:
            self._fim = True
            self._fila.clear()
            tarefa = self._tarefa
        if tarefa is not None:
            tarefa.join(ESPERA_FIM)

    # ------------------------------------------------------------- na thread

    def _trabalhar(self):
        while True:
            with self._trava:
                self._atual = ""
                if self._fim or not self._fila:
                    self._tarefa = None
                    return
                url = self._atual = self._fila.popitem(last=False)[0]
            imagem = None
            with suppress(Exception):  # rede, disco ou arquivo ruim: o cartão segue sem foto
                imagem = self._obter(url)
            with self._trava:
                if self._fim:
                    self._tarefa = None
                    return
                self._lembrar(url, imagem)
            if imagem is not None:
                with suppress(RuntimeError):  # a janela já foi embora
                    self.pronta.emit(url, imagem)

    def _lembrar(self, url, imagem):
        if imagem is None:
            agora = time.monotonic()
            self._falhas = {u: t for u, t in self._falhas.items() if agora - t < NOVA_TENTATIVA}
            self._falhas[url] = agora
            return
        self._falhas.pop(url, None)
        self._memoria[url] = imagem
        while len(self._memoria) > NA_MEMORIA:
            self._memoria.popitem(last=False)

    def _obter(self, url):
        nome = hashlib.sha256(url.encode("ascii")).hexdigest()
        imagem = self._do_cache(nome)
        if imagem is None:
            dados = self._baixar(url)
            imagem = reduzir(dados) if dados else None
            if imagem is not None:
                with suppress(OSError):  # disco cheio ou pasta sem permissão: mostra sem guardar
                    self._guardar(nome, imagem)
        return imagem

    def _baixar(self, url):
        limite = time.monotonic() + TEMPO
        req = Request(url, headers={"Accept": "image/jpeg,image/png;q=0.9",  # noqa: S310 (endereco_ok)
                                    "User-Agent": "QT-Radar-BR/" + qt.VERSAO})
        abrir = self._abrir or build_opener(qt.SemRedirecionar()).open
        partes, total = [], 0
        with abrir(req, timeout=TEMPO) as f:
            if getattr(f, "status", 200) != 200 or f.geturl() != url:
                return None
            tamanho = str(f.headers.get("Content-Length") or "")
            if tamanho.isdigit() and int(tamanho) > MAXIMO:
                return None
            ler = getattr(f, "read1", f.read)  # read1 devolve o que chegou, sem esperar o bloco todo
            while parte := ler(64 * 1024):
                total += len(parte)
                if self._fim or total > MAXIMO or time.monotonic() > limite:
                    return None
                partes.append(parte)
        return b"".join(partes)

    # ----------------------------------------------------------------- cache

    def _do_cache(self, nome):
        for final in ("jpg", "png"):
            arquivo = self._cache / f"{nome}.{final}"
            try:
                imagem = reduzir(arquivo.read_bytes())
            except OSError:
                continue
            with suppress(OSError):
                if imagem is not None:
                    os.utime(arquivo)  # usada agora: é a última a ser apagada
                    return imagem
                arquivo.unlink()
        return None

    def _guardar(self, nome, imagem):
        dados = QByteArray()
        saida = QBuffer(dados)
        saida.open(QIODevice.WriteOnly)
        final = "png" if imagem.hasAlphaChannel() else "jpg"
        if not imagem.save(saida, final.upper(), -1 if final == "png" else 85):
            return
        conteudo = bytes(dados)
        self._cache.mkdir(parents=True, exist_ok=True)
        if self._ocupado is None or self._ocupado + len(conteudo) > LIMITE_CACHE:
            self._ocupado = self._abrir_espaco(len(conteudo))
        if self._ocupado + len(conteudo) > LIMITE_CACHE:
            return
        parcial = self._cache / f"{nome}.parcial"
        self._ocupado += len(conteudo)
        try:
            parcial.write_bytes(conteudo)
            parcial.replace(self._cache / f"{nome}.{final}")
        except OSError:
            with suppress(OSError):
                parcial.unlink()
            raise

    def _abrir_espaco(self, chegando):
        """Conta o cache e, se não couber, apaga as fotos mais antigas até sobrar 10%."""
        arquivos = []
        with os.scandir(self._cache) as pasta:
            for a in pasta:
                if _NOSSO.fullmatch(a.name) and a.is_file(follow_symlinks=False):
                    info = a.stat()
                    arquivos.append((info.st_mtime, info.st_size, a.path))
        total = sum(tam for _, tam, _ in arquivos)
        if total + chegando <= LIMITE_CACHE:
            return total
        for _, tam, caminho in sorted(arquivos):
            if total + chegando <= LIMITE_CACHE * 0.9:
                break
            with suppress(OSError):
                os.unlink(caminho)
                total -= tam
        return total
