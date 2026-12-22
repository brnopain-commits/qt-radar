"""Componentes visuais do QT Radar. Desenhos vetoriais locais, sem serviços externos."""

from html import escape
import time

from PySide6.QtCore import QEvent, QLineF, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextLayout,
    QTextOption,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

ROXO = "#6541e6"
GIZ = "#f4f5fb"
INK = "#191b36"
MUDO = "#646a83"
BRANCO = "#ffffff"
VERDE = "#087657"
AMBAR = "#8a5c11"
FOTO_H = 92            # altura da foto no cartão
TROCA_S = 0.6          # depois de um cartão trocar de oferta, por quanto tempo os cliques nele não valem
ICONES = {
    "radar": '<circle cx="12" cy="12" r="9.5"/><circle cx="12" cy="12" r="5.8"/><path d="M12 12 21 3"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/><circle cx="7" cy="15" r="1.1" fill="currentColor"/>',
    "lista": '<rect x="3" y="3" width="18" height="18" rx="4"/><path d="M8 8h.1M8 12h.1M8 16h.1M12 8h5M12 12h5M12 16h5"/>',
    "agenda": '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18M7 14h2m3 0h1m3 0h1M7 17h2m3 0h1"/>',
    "conectar": '<path d="m9 11 2-2a4 4 0 0 1 5.7 5.7l-4.4 4.4a4 4 0 1 1-5.7-5.7l.4-.4"/><path d="m15 13-2 2a4 4 0 0 1-5.7-5.7l4.4-4.4a4 4 0 1 1 5.7 5.7l-.4.4" transform="translate(1 0)"/>',
    "ajuste": '<path d="M3 6h4m4 0h10M3 12h10m4 0h4M3 18h5m4 0h9"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
    "lupa": '<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/>',
    "seta": '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    "baixo": '<path d="m6 9 6 6 6-6"/>',
    "play": '<circle cx="12" cy="12" r="9.5"/><path d="m10 8.5 5.5 3.5-5.5 3.5Z" fill="currentColor"/>',
    "ok": '<path d="M4 12.5 9.5 18 20 6"/>',
    "mais": '<path d="M5 12h14M12 5v14"/>',
    "externo": '<path d="M13 4h7v7m0-7-10 10M9 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-4"/>',
    "pasta": '<path d="M3 8h18v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h5l3 4"/>',
    "tempo": '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    "relatorio": '<path d="M4 18V6m0 12h16M8 14l4-4 3 2 5-6M16 6h4v4"/>',
    "escudo": '<path d="M3.8 5.4 12 2l8.2 3.4v6.1c-.4 5-4.7 8.3-8.2 10-3.5-1.7-7.8-5-8.2-10zM8 12l3 3 5-6"/>',
    "erro": '<circle cx="12" cy="12" r="9.5"/><path d="M12 7v6m0 3v.3"/>',
    "repetir": '<path d="M4 9a8.5 8.5 0 1 1 1 8M4 4v6h6"/>',
    "arquivo": '<path d="M6 2h8l5 5v15H5V2h1m8 0v6h5M9 13h6m-6 4h6"/>',
    "shopee": '<g fill="#ee542d" stroke="none"><path d="M3 7h18l-1 13.2q-.1 1.8-2 1.8H6q-1.9 0-2-1.8z"/></g><path stroke="#ee542d" d="M8 9V6a4 4 0 0 1 8 0v3"/><path stroke="white" stroke-width="1.5" d="M15 11c-4.6-2.6-8 1.8-3 3.2 5.8 1.7 2.1 6.1-3 3.4"/>',
    "shopee_cinza": '<g fill="currentColor" stroke="none"><path d="M3 7h18l-1 13.2q-.1 1.8-2 1.8H6q-1.9 0-2-1.8z"/></g><path d="M8 9V6a4 4 0 0 1 8 0v3"/>',
    "ml": '<rect x="0" y="2" width="24" height="20" rx="6" fill="#ffdc25" stroke="none"/><g stroke="#263777" stroke-width="1.2"><path d="m2.8 11.5 5-3.1 3 .7 3-.6 7.4 3.2-5.8 5.1-2 .6-5.8-1.7z" fill="white"/><path d="m12 9-2.7 2.8c2 1.5 3.2-1.8 5.3.1l3 2.7m-2.2.9-1.4-1.3m-.7 2.5-1-1.1"/></g>',
}


