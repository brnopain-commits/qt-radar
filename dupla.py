"""O "Já postei" valendo para mais de um computador, sem servidor e sem conta nova.

Os dois usam uma mesma pasta que o Google Drive ou o OneDrive já sincroniza. Cada computador escreve
só o próprio arquivo e lê os dos outros, então nunca há disputa de gravação. No arquivo vão o nome
que a pessoa escolheu, o número de cada produto e a hora: nem senha, nem link, nem preço.

A pasta pode ser lenta ou sumir (internet, Drive fechado): tudo acontece numa thread, e a marca
local continua valendo do mesmo jeito.
"""

from contextlib import suppress
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import threading
import uuid

from PySide6.QtCore import QObject, Signal

import mensagem
import qt_radar as qt
import rotina

INTERVALO = 10                     # segundos entre uma leitura e outra
SINAL_DE_VIDA = timedelta(minutes=30)  # regrava mesmo sem novidade, para o outro saber que está ligado
PREFIXO = "qt_radar_ja_postei_"
MAXIMO = 512 * 1024                # bytes por arquivo
COMPUTADORES = 10
ESPERA_FIM = 0.3
SEM_NOME = "A outra pessoa"
_ID = re.compile(r"[0-9a-f]{12}")
_ITEM = re.compile(r"[0-9]{1,20}")


def nome_limpo(v):
    """Nome curto, de uma linha. Vem de outro computador, então nada de caractere invisível."""
    limpo = "".join(c if c.isprintable() else " " for c in v) if isinstance(v, str) else ""
    return " ".join(limpo.split())[:20].strip()


def novo_id():
    return uuid.uuid4().hex[:12]


def _abrir(arquivo):
    """(id, dados) de um arquivo da pasta. ValueError se não for nosso ou estiver pela metade."""
    with arquivo.open("rb") as f:
        bruto = f.read(MAXIMO + 1)
    if len(bruto) > MAXIMO:
        raise ValueError("arquivo grande demais")
    d = qt.objeto(json.loads(bruto.decode("utf-8")))
    quem = str(d.get("id") or "")
    if d.get("versao") != 1 or not _ID.fullmatch(quem) or not isinstance(d.get("itens"), dict):
        raise ValueError("formato desconhecido")
    return quem, d


def _hora(v):
    """Para comparar datas de computadores diferentes. Data ruim conta como a mais antiga."""
    quando = mensagem.instante(v)
    return quando.timestamp() if quando else 0.0


def juntar(arquivos, meu_id, agora):
    """({item: {"nome", "quando"}}, nomes) do que os outros postaram. Marca repetida: vale a mais recente."""
    de_cada = {}
    for quem, d in arquivos:
        # o Drive cria "arquivo (1).json" quando se confunde: do mesmo computador, vale o mais novo
        if quem != meu_id and (quem not in de_cada or _hora(d.get("atualizado")) > _hora(de_cada[quem].get("atualizado"))):
            de_cada[quem] = d
    marcas = {}
    for d in de_cada.values():
        nome = nome_limpo(d.get("nome")) or SEM_NOME
        for item, quando in mensagem.recentes(d["itens"], agora).items():
            if _ITEM.fullmatch(item) and (item not in marcas or _hora(quando) > _hora(marcas[item]["quando"])):
                marcas[item] = {"nome": nome, "quando": quando}
    nomes = sorted({nome_limpo(d.get("nome")) or SEM_NOME for d in de_cada.values()})
    return marcas, nomes