def ico(nome, cor=ROXO, tamanho=20):
    desenho = ICONES[nome].replace("currentColor", cor)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
        f'stroke="{cor}" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.85">{desenho}</svg>'
    )
    px = QPixmap(tamanho * 3, tamanho * 3)
    px.fill(Qt.transparent)
    pintor = QPainter(px)
    QSvgRenderer(svg.encode()).render(pintor)
    pintor.end()
    px.setDevicePixelRatio(3)
    return QIcon(px)


def logo(tamanho=40):
    p = QPixmap(tamanho, tamanho)
    p.fill(Qt.transparent)
    g = QPainter(p)
    g.setRenderHint(QPainter.Antialiasing)
    grad = QLinearGradient(0, 0, tamanho, tamanho)
    grad.setColorAt(0, QColor("#9773ff"))
    grad.setColorAt(1, QColor("#5333da"))
    g.setBrush(grad)
    g.setPen(Qt.NoPen)
    g.drawRoundedRect(QRectF(0, 0, tamanho, tamanho), tamanho * 0.29, tamanho * 0.29)
    m = int(tamanho * 0.13)
    ico("radar", BRANCO, tamanho).paint(g, m, m, tamanho - m * 2, tamanho - m * 2)
    g.end()
    return QIcon(p)


def coluna(pai=None, margem=0, espaco=10):
    layout = QVBoxLayout(pai)
    layout.setContentsMargins(margem, margem, margem, margem)
    layout.setSpacing(espaco)
    return layout


def linha(*itens, espaco=10):
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(espaco)
    for x in itens:
        if x is None:
            layout.addStretch(1)
        elif isinstance(x, int):
            layout.addSpacing(x)
        elif isinstance(x, tuple):
            layout.addWidget(*x)
        elif isinstance(x, QWidget):
            layout.addWidget(x)
        else:
            layout.addLayout(x)
    return layout


def txt(texto, tamanho=14, cor=INK, peso=400, quebra=False):
    el = QLabel(str(texto))
    el.setTextFormat(Qt.PlainText)
    el.setStyleSheet(
        f"background:transparent;color:{cor};font-size:{tamanho}px;font-weight:{peso};border:none;"
    )
    el.setWordWrap(quebra)
    if quebra:
        el.setMinimumWidth(40)
        el.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return el


def botao(titulo, acao=None, estilo="neutral", icone=None, cor=None, tam=18):
    b = QPushButton(titulo)
    b.setObjectName(estilo)
    b.setCursor(Qt.PointingHandCursor)
    b.setMinimumHeight(38)
    if icone:
        b.setIcon(ico(icone, cor or (BRANCO if estilo in ("primary", "nav") else ROXO), tam))
        b.setIconSize(QSize(tam, tam))
    if acao:
        b.clicked.connect(lambda _=False: acao())
    b.setAutoDefault(False)
    return b


def bloco(margem=22, espaco=13):
    c = QFrame()
    c.setObjectName("card")
    return c, coluna(c, margem, espaco)


def dica(*linhas):
    """Dica com quebra automática. Escapa o texto: nome de produto não pode virar formatação."""
    linhas = [escape(str(t), quote=False) for t in linhas if t]
    return "<p>" + "<br>".join(linhas) + "</p>" if linhas else ""


class Curto(QLabel):
    """Texto em até N linhas, com reticências. text() continua devolvendo o texto inteiro."""

    def __init__(self, tamanho=12, cor=MUDO, peso=400, linhas=1, direita=False):
        super().__init__()
        self.linhas, self.cor, self.direita, self.sufixo = linhas, cor, direita, ""
        self.tamanho, self.peso = tamanho, peso
        self.setTextFormat(Qt.PlainText)
        self.estilo()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.ensurePolished()
        self.setFixedHeight(self.fontMetrics().lineSpacing() * linhas)

    def estilo(self):
        self.setStyleSheet(
            f"background:transparent;color:{self.cor};font-size:{self.tamanho}px;"
            f"font-weight:{self.peso};border:none;"
        )

    def escrever(self, texto, sufixo="", cor=None):
        """O sufixo nunca é cortado: em "Loja comprida… · Oficial", quem encolhe é a loja."""
        self.sufixo = sufixo if texto else ""
        if cor and cor != self.cor:
            self.cor = cor
            self.estilo()
        if self.text() != texto + self.sufixo:
            self.setText(texto + self.sufixo)
        self.update()

    def visivel(self):
        """As linhas como aparecem na tela."""
        self.ensurePolished()
        fm, largura = self.fontMetrics(), max(1, self.width())
        texto = self.text()
        resto = texto[: len(texto) - len(self.sufixo)] if self.sufixo else texto
        saida = []
        if self.linhas > 1:
            corpo = QTextLayout(resto, self.font())
            opcao = QTextOption()
            opcao.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
            corpo.setTextOption(opcao)
            corpo.beginLayout()
            for _ in range(self.linhas - 1):
                pedaco = corpo.createLine()
                if not pedaco.isValid():
                    break
                pedaco.setLineWidth(largura)
                fim = pedaco.textStart() + pedaco.textLength()
                saida.append(resto[pedaco.textStart() : fim].rstrip())
            corpo.endLayout()
            resto = resto[fim:] if saida else resto
        if resto:
            sobra = largura - (fm.horizontalAdvance(self.sufixo) if self.sufixo else 0)
            saida.append(fm.elidedText(resto, Qt.ElideRight, max(1, sobra)) + self.sufixo)
        return saida

    def paintEvent(self, event):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(QColor(self.cor))
        fm = self.fontMetrics()
        topo = (self.height() - fm.lineSpacing() * self.linhas) / 2 + fm.ascent()
        for i, pedaco in enumerate(self.visivel()):
            x = self.width() - fm.horizontalAdvance(pedaco) if self.direita else 0
            p.drawText(QPointF(x, topo + i * fm.lineSpacing()), pedaco)
        p.end()