class Dupla(QObject):
    mudou = Signal(dict)      # {item: {"nome": "Ana", "quando": ISO}}: só o que os OUTROS marcaram
    situacao = Signal(dict)   # {"fase": "desligada|ligando|ok|sem_pasta|erro", "nomes": ["Ana"]}

    def __init__(self, local: Path, parent=None, relogio=None):
        """local é <saida>/Shopee, onde mora o "Já postei" deste computador."""
        super().__init__(parent)
        self._local = Path(local)
        self._relogio = relogio or (lambda: datetime.now(qt.FUSO))
        self._trava = threading.Lock()
        self._acordar = threading.Event()
        self._config = None           # (pasta, nome, id) ou None
        self._fim = False
        self._tarefa = None
        self._bons = {}               # arquivo: (id, dados) da última leitura que deu certo
        self._marcas = {}
        self._dita = None

    # ------------------------------------------- chamados da janela, nunca bloqueiam

    def configurar(self, pasta: str, nome: str, meu_id: str) -> None:
        """Liga ou troca a pasta. Pasta vazia desliga."""
        with self._trava:
            self._config = (Path(pasta), nome_limpo(nome), meu_id) if pasta and _ID.fullmatch(meu_id or "") else None
            ligada, comecar = self._config is not None, self._config is not None and self._tarefa is None
            if comecar and not self._fim:
                self._tarefa = threading.Thread(target=self._trabalhar, name="qt-dupla", daemon=True)
                self._tarefa.start()
        self._dita = None
        self.situacao.emit({"fase": "ligando" if ligada else "desligada", "nomes": []})
        if not ligada:
            self._marcas = {}
            self.mudou.emit({})
        self._acordar.set()

    def agora(self) -> None:
        """Acabou de marcar ou desmarcar: publica já, sem esperar os 10 s."""
        self._acordar.set()

    def encerrar(self) -> None:
        """Publica o que faltar, se der tempo. Volta em até 0,3 s, mesmo com a pasta presa."""
        with self._trava:
            self._fim = True
            tarefa = self._tarefa
        self._acordar.set()
        if tarefa is not None:
            tarefa.join(ESPERA_FIM)

    # ------------------------------------------------------------------- na thread

    def _trabalhar(self):
        while True:
            self._acordar.clear()
            with self._trava:
                config, fim = self._config, self._fim
            if config is not None:
                try:
                    self._rodada(*config)
                except Exception as e:  # noqa: BLE001 - a dupla nunca derruba o programa
                    rotina.log().warning("dupla: %s", type(e).__name__)
                    self._dizer(config, "erro", [])
            if fim:
                return
            self._acordar.wait(INTERVALO)

    def _rodada(self, pasta, nome, meu_id):
        config = (pasta, nome, meu_id)
        if not pasta.is_dir():
            self._dizer(config, "sem_pasta", [])
            return
        agora = self._relogio()
        erro = False
        try:
            self._publicar(pasta, nome, meu_id, agora)
        except OSError as e:
            rotina.log().warning("dupla: não publicou (%s)", type(e).__name__)
            erro = True
        marcas, nomes = self._ler(pasta, meu_id, agora)
        with self._trava:
            if self._config != config:  # trocou a pasta no meio: esta leitura não vale mais
                return
        if marcas != self._marcas:
            self._marcas = marcas
            self._emitir(self.mudou, dict(marcas))
        self._dizer(config, "erro" if erro else "ok", nomes)

    def _publicar(self, pasta, nome, meu_id, agora):
        """Copia as marcas deste computador para a pasta. OSError ao ler as locais: não publica vazio."""
        itens = {k: v for k, v in mensagem.gravados(self._local, agora).items() if _ITEM.fullmatch(k)}
        arquivo = pasta / f"{PREFIXO}{meu_id}.json"
        with suppress(FileNotFoundError, ValueError):
            _, antes = _abrir(arquivo)
            quando = mensagem.instante(antes.get("atualizado"))
            em_dia = quando is not None and timedelta(0) <= agora - quando < SINAL_DE_VIDA
            if em_dia and antes["itens"] == itens and antes.get("nome") == nome:
                return
        qt.gravar(arquivo, json.dumps({"versao": 1, "id": meu_id, "nome": nome,
                                       "atualizado": agora.isoformat(timespec="seconds"), "itens": itens},
                                      ensure_ascii=False))

    def _ler(self, pasta, meu_id, agora):
        """Arquivo pela metade ou preso: vale a última leitura boa dele. Arquivo apagado: sai."""
        achados = sorted(pasta.glob(f"{PREFIXO}*.json"))[: COMPUTADORES * 3]
        bons = {}
        for arquivo in achados:
            try:
                bons[arquivo] = _abrir(arquivo)
            except (OSError, ValueError):
                if arquivo in self._bons:
                    bons[arquivo] = self._bons[arquivo]
        self._bons = bons
        return juntar(bons.values(), meu_id, agora)

    def _dizer(self, config, fase, nomes):
        with self._trava:
            if self._config != config:
                return
        nova = {"fase": fase, "nomes": nomes}
        if nova != self._dita:
            self._dita = nova
            self._emitir(self.situacao, dict(nova))

    def _emitir(self, sinal, dado):
        if not self._fim:
            with suppress(RuntimeError):  # a janela já foi embora
                sinal.emit(dado)