class Foto(QLabel):
    """Quadro da foto. Sem foto, fundo cinza com um desenho discreto."""

    def __init__(self, altura, largura=None):
        super().__init__()
        self.url = ""
        self.tem_foto = False
        self.setAlignment(Qt.AlignCenter)
        self.setFixedHeight(altura)
        if largura:
            self.setFixedWidth(largura)
        else:
            self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.canto = None       # etiqueta presa ao canto superior direito
        self.limpar()

    def limpar(self):
        self.tem_foto = False
        self.setStyleSheet("background:#f1f2f8;border:none;border-radius:9px;")
        self.setPixmap(ico("shopee_cinza", "#cdd2e2", 26).pixmap(26, 26))

    def por(self, imagem):
        escala = self.devicePixelRatioF()
        lado = int((self.height() - 4) * escala)
        px = QPixmap.fromImage(imagem.scaled(lado, lado, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        px.setDevicePixelRatio(escala)
        self.tem_foto = True
        self.setStyleSheet(f"background:{BRANCO};border:none;border-radius:9px;")
        self.setPixmap(px)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.canto:
            self.canto.move(self.width() - self.canto.width() - 5, 5)


class Oferta(QFrame):
    """Uma oferta do radar: em pé no topo, deitada em Resultados. Recebe os textos prontos.

    pediu(ação, id): "abrir", "copiar", "postei", "desfazer" ou "porque" (clique no Copiar apagado).
    """

    pediu = Signal(str, str)

    def __init__(self, deitada=False):
        super().__init__()
        self.setObjectName("card")
        self.id = ""
        self.deitada = deitada
        self.foto = Foto(76, 76) if deitada else Foto(FOTO_H)
        self.novo = QLabel("NOVO")
        self.novo.setStyleSheet(
            f"background:{ROXO};color:{BRANCO};border:none;border-radius:7px;padding:0 6px;"
            "font-size:10px;font-weight:700;"
        )
        self.novo.setFixedHeight(18)
        self.selo = Curto(11, AMBAR, 600)
        self.nome = Curto(15 if deitada else 13, INK, 650, 1 if deitada else 2)
        self.prefixo = txt("", 11, MUDO)
        self.preco = txt("", 17, INK, 700)
        self.queda = txt("", 12, VERDE, 700)
        self.ganho = Curto(12, "#5733c7", 650, direita=deitada)
        self.nota = Curto(12 if deitada else 11, MUDO)
        self.loja = Curto(12 if deitada else 11, MUDO)
        self.idade = Curto(12 if deitada else 11, MUDO)
        self.b_abrir = botao("Abrir", lambda: self._pedir("abrir"), "primary")
        self.b_copiar = botao("Copiar", lambda: self._pedir("copiar"))
        self.b_postei = botao("✓ Já postei", self._postei, "postei")
        self.postei = ""          # o que o botão "Já postei" oferece: "", "marcar" ou "desfazer"
        self.trocou = float("-inf")
        for b in (self.b_abrir, self.b_copiar):
            b.setFixedHeight(30)
            b.setStyleSheet("padding:0 6px;font-size:13px;")
        self.b_copiar.installEventFilter(self)
        self._montar_deitada() if deitada else self._montar_em_pe()

    def _precos(self):
        return linha(self.prefixo, self.preco, None, self.queda, espaco=4)

    def _montar_em_pe(self):
        c = coluna(self, 12, 5)
        self.novo.setParent(self.foto)
        self.novo.adjustSize()
        self.foto.canto = self.novo
        for parte in (self.selo, self.foto, self.nome):
            c.addWidget(parte)
        self.preco.setFixedHeight(24)
        c.addLayout(self._precos())
        for parte in (self.ganho, self.nota, self.loja):
            c.addWidget(parte)
        # idade e "Já postei" dividem o mesmo espaço: nada muda de lugar quando ele copia
        self.b_postei.setFixedHeight(22)
        troca = QWidget()
        troca.setFixedHeight(22)
        self.pilha = QStackedLayout(troca)
        self.pilha.setContentsMargins(0, 0, 0, 0)
        moldura = QWidget()
        coluna(moldura, 0, 0).addWidget(self.idade, 0, Qt.AlignVCenter)
        self.pilha.addWidget(moldura)
        self.pilha.addWidget(self.b_postei)
        c.addWidget(troca)
        c.addLayout(linha((self.b_abrir, 1), (self.b_copiar, 1), espaco=6))

    def _montar_deitada(self):
        fora = QHBoxLayout(self)
        fora.setContentsMargins(14, 12, 14, 12)
        fora.setSpacing(14)
        fora.addWidget(self.foto, 0, Qt.AlignTop)
        meio = coluna(espaco=4)
        self.selo.setFixedHeight(18)
        meio.addLayout(linha(self.novo, (self.selo, 1), espaco=7))
        for parte in (self.nome, self.loja, self.idade):
            meio.addWidget(parte)
        self.nota.hide()
        fora.addLayout(meio, 1)
        lado = QWidget()
        lado.setMinimumWidth(176)
        caixa = coluna(lado, 0, 4)
        caixa.addLayout(linha(None, self.queda, self.prefixo, self.preco, espaco=5))
        caixa.addWidget(self.ganho)
        self.b_postei.setFixedHeight(30)
        for b, largura in ((self.b_abrir, 70), (self.b_copiar, 74)):
            b.setFixedWidth(largura)
        caixa.addLayout(linha(None, self.b_postei, self.b_abrir, self.b_copiar, espaco=6))
        fora.addWidget(lado, 0, Qt.AlignTop)

    def _pedir(self, acao):
        """O segundo clique de um duplo clique não pode valer para a oferta que acabou de entrar aqui."""
        if time.monotonic() - self.trocou >= TROCA_S:
            self.pediu.emit(acao, self.id)

    def _postei(self):
        self._pedir("desfazer" if self.postei == "desfazer" else "postei")

    def mostrar(self, d):
        """Preenche ou atualiza no lugar. d vem de desktop_qt.textos_oferta."""
        if self.id not in ("", d["id"]):
            self.trocou = time.monotonic()
            self.postei = ""
        self.id = d["id"]
        self.selo.escrever(d["selo"], cor=d["cor_selo"])
        self.novo.setVisible(d["novo"])
        self.nome.escrever(d["nome"])
        self.nome.setToolTip(dica(d["nome"]))
        self.prefixo.setText(d["prefixo"])
        self.prefixo.setVisible(bool(d["prefixo"]))
        self.preco.setText(d["preco"])
        self.queda.setText(d["queda"])
        self.queda.setVisible(bool(d["queda"]))
        self.queda.setToolTip(d["dica_queda"])
        self.ganho.escrever(d["ganho"])
        if self.deitada:
            self.loja.escrever("   ·   ".join(t for t in (d["loja"] + d["selo_loja"], d["nota"]) if t))
        else:
            self.loja.escrever(d["loja"], d["selo_loja"])
            self.nota.escrever(d["nota"])
        self.setToolTip(dica(*d["dica"]))
        self.b_abrir.setText("Abrir" if d["link"] else "Sem link")
        self.b_abrir.setEnabled(d["link"])
        self.b_abrir.setAccessibleName(f"Abrir oferta: {d['nome']}")
        self.b_copiar.setAccessibleName(f"Copiar mensagem: {d['nome']}")
        if self.foto.url != d["img"]:
            self.foto.url = d["img"]
            self.foto.limpar()
        self.renovar(d["idade"], d["impedimento"], d["postei"])

    def renovar(self, idade, impedimento, postei=""):
        """Só o que muda com o relógio e com os cliques: idade, Copiar e "Já postei"."""
        rotulo, ponto, visto = idade.partition(" · visto")  # sem espaço, encolhe "Em alta", nunca a idade
        self.idade.escrever(rotulo, ponto + visto)
        self.b_copiar.setEnabled(not impedimento)
        self.b_copiar.setToolTip(impedimento or "Copia nome, preço, link e o aviso de afiliado.")
        if self.postei and postei and postei != self.postei:
            self.trocou = time.monotonic()  # mesmo lugar, ação contrária
        self.postei = postei
        desfaz = postei == "desfazer"
        self.b_postei.setText("Desfazer" if desfaz else "✓ Já postei")
        self.b_postei.setToolTip(
            "Volta a mostrar esta oferta no topo." if desfaz else "Tira esta oferta do topo por 7 dias."
        )
        if self.deitada:
            self.b_postei.setVisible(bool(postei))
        else:
            self.pilha.setCurrentIndex(1 if postei else 0)

    def eventFilter(self, alvo, event):
        # botão apagado não avisa que foi clicado: explica o motivo em vez de não fazer nada
        if event.type() == QEvent.MouseButtonPress and not alvo.isEnabled():
            self._pedir("porque")
        return False


class Escolha(QComboBox):
    """Lista suspensa com a seta desenhada aqui: o estilo do app apaga a seta padrão."""

    def paintEvent(self, event):
        super().paintEvent(event)
        ico("baixo", MUDO, 16).paint(p := QPainter(self), self.width() - 30, (self.height() - 16) // 2, 16, 16)
        p.end()


class Recado(QFrame):
    """Aviso curto por cima da página, no alto. Fica fora do layout: nada muda de lugar quando ele aparece."""

    def __init__(self, pai):
        super().__init__(pai)
        self.setObjectName("recado")
        self.rotulo = QLabel()
        self.rotulo.setTextFormat(Qt.PlainText)
        self.rotulo.setWordWrap(True)
        self.acao = botao("", lambda: self.ao_clicar() if self.ao_clicar else None, "recado")
        self.acao.setFixedHeight(26)
        self.ao_clicar = None
        corpo = linha(self.rotulo, self.acao, espaco=12)
        corpo.setContentsMargins(16, 7, 12, 7)
        self.setLayout(corpo)
        self.hide()

    def mostrar(self, texto, acao="", ao_clicar=None):
        self.ao_clicar = ao_clicar
        self.rotulo.setText(texto)
        self.acao.setText(acao)
        self.acao.setVisible(bool(acao))
        self.show()
        self.encostar()
        self.raise_()

    def encostar(self):
        """No alto, à direita: não cobre o título da página nem os botões da oferta."""
        livre = self.parentWidget().width() - 110 - (self.acao.sizeHint().width() if self.acao.text() else 0)
        texto = self.rotulo.fontMetrics().horizontalAdvance(self.rotulo.text()) + 4
        self.rotulo.setFixedWidth(max(60, min(livre, texto)))
        self.layout().activate()
        self.adjustSize()
        self.move(max(8, self.parentWidget().width() - self.width() - 36), 14)


class Faixa(QWidget):
    """O feixe gira durante as buscas. O movimento não representa uma porcentagem."""

    def __init__(self, titulo, legenda):
        super().__init__()
        self.setFixedHeight(128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.angulo = 36
        self.relogio = QTimer(self)
        self.relogio.timeout.connect(self.girar)
        layout = coluna(self, 0, 5)
        layout.setContentsMargins(28, 0, 205, 0)
        layout.addStretch()
        layout.addWidget(txt(titulo, 28, BRANCO, 700))
        layout.addWidget(txt(legenda, 14, "#e4dfff", 400, True))
        layout.addStretch()

    def girar(self):
        self.angulo = (self.angulo - 3) % 360
        self.update()

    def atividade(self, ligado):
        if ligado:
            self.relogio.start(38)
        else:
            self.relogio.stop()
            self.angulo = 36
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(0, 0, w, h)
        recorte = QPainterPath()
        recorte.addRoundedRect(r, 19, 19)
        p.setClipPath(recorte)
        grad = QLinearGradient(0, 0, w, 40)
        grad.setColorAt(0, QColor("#3f27a3"))
        grad.setColorAt(0.48, QColor("#6540dc"))
        grad.setColorAt(1, QColor("#8061f5"))
        p.fillRect(r, grad)
        p.setPen(Qt.NoPen)
        for x in range(max(12, w - 346), w, 14):
            for y in range(7, h, 14):
                p.setBrush(QColor(255, 255, 255, max(0, int((x - w + 346) * 0.14))))
                p.drawEllipse(QPointF(x, y), 1, 1)
        p.translate(w - 117, 69)
        p.setPen(QPen(QColor(255, 255, 255, 53), 1))
        p.setBrush(Qt.NoBrush)
        for radius in (24, 47, 70, 95, 123, 153):
            p.drawEllipse(QPointF(), radius, radius)
        for angle in range(0, 360, 45):
            p.drawLine(QLineF.fromPolar(116, angle))
        balayage = QConicalGradient(0, 0, self.angulo)
        balayage.setColorAt(0, QColor(111, 255, 225, 135))
        balayage.setColorAt(0.21, QColor(118, 247, 216, 0))
        balayage.setColorAt(1, QColor(118, 247, 216, 0))
        p.setBrush(QBrush(balayage))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(), 94, 94)
        p.setPen(QPen(QColor("#8affda"), 1.8))
        p.drawLine(QLineF.fromPolar(94, self.angulo))
        p.setPen(Qt.NoPen)
        for x, y in [(0, 0), (45, -33), (-41, 24), (-62, -31), (71, 22)]:
            p.setBrush(QColor(150, 255, 225, 55))
            p.drawEllipse(QPointF(x, y), 9, 9)
            p.setBrush(QColor("#99ffdf") if x else QColor("white"))
            p.drawEllipse(QPointF(x, y), 3.9, 3.9)
        p.end()


CSS = """
* {font-family: 'Segoe UI';font-size:14px; color:#1c203a;}
QWidget#app, QScrollArea, QWidget#page {background:#f5f6fb;border:none;}
QWidget#nav {background:#16192e;}
QFrame#card {background:#ffffff;border:1px solid #e0e3ef;border-radius:17px;}
QFrame#tint {background:#f4f2ff;border:1px solid #e3ddff;border-radius:13px;}
QFrame#divider {background:#e9eaf0;max-height:1px;min-height:1px;border:none;}
QDialog, QMessageBox {background:#ffffff;}
QToolTip {background:#171932;color:white;border:none;padding:6px;}
QLabel {background:transparent;}
QPushButton {border:1px solid #dce0ed;border-radius:10px;background:white;color:#363754;
 padding:0 14px;font-size:14px;font-weight:600;}
QPushButton:hover {color:#5837d2;border-color:#bcb0fe;background:#f8f7ff;}
QPushButton:pressed {background:#e9e4ff;}
QPushButton:focus {border-color:#927bfd;}
QPushButton:disabled {background:#f2f3f8;color:#8f94ab;border-color:#e4e6f0;}
QPushButton#primary {background:#6541e6;color:white;border:none;font-weight:650;padding:0 22px;}
QPushButton#primary:hover {background:#5232cc;}
QPushButton#primary:pressed {background:#4522bb;}
QPushButton#primary:disabled {background:#ada5d7;color:white;}
QPushButton#nav {text-align:left;background:transparent;color:#ccd0e1;border:none;border-radius:10px;
 padding-left:14px;font-size:14px;font-weight:550;min-height:46px;}
QPushButton#nav:hover {background:#292e4c;color:white;}
QPushButton#nav:checked {background:#6541e6;color:white;font-weight:700;}
QPushButton#preview {background:#242943;border:1px solid #363c58;color:white;min-height:42px;}
QPushButton#preview:hover {background:#323957;}
QPushButton#text {color:#5d41d4;border:none;background:transparent;font-size:13px;padding:0 5px;}
QPushButton#text:hover {background:#f2edff;}
QPushButton#danger {color:#b63b4c;}
QFrame#recado {background:#171932;border:1px solid #3b4068;border-radius:12px;}
QFrame#recado QLabel {color:white;font-size:13px;font-weight:600;}
QPushButton#recado {background:#6541e6;color:white;border:none;border-radius:8px;padding:0 12px;font-size:13px;}
QPushButton#recado:hover {background:#7c5cf0;}
QPushButton#postei {background:#ece8ff;color:#5733c7;border:1px solid #cfc5fc;border-radius:8px;padding:0 8px;font-size:12px;}
QPushButton#postei:hover {background:#ded6ff;border-color:#ab98f8;}
QPushButton#store {border-radius:10px;min-height:41px;padding:0 16px;}
QPushButton#store:checked {background:#f3f0ff;color:#4927c2;border:1.5px solid #7654ed;}
QPushButton#chip {background:#f4f5fb;color:#4b526e;border:1px solid #eceef6;border-radius:13px;padding:0 11px;font-size:12px;}
QPushButton#chip:hover {background:#ece8ff;color:#5733c7;border-color:#cfc5fc;}
QPushButton#chip:checked {background:#ece8ff;color:#5733c7;border-color:#ab98f8;}
QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox {background:#fcfcff;border:1px solid #d9ddec;border-radius:10px;
 padding:0 12px;min-height:40px;selection-background-color:#6745e4;color:#171b35;font-size:14px;}
QComboBox::drop-down {border:none;width:30px;}
QLineEdit#query {font-size:16px;background:white;min-height:47px;padding:0 13px;}
QLineEdit:focus,QSpinBox:focus,QComboBox:focus,QDoubleSpinBox:focus {border:2px solid #8568ee;background:white;}
QLineEdit:disabled {background:#f6f7fb;color:#737998;}
QCheckBox {spacing:8px;color:#454a66;font-size:13px;}
QCheckBox::indicator {width:17px;height:17px;}
QProgressBar {height:5px;max-height:5px;background:#eceef6;border:none;border-radius:2px;}
QProgressBar::chunk {background:#7954ec;border-radius:2px;}
QScrollBar:vertical {background:transparent;width:9px;}
QScrollBar::handle:vertical {background:#cdd2e2;min-height:28px;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0px;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:none;}
"""
