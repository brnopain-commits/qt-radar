"""Janela persistente do QT Radar."""

import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCursor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QWidget,
)

import dupla as modulo_dupla
import execucao_qt
import fotos as modulo_fotos
import mensagem
import qt_radar as qt
import rotina
from execucao_qt import (
    CANAIS,
    GRUPOS,
    Tarefa,
    ler_painel,
    local,
    preparar_log,
    tem_shopee,
    temas,
)
from verificacao import DIAS_VERIFICAR
from visual_qt import (
    AMBAR,
    BRANCO,
    CSS,
    INK,
    MUDO,
    ROXO,
    VERDE,
    Curto,
    Escolha,
    Faixa,
    Oferta,
    Recado,
    bloco,
    botao,
    coluna,
    ico,
    linha,
    logo,
    txt,
)

COLUNAS = 6            # máximo de cartões por linha no topo
CARTAO_W = 190         # largura mínima de um cartão de oferta
ESPACO = 12            # espaço entre cartões
MENU_W = 206           # largura do menu lateral (ver menu_lateral)
BARRA_W = 9            # largura da barra de rolagem (ver CSS)
VIGIA_S = 30           # de quanto em quanto tempo a janela confere arquivos gravados por outro processo
SEGURAR_S = 120        # tempo máximo segurando a lista nova com o mouse em cima
NOVO_MIN = 30          # por quantos minutos o selo NOVO fica na oferta
RADAR = "Radar"        # canal "Radar automático" em Resultados
LARANJA = "#bd6518"    # avisos


def apagar_itens(layout, inicio=0):
    """Remove widgets e sub-layouts a partir de uma posição, já fora da árvore de widgets."""
    while layout.count() > inicio:
        item = layout.takeAt(inicio)
        if item.widget():
            widget = item.widget()
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout():
            apagar_itens(item.layout())


def ordem_destaque(x):
    """Mesma ordem do motor (qt_radar.chave_ranking), usada só quando não há snapshot:
    Priorizar primeiro; dentro dele, maior queda; depois nível de confiança e pontos."""
    prioritaria = x.get("triagem") == "Priorizar"
    return (
        not prioritaria,
        -(x.get("queda") or 0) if prioritaria else 0,
        qt.NIVEL_ORDEM.get(x["confianca"]["nivel"], 1),
        -(x["confianca"].get("pontos") or 0),
    )


def chave_oferta(x):
    """O itemId. "ref" muda quando o anúncio ganha variação, então só serve sem "id"."""
    return str(x.get("id") or x.get("ref") or x.get("link") or x.get("nome") or "")


def instante(valor):
    """Data/hora do snapshot (ISO). Sem fuso, assume o fuso de Brasília."""
    try:
        dt = datetime.fromisoformat(str(valor))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=qt.FUSO)


def plural(n, um, varios):
    return f"1 {um}" if n == 1 else f"{n} {varios}"


def quando_txt(quando, agora):
    """"às 14:32" para hoje; "em 20/12 às 14:32" para outro dia."""
    mesmo_dia = quando.astimezone(qt.FUSO).date() == agora.astimezone(qt.FUSO).date()
    return f"às {quando:%H:%M}" if mesmo_dia else f"em {quando:%d/%m} às {quando:%H:%M}"


def idade_txt(visto, agora, postado=""):
    """"visto há 12 min". O segundo pedaço só aparece em Resultados, para quem já foi postado."""
    if postado:
        return "   ·   ".join(filter(None, (idade_txt(visto, agora), postado)))
    quando = instante(visto)
    if quando is None:
        return ""
    minutos = int((agora - quando).total_seconds() // 60)
    if minutos < -1 or minutos >= 24 * 60:
        return f"visto em {quando:%d/%m} às {quando:%H:%M}"
    if minutos < 1:
        return "visto agora"
    horas, resto = divmod(minutos, 60)
    if not horas:
        return f"visto há {minutos} min"
    return f"visto há {horas} h" + (f" {resto} min" if resto else "")


def idade_da_oferta(x, agora, postado=""):
    idade = idade_txt(x.get("visto"), agora, postado)
    return f"{qt.EM_ALTA} · {idade}" if x.get("em_alta") and idade else idade


def recente(valor, agora, minutos):
    quando = instante(valor)
    return quando is not None and timedelta(minutes=-1) <= agora - quando < timedelta(minutes=minutos)


def selo_txt(x, agora):
    """(texto, cor). Só diz que houve queda com o selo de verificacao.py."""
    if x["confianca"].get("nivel") == "verificada":
        return "Queda verificada", VERDE
    if x.get("variantes"):
        return "Preço varia por opção", AMBAR
    hoje = agora.astimezone(qt.FUSO).date().isoformat()
    dias = {str(h[0]) for h in x.get("hist") or [] if isinstance(h, (list, tuple)) and h and str(h[0]) < hoje}
    if len(dias) >= DIAS_VERIFICAR:
        return "A conferir", AMBAR
    return f"A conferir · {len(dias)} de {DIAS_VERIFICAR} dias", AMBAR


def textos_oferta(x, agora, impedimento="", postei="", postado=""):
    """Tudo que uma oferta mostra, já em texto. Sem consulta e sem conta nova."""
    selo, cor = selo_txt(x, agora)
    verificado = x["confianca"].get("nivel") == "verificada"
    ganho = x.get("ganho_txt") or ""
    if ganho:
        taxa = str(x.get("comissao_txt") or "")
        if "," in taxa:
            taxa = taxa.replace("0%", "%")  # "8,50%" vira "8,5%" para caber no cartão
        ganho = f"Você ganha ~{ganho}" + (f" ({taxa})" if taxa else "")
    vendas = x.get("vendas")
    nota = " · ".join(filter(None, (
        f"★ {x['nota_txt']}" if x.get("nota_txt") else "",
        f"{vendas:,} vendidos".replace(",", ".") if type(vendas) is int and vendas > 0 else "",
    )))
    motivos = [str(m) for m in qt.lista(x["confianca"].get("motivos"))]
    if x.get("desconto_txt"):
        motivos.append(f"Desconto de {x['desconto_txt']}: anunciado pela loja, não confirmado.")
    if x.get("tema"):
        motivos.append(f"Tema: {x['tema']}")
    if x.get("em_alta"):
        motivos.append("Lista de produtos com melhor desempenho, segundo a Shopee. Não quer dizer que o preço caiu.")
    return {
        "id": chave_oferta(x),
        "selo": selo,
        "cor_selo": cor,
        "novo": bool(x.get("nova")) and recente(x.get("novo_em"), agora, NOVO_MIN),
        "nome": str(x.get("nome") or "Produto"),
        "prefixo": "a partir de" if x.get("variantes") else "",
        "preco": str(x.get("preco_txt") or ""),
        "queda": f"-{x['queda_txt']}" if x.get("queda_txt") else "",
        "dica_queda": "Queda verificada" if verificado else "Queda a conferir no carrinho",
        "ganho": ganho,
        "nota": nota,
        "loja": str(x.get("loja") or ""),
        "selo_loja": f" · {x['selo_loja']}" if x.get("selo_loja") else "",
        "idade": idade_da_oferta(x, agora, postado),
        "dica": motivos,
        "link": bool(x.get("link")),
        "img": str(x.get("img") or ""),
        "impedimento": impedimento,
        "postei": postei,
    }


def contagem(proxima, agora):
    """"em 01:32", ou "em instantes" quando a hora já passou ou não veio."""
    quando = instante(proxima)
    resta = int((quando - agora).total_seconds()) if quando else 0
    if resta <= 0:
        return "em instantes"
    horas, resto = divmod(resta, 3600)
    return f"em {horas}:{resto // 60:02}:{resto % 60:02}" if horas else f"em {resto // 60:02}:{resto % 60:02}"


def aviso_do_radar(estado, agora):
    """Frase para quando o radar está parado por um motivo que ele precisa conhecer."""
    if estado.get("fase") == "sem_conta":
        return "O radar está parado: falta conectar a sua conta da Shopee."
    if estado.get("fase") != "esperando":
        return ""
    quando = instante(estado.get("proxima"))
    volta = quando_txt(quando, agora) if quando and quando > agora else "em instantes"
    return {
        "limite": f"A Shopee pediu uma pausa nas consultas. O radar volta {volta}.",
        "falhas": f"A Shopee não está respondendo direito. O radar tenta de novo {volta}.",
        "acesso": f"A Shopee recusou o acesso da sua conta. Confira em Conexões. O radar tenta de novo {volta}.",
    }.get(estado.get("motivo"), "")


def andamento_do_radar(estado, visita, agora):
    """(começo, fim) da linha de andamento: o que o radar faz agora e quando vem o próximo tema."""
    fase = estado.get("fase")
    tema = str(estado.get("tema") or "")
    if fase == "visitando":
        return (f"Olhando {tema}…" if tema else "Consultando a oferta na Shopee…"), ""
    if fase == "pausado":
        return "O radar espera a sua consulta terminar", ""
    if fase == "ocupado":
        return "Outra consulta do QT Radar está em andamento", "tento de novo " + contagem(estado.get("proxima"), agora)
    if fase == "esperando" and estado.get("motivo") not in ("limite", "falhas", "acesso"):
        comeco = ""
        if visita.get("estado") == "falhou":
            erro = visita.get("erro") if isinstance(visita.get("erro"), dict) else {}
            if erro.get("codigo") in ("arquivo", "interno"):  # problema deste computador, não da Shopee
                comeco = str(erro.get("mensagem") or "").rstrip(".")
            elif visita.get("tema"):
                comeco = f"{visita['tema']} não respondeu, volto nele depois"
        return comeco, "próximo tema " + contagem(estado.get("proxima"), agora)
    return "", ""


def configurar(app):
    app.setApplicationName("QT Radar")
    app.setStyle("Fusion")
    app.setStyleSheet(CSS)
    app.setWindowIcon(logo(128))


def icone(nome, cor=ROXO, tam=22):
    imagem = txt("")
    imagem.setPixmap(ico(nome, cor, tam).pixmap(QSize(tam, tam)))
    imagem.setFixedSize(tam, tam)
    return imagem


def campo(valor="", dica="", senha=False):
    e = QLineEdit()
    e.setPlaceholderText(dica)
    e.setMaxLength(2048)
    if senha:
        e.setEchoMode(QLineEdit.Password)
    else:
        e.setClearButtonEnabled(True)
    e.setText(valor)
    return e


def titulo_pagina(titulo, legenda):
    cab = coluna(espaco=4)
    cab.addWidget(txt(titulo, 26, INK, 700))
    cab.addWidget(txt(legenda, 14, MUDO, 400, True))
    return cab


def dialogo(pai, titulo, dica):
    janela = QDialog(pai)
    janela.setMinimumWidth(456)
    janela.setWindowTitle("QT Radar")
    tela = coluna(janela, 26, 13)
    tela.addWidget(txt(titulo, 21, INK, 700))
    tela.addWidget(txt(dica, 14, MUDO, 400, True))
    return janela, tela


def fechar_dialogo(tela, dialog, botao_ok):
    btn = botao(botao_ok, dialog.accept, "primary")
    btn.setDefault(True)
    tela.addSpacing(5)
    tela.addLayout(linha(None, botao("Cancelar", dialog.reject), btn))
    return btn


class Radar(QWidget):
    encerrada = Signal()    # janela fechada e nenhuma consulta em curso: o processo pode sair

    def __init__(self, pasta=None, isolado=False, vigia=None, fotos=None, dupla=None):
        super().__init__()
        self.isolado = isolado
        self.pasta = Path(pasta) if pasta else qt.pasta_base() / "Resultados_QT"
        self.setObjectName("app")
        self.setWindowTitle(f"QT Radar {qt.VERSAO}   •   Ofertas")
        self.setMinimumSize(852, 554)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1124, area.width() - 36), min(770, area.height() - 48))
        self.trabalho = None
        self.encerrando = False
        self.detalhes = []
        self.canal_ativo = None
        self.atual = "shopee"
        self.anterior = ""
        self.pref = {} if isolado else qt.ler_prefs()
        self.valores = {
            "shopee": ", ".join(str(x) for x in qt.lista(self.pref.get("temas_shopee"))),
            "mercadolivre": ", ".join(str(x) for x in qt.lista(self.pref.get("temas_ml"))),
        }
        self.filtros = dict(piso=50, nota=float(qt.NOTA_VENDEDOR), vendas=50, paginas=2)
        self.tela = QStackedWidget()
        self.tela.setObjectName("page")
        self.navegacao = []
        self.bloqueados = []
        self.snap = None            # lista mostrada: último snapshot_shopee.json aplicado (ou None)
        self.fresco = None          # última lista lida; difere de snap enquanto o mouse segura a tela
        self.colunas_atuais = COLUNAS
        self.estado_radar = {}      # último sinal "estado" da Vigia
        self.visita = {}            # último sinal "visitou"
        self.temas_vistos = set()   # temas que já responderam nesta sessão
        self.aberturas = {}         # id: {"assinatura", "quando"} de quem ele abriu nesta janela
        self.copiados = set()       # ids copiados nesta janela: ganham o botão "Já postei"
        self.sairam = {}            # id: (motivo, quando) de quem não voltou na consulta do clique
        self.postados = {}
        self.da_dupla = {}          # id: {"nome", "quando"} do que a outra pessoa marcou no computador dela
        self.estado_dupla = {"fase": "desligada", "nomes": []}
        self.segurando = None       # desde quando a lista nova espera o mouse sair
        self.recado = None          # aviso curto por cima da página
        self.cartoes, self.linhas_radar = [], []
        self.vigia = vigia
        self.fotos = fotos
        self.dupla = dupla
        self.contar_temas()
        if not isolado:
            self.vigia = vigia or execucao_qt.Vigia(self.pasta, self.filtros_vigia())
            self.fotos = fotos or modulo_fotos.Fotos(rotina.pasta_dados() / "fotos", self)
            self.dupla = dupla or modulo_dupla.Dupla(self.pasta / "Shopee", self)
        self.relogio = QTimer(self)
        self.relogio.timeout.connect(self.marcar_tempo)
        self.relogio.setInterval(500)
        principal = linha(self.menu_lateral(), (self.tela, 1), espaco=0)
        self.setLayout(principal)
        self.tela_busca()
        self.tela_paineis()
        self.tela_agenda()
        self.tela_conexoes()
        self.caixa_recado = Recado(self.tela)
        self.selecionar(0)
        self.loja("shopee")
        self.atualizar_acesso()
        self.reler()
        self.set_status(
            "Tudo pronto para buscar", "Digite um produto ou use uma das sugestões acima.", "normal"
        )
        self.assinatura = self.assinatura_paineis()
        # confere arquivos gravados por outro processo (Agendador ou uma segunda janela)
        self.auto = QTimer(self)
        self.auto.setInterval(VIGIA_S * 1000)
        self.auto.timeout.connect(self.vigiar)
        # contagem regressiva, idades e validade da cópia
        self.tique = QTimer(self)
        self.tique.setInterval(500)
        self.tique.timeout.connect(self.pulsar)
        self.batidas = 0
        if not isolado:
            self.auto.start()
        if self.fotos:
            self.fotos.pronta.connect(self.chegou_foto)
        if self.vigia:
            self.vigia.estado.connect(self.mudou_radar)
            self.vigia.visitou.connect(self.visitou)
            self.vigia.conferiu.connect(self.conferiu)
            self.vigia.start()
        if self.dupla:
            self.dupla.mudou.connect(self.mudou_dupla)
            self.dupla.situacao.connect(self.mudou_situacao_dupla)
            self.ligar_dupla()
        if self.vigia or not isolado:
            self.tique.start()

    def agora(self):
        return datetime.now(qt.FUSO)

    def contar_temas(self):
        self.total_temas = len(qt.temas_do_radar({} if self.isolado else None))

    def filtros_vigia(self):
        return {k: self.filtros[k] for k in ("piso", "nota", "vendas")}

    def menu_lateral(self):
        menu = QWidget()
        menu.setObjectName("nav")
        menu.setFixedWidth(206)
        nav = coluna(menu, 0, 7)
        nav.setContentsMargins(15, 26, 15, 20)
        marca = txt("")
        marca.setPixmap(logo(84).pixmap(42, 42))
        nav.addLayout(linha(4, marca, txt("QT Radar", 22, BRANCO, 700), None, espaco=8))
        nav.addSpacing(38)
        nav.addLayout(linha(8, txt("NAVEGAÇÃO", 11, "#939ab7", 650), None))
        nav.addSpacing(3)
        for idx, (nome, ic) in enumerate(
            [
                ("Buscar ofertas", "radar"),
                ("Resultados", "lista"),
                ("Agenda", "agenda"),
                ("Conexões", "conectar"),
            ]
        ):
            b = botao("  " + nome, lambda i=idx: self.selecionar(i), "nav", ic, "#f5f4ff", 20)
            b.setAccessibleName(nome)
            b.setCheckable(True)
            nav.addWidget(b)
            self.navegacao.append(b)
        nav.addStretch()
        self.demo = botao("  Demonstração", self.demonstrar, "preview", "play", "#a992ff")
        nav.addWidget(self.demo)
        self.bloqueados.append(self.demo)
        nav.addSpacing(16)
        nav.addLayout(
            linha(4, icone("escudo", "#71e4c3", 17), txt("Envio manual", 13, "#d6dbea", 550), None, espaco=7)
        )
        nav.addLayout(linha(4, txt(f"QT Radar   /   v{qt.VERSAO}", 12, "#a0a7c0"), None))
        return menu

    def pagina(self):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        corpo = QWidget()
        corpo.setObjectName("page")
        tela = coluna(corpo, 0, 17)
        tela.setContentsMargins(27, 25, 27, 22)
        area.setWidget(corpo)
        self.tela.addWidget(area)
        return tela

    def selecionar(self, idx):
        self.tela.setCurrentIndex(idx)
        for i, b in enumerate(self.navegacao):
            b.setChecked(idx == i)
        if idx == 1:
            self.reler()
        if idx == 3:
            self.atualizar_acesso()
        if idx == 2 and not self.isolado and not self.trabalho:
            self.iniciar("agenda", sem_mudar=True)
        if idx == 0:
            self.consulta.setFocus()

    def tela_busca(self):
        tela = self.pagina()
        self.faixa = Faixa("Radar de ofertas", "Encontre produtos e confira se o preço realmente caiu.")
        tela.addWidget(self.faixa)
        self.destaques_caixa, self.destaques_coluna = bloco(20, 10)
        self.btn_atualizar = botao(" Atualizar agora", self.atualizar_agora, "neutral", "repetir")
        self.btn_atualizar.setAccessibleName("Atualizar ofertas agora")
        self.destaques_coluna.addLayout(
            linha(txt("Melhores ofertas agora", 16, INK, 650), None, self.btn_atualizar)
        )
        self.destaques_estado = Curto(12, MUDO)
        self.btn_todas = botao("Ver todas", self.ver_todas, "text")
        self.btn_todas.setFixedHeight(24)
        self.linha_estado = QWidget()
        coluna(self.linha_estado, 0, 0).addLayout(
            linha((self.destaques_estado, 1), self.btn_todas, espaco=8)
        )
        self.destaques_coluna.addWidget(self.linha_estado)
        self.destaques_aviso = txt("", 13, LARANJA, 600, True)
        self.btn_conexoes = botao("Abrir Conexões", lambda: self.selecionar(3), "text")
        self.btn_conexoes.setFixedHeight(24)
        self.linha_aviso = QWidget()
        aviso = coluna(self.linha_aviso, 0, 0)
        aviso.addLayout(linha((self.destaques_aviso, 1), self.btn_conexoes, espaco=8))
        self.linha_aviso.setVisible(False)
        self.destaques_coluna.addWidget(self.linha_aviso)
        self.destaques_cartoes = QGridLayout()
        self.destaques_cartoes.setSpacing(ESPACO)
        self.destaques_cartoes.setContentsMargins(0, 0, 0, 0)
        self.destaques_coluna.addLayout(self.destaques_cartoes)
        self.vazio = QWidget()
        corpo = coluna(self.vazio, 0, 6)
        corpo.setContentsMargins(0, 8, 0, 8)
        self.vazio_titulo = txt("", 15, INK, 650, True)
        self.vazio_texto = txt("", 14, MUDO, 400, True)
        self.vazio_botao = botao("", self.acao_do_vazio, "primary", "conectar")
        corpo.addWidget(self.vazio_titulo)
        corpo.addWidget(self.vazio_texto)
        corpo.addSpacing(4)
        corpo.addLayout(linha(self.vazio_botao, None))
        self.vazio.setVisible(False)
        self.destaques_coluna.addWidget(self.vazio)
        self.bloqueados.append(self.btn_atualizar)
        tela.addWidget(self.destaques_caixa)
        caixa, principal = bloco(22, 11)
        self.shopee = botao(" Shopee", lambda: self.loja("shopee"), "store", "shopee", tam=22)
        self.meli = botao(" Mercado Livre", lambda: self.loja("mercadolivre"), "store", "ml", tam=22)
        self.grupo = QButtonGroup(self)
        for opcao in [self.shopee, self.meli]:
            opcao.setCheckable(True)
            self.grupo.addButton(opcao)
        self.b_filtros = botao(" Filtros", self.ajustar, "neutral", "ajuste")
        self.b_csv = botao(" Importar CSV", self.importar, "neutral", "arquivo")
        principal.addLayout(linha(self.shopee, self.meli, None, self.b_csv, self.b_filtros, espaco=8))
        principal.addSpacing(2)
        self.contador = txt("", 12, MUDO)
        principal.addLayout(linha(txt("Produtos ou temas", 15, INK, 650), None, self.contador))
        self.consulta = campo(self.valores["shopee"], "Ex. air fryer, geladeira, fone bluetooth")
        self.consulta.setObjectName("query")
        self.consulta.setAccessibleName("Produtos ou temas separados por vírgulas")
        self.consulta.returnPressed.connect(self.buscar)
        self.consulta.textChanged.connect(self.contar)
        self.buscar_btn = botao("  Buscar ofertas", self.buscar, "primary", "lupa", tam=19)
        self.buscar_btn.setFixedHeight(49)
        self.buscar_btn.setMinimumWidth(165)
        principal.addLayout(linha((self.consulta, 1), self.buscar_btn))
        chips = linha(espaco=7)
        self.chips = {}
        for nome, exemplos in GRUPOS.items():
            btn = botao(nome, lambda n=nome: self.sugerir(n), "chip")
            btn.setCheckable(True)
            btn.setFixedHeight(29)
            btn.setToolTip("Usar estes temas • " + ", ".join(exemplos))
            self.chips[nome] = btn
            chips.addWidget(btn)
        chips.addStretch()
        principal.addLayout(chips)
        self.comissao = QCheckBox("Priorizar maior comissão")
        self.comissao.setCursor(Qt.PointingHandCursor)
        self.comissao.setToolTip(
            "A comissão afeta a ordem da consulta. Os filtros de confiança continuam ativos."
        )
        self.aviso_ml = txt("Consulta por categoria com token autorizado.", 13, MUDO, 400, True)
        self.limites = txt("", 12, MUDO)
        principal.addLayout(linha(self.comissao, (self.aviso_ml, 1), None, self.limites))
        tela.addWidget(caixa)
        self.bloqueados.extend(
            [
                self.shopee,
                self.meli,
                self.consulta,
                self.buscar_btn,
                self.b_filtros,
                self.b_csv,
                self.comissao,
                *self.chips.values(),
            ]
        )
        self.status, area = bloco(19, 9)
        self.sinal = txt("")
        self.sinal.setFixedSize(30, 30)
        self.sinal.setAlignment(Qt.AlignCenter)
        self.status_titulo = txt("", 16, INK, 650, True)
        self.duracao = txt("", 13, MUDO)
        self.mais = botao("Detalhes", self.abrir_detalhes, "text")
        self.mais.setFixedHeight(29)
        self.cancelar = botao("Cancelar busca", self.cancelar_tarefa, "danger")
        self.ver = botao("Ver resultados", self.ver_atuais, "primary")
        self.testar_btn = botao("Testar conexão", self.testar, "neutral")
        self.testar_btn.setVisible(False)
        area.addLayout(
            linha(self.sinal, (self.status_titulo, 1), self.duracao, self.mais, self.cancelar, self.ver)
        )
        self.status_texto = txt("", 14, MUDO, 400, True)
        self.barra = QProgressBar()
        self.barra.setRange(0, 0)
        self.barra.setTextVisible(False)
        area.addWidget(self.status_texto)
        area.addWidget(self.barra)
        self.abrir_atual = botao(" Abrir painel completo", self.abrir_painel, "text", "externo", tam=15)
        self.abrir_atual.setFixedHeight(30)
        area.addLayout(linha(self.testar_btn, self.abrir_atual, None))
        tela.addWidget(self.status)
        self.ultima = txt("", 13, MUDO, 400, True)
        self.abrir_ultimo = botao(
            "Resultados anteriores", lambda: self.selecionar(1), "text", "tempo", tam=16
        )
        tela.addLayout(linha((self.ultima, 1), self.abrir_ultimo))
        tela.addStretch()

    def loja(self, nome):
        self.valores[self.atual] = self.consulta.text()
        self.atual = nome
        shopee = nome == "shopee"
        self.shopee.setChecked(shopee)
        self.meli.setChecked(not shopee)
        self.comissao.setVisible(shopee)
        self.aviso_ml.setVisible(not shopee)
        self.b_csv.setVisible(not shopee)
        self.consulta.setText(self.valores[nome])
        self.contar()
        self.rotulo_filtro()
        if (
            not self.trabalho
            and hasattr(self, "ultimo_modo")
            and self.ultimo_modo == "busca"
            and self.loja_executada != nome
        ):
            self.set_status(
                "Tudo pronto para buscar", "Informe os produtos para a loja selecionada.", "normal"
            )

    def rotulo_filtro(self):
        f = self.filtros
        label = f"A partir de R$ {f['piso']}"
        if self.atual == "shopee":
            label += f"   ·   Loja {f['nota']:.1f}+ ou oficial   ·   {f['vendas']}+ vendas".replace(".", ",")
        self.limites.setText(label)

    def contar(self):
        try:
            lista = temas(self.consulta.text())
        except ValueError:
            lista = []
        self.contador.setText(f"{len(lista)} / 20 temas" if lista else "Separe os temas com vírgula")
        for nome, b in self.chips.items():
            b.setChecked(tuple(lista) == GRUPOS[nome])

    def sugerir(self, nome):
        if tuple(GRUPOS[nome]) == tuple(self.consulta.text().split(", ")):
            self.consulta.setText(self.anterior)
        else:
            self.anterior = self.consulta.text()
            self.consulta.setText(", ".join(GRUPOS[nome]))
        self.contar()
        self.consulta.setCursorPosition(0)
        self.consulta.setFocus()

    def ajustar(self):
        dialog, box = dialogo(
            self, "Filtros da busca", "Os ajustes valem para as próximas buscas nesta janela."
        )
        campos = {}
        for chave, titulo, minimo, maximo in [
            ("piso", "Preço mínimo (R$)", 0, 1000000),
            ("nota", "Nota mínima do vendedor", float(qt.NOTA_VENDEDOR), 5.0),
            ("vendas", "Vendas mínimas", 50, 1000000),
            ("paginas", "Páginas por tema", 1, 5),
        ]:
            if self.atual != "shopee" and chave != "piso":
                continue
            controle = QDoubleSpinBox() if chave == "nota" else QSpinBox()
            if chave == "nota":
                controle.setDecimals(1)
                controle.setSingleStep(0.1)
            controle.setRange(minimo, maximo)
            controle.setValue(self.filtros[chave])
            controle.setMinimumWidth(152)
            box.addLayout(linha(txt(titulo), None, controle))
            campos[chave] = controle
        if self.atual == "shopee":
            box.addWidget(txt(
                "Lojas oficiais passam sem nota mínima. As demais precisam da nota do vendedor. "
                "As estrelas do produto são exibidas à parte.", 13, MUDO, 400, True
            ))
        fechar_dialogo(box, dialog, "Aplicar filtros")
        if dialog.exec():
            self.filtros.update({k: c.value() for k, c in campos.items()})
            self.rotulo_filtro()
            if self.vigia:
                self.vigia.configurar(self.filtros_vigia())

    def tela_paineis(self):
        tela = self.pagina()
        cab = coluna(espaco=4)
        cab.addWidget(txt("Resultados", 26, INK, 700))
        self.legenda_lista = txt("", 14, MUDO, 400, True)
        cab.addWidget(self.legenda_lista)
        tela.addLayout(cab)
        topo, box = bloco(19)
        self.escolha = Escolha()
        self.escolha.setMinimumWidth(174)
        self.escolha.setAccessibleName("Lista mostrada")
        self.escolha.currentIndexChanged.connect(self.trocar_canal)
        self.btn_painel = botao("  Painel completo", self.abrir_painel, "primary", "externo")
        self.btn_reler = botao("", self.reler, "neutral", "repetir")
        self.btn_reler.setAccessibleName("Ler a lista de novo")
        box.addLayout(
            linha(
                (self.escolha, 1),
                self.btn_reler,
                botao(" Pasta", self.pasta_resultados, "neutral", "pasta"),
                self.btn_painel,
            )
        )
        self.dados_lista = txt("", 14, MUDO, 400, True)
        box.addWidget(self.dados_lista)
        tela.addWidget(topo)
        self.pesq = campo("", "Filtrar pelo nome do produto ou vendedor")
        self.pesq.textChanged.connect(self.mostrar_itens)
        tela.addWidget(self.pesq)
        self.lista_caixa = QWidget()
        self.itens = coluna(self.lista_caixa, 0, 9)
        tela.addWidget(self.lista_caixa)
        self.mais_itens = botao("Carregar mais", self.aumentar)
        tela.addWidget(self.mais_itens)
        tela.addStretch()
        self.maximo = 16
        self.paineis = {}

    def reler(self, canal=None):
        """Lê os arquivos e aplica na tela. Mantém filtro, rolagem e quantos itens estavam abertos."""
        canal = canal or self.escolha.currentData() or RADAR
        self.paineis = {k: r for k in CANAIS if (r := ler_painel(self.pasta, k))}
        self.assinatura = self.assinatura_paineis()
        self.ler_radar()
        self.snap = self.fresco
        self.segurando = None
        self.escolha.blockSignals(True)
        self.escolha.clear()
        self.escolha.addItem("Radar automático", RADAR)
        ordem = sorted(self.paineis, key=lambda k: self.paineis[k]["data"], reverse=True)
        for chave in ordem:
            self.escolha.addItem(CANAIS[chave], chave)
        self.escolha.setCurrentIndex(max(0, self.escolha.findData(canal)))
        self.escolha.blockSignals(False)
        self.sem_pular(self.mostrar_destaques, self.mostrar_itens)
        self.pintar_recado()
        real = next((k for k in ordem if not k.startswith("Demonstracao")), None)
        if real:
            r = self.paineis[real]
            self.ultima.setText(
                f"Último painel   ·   {r['nome']}   ·   {r['data']:%d/%m às %H:%M}   ·   {len(r['itens'])} para revisar"
            )
        else:
            self.ultima.setText("Use Demonstração para explorar o painel com dados fictícios.")

    def ler_radar(self):
        """Atualiza a lista fresca e os "Já postei". Falha ao ler mantém a lista que já está na tela."""
        self.fresco = self.ler_destaques_snapshot() or self.fresco or self.snap
        self.postados = mensagem.ler_postados(self.pasta / "Shopee", self.agora())
        for x in (self.fresco or {}).get("itens", []):
            saiu = self.sairam.get(chave_oferta(x))
            visto = instante(x.get("visto"))
            if saiu and visto and visto > saiu[1]:
                del self.sairam[chave_oferta(x)]

    def atualizar_lista(self):
        """Lista nova no disco. Com o mouse em cima, espera: um botão não pode mudar de produto na hora do clique."""
        if self.mouse_na_lista() or QGuiApplication.mouseButtons() != Qt.NoButton:
            self.assinatura = self.assinatura_paineis()
            self.ler_radar()
            self.segurando = self.segurando or self.agora()
            self.renovar_ofertas()
            self.pintar_recado()
        else:
            self.reler()

    def mouse_na_lista(self):
        if not self.isActiveWindow() or self.isMinimized():
            return False
        alvo = {0: self.destaques_caixa, 1: self.lista_caixa}.get(self.tela.currentIndex())
        if alvo is None:
            return False
        ponto = QCursor.pos()
        visor = self.tela.currentWidget().viewport()
        return visor.rect().contains(visor.mapFromGlobal(ponto)) and alvo.rect().contains(
            alvo.mapFromGlobal(ponto)
        )

    def sem_pular(self, *montar):
        """Recria uma lista sem mexer na rolagem nem levar o foco do teclado para outro botão."""
        area = self.tela.currentWidget()
        barra = area.verticalScrollBar()
        antes, foco = barra.value(), QApplication.focusWidget()
        dono = foco
        while dono is not None and not isinstance(dono, Oferta):
            dono = dono.parentWidget()
        chave = nome = None
        if dono is not None:
            chave, nome = dono.id, next((k for k, v in vars(dono).items() if v is foco), None)
            foco.clearFocus()  # senão o Qt passa o foco adiante e rola a página até ele
        for passo in montar:
            passo()
        area.widget().layout().activate()
        QApplication.sendEvent(area, QEvent(QEvent.LayoutRequest))
        barra.setValue(antes)
        if chave:
            lista = self.linhas_radar if self.tela.currentIndex() == 1 else self.cartoes
            novo = next((c for c in lista if c.id == chave), None)
            alvo = getattr(novo, nome or "", None)
            if alvo is not None and alvo.isEnabled():
                alvo.setFocus(Qt.OtherFocusReason)

    def painel_real(self):
        """Lista do topo: sempre o snapshot do radar quando ele existe. Sem ele, o painel mais recente."""
        if self.snap:
            return self.snap
        reais = [k for k in self.paineis if not k.startswith("Demonstra")]
        if not reais:
            return None
        canal = "Shopee" if "Shopee" in reais else max(reais, key=lambda k: self.paineis[k]["data"])
        r = self.paineis[canal]
        itens = [dict(x, visto=x.get("visto") or r["data"].isoformat()) for x in r["itens"]]
        return dict(r, canal=canal, itens=sorted(itens, key=ordem_destaque))

    def assinatura_paineis(self):
        marcas = []
        for canal in CANAIS:
            try:
                marcas.append((canal, local(self.pasta, canal).stat().st_mtime_ns))
            except OSError:
                marcas.append((canal, None))
        try:
            marcas.append(("snapshot", self.arquivo_snapshot().stat().st_mtime_ns))
        except OSError:
            marcas.append(("snapshot", None))
        return tuple(marcas)

    def arquivo_snapshot(self):
        return self.pasta / "Shopee" / qt.SNAPSHOT_ARQUIVO

    def ler_destaques_snapshot(self):
        """Lista pronta do motor (ordem, variedade e novas já definidas). None quando não há snapshot válido."""
        dados = qt.ler_snapshot(self.arquivo_snapshot())
        if not dados or not isinstance(dados.get("itens"), list):
            return None
        gerado = instante(dados.get("gerado_em"))
        if gerado is None:
            return None
        # arquivo da 2.5.1 não traz "visto": vale a hora em que a lista foi gerada
        itens = [dict(x, visto=x.get("visto") or dados["gerado_em"]) for x in dados["itens"]
                 if isinstance(x, dict) and isinstance(x.get("confianca"), dict)]
        tentativa = dados.get("tentativa") if isinstance(dados.get("tentativa"), dict) else {}
        return {"itens": itens, "data": gerado, "canal": RADAR, "snapshot": True,
                "estado": dados.get("estado"), "tentativa": tentativa}

    # ---- topo

    def colunas_destaque(self):
        disponivel = self.width() - MENU_W - BARRA_W - 2 * 27 - 2 * 20
        return max(1, min(COLUNAS, (disponivel + ESPACO) // (CARTAO_W + ESPACO)))

    def mostrar_destaques(self):
        colunas = self.colunas_destaque()
        real = self.painel_real()
        todos = real["itens"] if real else []
        linhas = 2 if colunas in (2, 3) else 1
        topo = self.escolher_topo(todos, colunas * linhas)
        grade = self.destaques_cartoes
        if colunas != self.colunas_atuais:
            apagar_itens(grade)
            self.cartoes = []
        self.colunas_atuais = colunas
        for i in range(COLUNAS):
            grade.setColumnStretch(i, 1 if i < colunas else 0)
        self.acertar(grade, self.cartoes, topo,
                     lambda i, cartao: grade.addWidget(cartao, i // colunas, i % colunas))
        self.btn_todas.setText(f"Ver todas ({len(todos)})")
        self.btn_todas.setVisible(bool(todos))
        self.pintar_vazio()
        self.pintar_andamento()

    def escolher_topo(self, todos, lugares):
        """As melhores, na ordem do motor. Quem ele abriu daqui há pouco fica até ele copiar e postar."""
        vivas = {}
        for x in todos:
            if not self.ja_postada(chave_oferta(x)):
                vivas.setdefault(chave_oferta(x), x)  # repetida na lista: vale a primeira
        no_topo, agora = {c.id for c in self.cartoes}, self.agora()
        abertas = [k for k in vivas if k in no_topo and k in self.aberturas
                   and recente(self.aberturas[k]["quando"], agora, mensagem.ABERTURA_MIN)][:lugares]
        livres = [k for k in vivas if k not in abertas][: lugares - len(abertas)]
        return [x for k, x in vivas.items() if k in abertas or k in livres]

    def acertar(self, layout, cartoes, itens, por, **modo):
        """Deixa um cartão por oferta. Reaproveita os que já existem: criar é o que custa caro."""
        apagar_itens(layout, len(itens))
        del cartoes[len(itens):]
        for i, x in enumerate(itens):
            if i == len(cartoes):
                cartao = Oferta(**modo)
                cartao.pediu.connect(self.pedido)
                cartoes.append(cartao)
                por(i, cartao)
                cartao.show()  # sem isso o Qt só mostra (e mede) no próximo ciclo, e a rolagem pula
            self.preencher(cartoes[i], x)

    def preencher(self, cartao, x):
        chave = chave_oferta(x)
        cartao.mostrar(textos_oferta(x, self.agora(), self.impedimento(chave),
                                     self.situacao_postei(chave, cartao), self.dia_postado(chave)))
        if self.fotos and cartao.foto.url and not cartao.foto.tem_foto:
            imagem = self.fotos.pedir(cartao.foto.url)
            if imagem is not None:
                cartao.foto.por(imagem)

    def chegou_foto(self, url, imagem):
        for cartao in self.ofertas_na_tela():
            if cartao.foto.url == url:
                cartao.foto.por(imagem)

    def ofertas_na_tela(self):
        return [*self.cartoes, *self.linhas_radar]

    def renovar_ofertas(self):
        """Idade, validade da cópia e "Já postei", sem recriar nada."""
        agora = self.agora()
        for cartao in self.ofertas_na_tela():
            x = self.vigente(cartao.id) or {}
            idade = idade_da_oferta(x, agora, self.dia_postado(cartao.id))
            cartao.renovar(idade, self.impedimento(cartao.id), self.situacao_postei(cartao.id, cartao))

    def situacao_vazia(self):
        """(título, texto, botão) quando não há oferta para mostrar no topo."""
        real = self.painel_real()
        if real and real["itens"]:
            return ("Vocês já postaram todas as ofertas desta lista" if self.da_dupla
                    else "Você já postou todas as ofertas desta lista",
                    "As próximas aparecem aqui sozinhas. As marcadas voltam depois de 7 dias.", "")
        if self.falta_conta():
            return ("Conecte a sua conta da Shopee para começar",
                    "Cadastre o AppID e a senha da Open API de afiliados uma vez. Depois disso o radar "
                    "procura ofertas sozinho, sem você pesquisar.", "Conectar Shopee")
        if aviso := aviso_do_radar(self.estado_radar, self.agora()):
            botao_ = "Abrir Conexões" if self.estado_radar.get("motivo") == "acesso" else ""
            return "Ainda não há ofertas para mostrar", aviso, botao_
        if not self.vigia:
            return ("Ainda não há ofertas salvas",
                    "Toque em Atualizar agora ou faça uma busca abaixo.", "")
        if len(self.temas_vistos) < self.total_temas:
            vistos = len(self.temas_vistos)
            olhados = f" Já olhei {vistos} de {self.total_temas} temas." if vistos else ""
            return ("Procurando ofertas…",
                    "O radar está olhando um tema de cada vez. As que passarem nos critérios entram aqui sozinhas." + olhados, "")
        return ("Nenhuma oferta passou nos critérios até agora",
                f"Produtos acompanhados por {DIAS_VERIFICAR} dias sem queda de verdade saem da lista, e o radar "
                "continua olhando os temas sem parar.", "")

    def falta_conta(self):
        """A Vigia sabe melhor; sem notícia dela, vale o acesso salvo."""
        fase = self.estado_radar.get("fase")
        return fase == "sem_conta" or (not fase and bool(self.vigia) and not tem_shopee())

    def pintar_vazio(self):
        vazio = not self.cartoes
        if vazio:
            titulo, corpo, acao = self.situacao_vazia()
            self.vazio_titulo.setText(titulo)
            self.vazio_texto.setText(corpo)
            self.vazio_botao.setText(f" {acao}")
            self.vazio_botao.setVisible(bool(acao))
        self.vazio.setVisible(vazio)

    def acao_do_vazio(self):
        self.selecionar(3)

    def pintar_andamento(self):
        """Linha do topo. Só escreve quando o texto muda."""
        agora = self.agora()
        real = self.painel_real()
        comeco, fim = andamento_do_radar(self.estado_radar, self.visita, agora)
        partes = [comeco]
        if real:
            if not fim and not comeco:
                partes.append(f"Última atualização {quando_txt(real['data'], agora)}")
            partes.append(plural(len(real["itens"]), "oferta", "ofertas"))
            novas = sum(recente(x.get("novo_em"), agora, 60) for x in real["itens"])
            if novas:
                partes.append(plural(novas, "nova", "novas") + " na última hora")
        partes.append(fim)
        texto = "   ·   ".join(p for p in partes if p)
        if texto != self.destaques_estado.text():
            self.destaques_estado.escrever(texto)
            self.destaques_estado.setToolTip(texto)
        self.linha_estado.setVisible(bool(texto))
        self.pintar_aviso(real, agora)
        if self.vazio.isVisibleTo(self):
            self.pintar_vazio()

    def pintar_aviso(self, real, agora):
        # sem ofertas, a mesma frase já aparece no lugar dos cartões
        aviso = ""
        if self.cartoes:
            aviso = aviso_do_radar(self.estado_radar, agora) or self.aviso_varredura(real)
            if self.falta_conta():
                aviso = aviso_do_radar({"fase": "sem_conta"}, agora)
        if aviso == self.destaques_aviso.text():
            return
        if bool(aviso) != self.linha_aviso.isVisibleTo(self) and self.mouse_na_lista():
            return  # mostrar ou esconder a linha moveria os botões sob o mouse
        self.destaques_aviso.setText(aviso)
        self.btn_conexoes.setVisible("Conexões" in aviso or "conectar" in aviso)
        self.linha_aviso.setVisible(bool(aviso))

    def aviso_varredura(self, real):
        """Erro gravado pela última tentativa. Só vale enquanto a Vigia ainda não deu notícia."""
        tentativa = real.get("tentativa") or {}
        if (self.estado_radar or not real.get("snapshot")
                or tentativa.get("estado") not in ("falhou", "parcial", "limite", "acesso")):
            return ""
        erro = tentativa.get("erro") if isinstance(tentativa.get("erro"), dict) else {}
        motivo = rotina.limpar(str(erro.get("mensagem") or "A Shopee não respondeu."), True)
        motivo = motivo.replace("use a opção 5 do menu", "abra Conexões")  # o menu só existe no terminal
        quando = instante(tentativa.get("quando")) or real["data"]
        if tentativa.get("estado") == "parcial":
            return f"Tentativa das {quando:%H:%M} veio parcial: {motivo}"
        return f"Tentativa das {quando:%H:%M} não atualizou a lista: {motivo} Mostrando a última lista boa."

    # ---- recados curtos

    def avisar(self, texto, segundos=10, acao="", ao_clicar=None):
        self.recado = {"texto": texto, "acao": acao, "ao_clicar": ao_clicar,
                       "ate": self.agora() + timedelta(seconds=segundos)}
        self.pintar_recado()

    def pintar_recado(self):
        """O recado vence sozinho. Sem recado, avisa que há uma lista nova esperando o mouse sair."""
        if self.recado and not timedelta(0) < self.recado["ate"] - self.agora() < timedelta(minutes=5):
            self.recado = None
        if self.recado:
            r = self.recado
            self.caixa_recado.mostrar(r["texto"], r["acao"], self.acao_do_recado)
        elif self.segurando:
            self.caixa_recado.mostrar("Lista nova", "Mostrar", self.reler)
        else:
            self.caixa_recado.hide()

    def acao_do_recado(self):
        r, self.recado = self.recado, None
        if r and r["ao_clicar"]:
            r["ao_clicar"]()
        self.pintar_recado()

    # ---- abrir, copiar e "Já postei"

    def vigente(self, chave):
        """A versão mais nova da oferta, mesmo que a tela ainda segure a anterior."""
        for lista in (self.fresco, self.snap, self.painel_real()):
            for x in (lista or {}).get("itens", []):
                if chave_oferta(x) == chave:
                    return x
            if lista:
                return None
        return None

    def impedimento(self, chave):
        """Motivo para o Copiar ficar apagado. Vazio: pode copiar."""
        if chave in self.sairam:
            return self.sairam[chave][0]
        x = self.vigente(chave)
        if x is None:
            return "Esta oferta saiu da lista do radar."
        return mensagem.impedimento(x, self.agora(), self.aberturas.get(chave))

    def ja_postada(self, chave):
        return chave in self.postados or chave in self.da_dupla

    def situacao_postei(self, chave, cartao):
        if chave in self.postados:
            return "desfazer" if cartao.deitada else ""
        # a marca da outra pessoa só ela desfaz, no computador dela
        return "marcar" if chave in self.copiados and chave not in self.da_dupla else ""

    def dia_postado(self, chave):
        """"você postou em 22/12" ou "Ana postou em 22/12 às 14:32". Vazio: ninguém postou."""
        if quando := instante(self.postados.get(chave)):
            return f"você postou em {quando:%d/%m}"
        marca = self.da_dupla.get(chave) or {}
        if quando := instante(marca.get("quando")):
            return f"{marca['nome']} postou em {quando:%d/%m} às {quando:%H:%M}"
        return ""

    def pedido(self, acao, chave):
        {"abrir": self.abrir_oferta, "copiar": self.copiar_oferta, "postei": self.marcar_postado,
         "desfazer": self.desfazer_postado, "porque": self.explicar_copiar}[acao](chave)

    def explicar_copiar(self, chave):
        self.avisar(self.impedimento(chave) or "Já pode copiar.")

    def abrir_oferta(self, chave):
        x = self.vigente(chave)
        if not x or not x.get("link"):
            self.avisar("Esta oferta saiu da lista do radar.")
            return
        self.abrir_link(x["link"])
        self.aberturas[chave] = {"assinatura": mensagem.assinatura(x), "quando": self.agora()}
        self.trocar_item(chave, x)  # com a lista segurada, o cartão ainda mostrava a versão anterior
        if self.vigia and self.painel_real()["canal"] in (RADAR, "Shopee"):
            self.vigia.conferir(chave)
        self.renovar_ofertas()
        if chave in self.da_dupla:
            self.avisar(f"Atenção: {self.dia_postado(chave)}.", 15)

    def conferiu(self, chave, r):
        """Resposta da consulta feita no clique em Abrir."""
        if self.encerrando:
            return
        item = r.get("item")
        if r.get("resultado") in ("igual", "mudou") and isinstance(item, dict):
            na_tela = (self.vigente(chave) or {}).get("preco")
            self.trocar_item(chave, item)
            if chave in self.aberturas:
                self.aberturas[chave]["assinatura"] = mensagem.assinatura(item)
            if r["resultado"] == "mudou":
                self.avisar_mudanca(chave, r, item, na_tela)
        elif r.get("resultado") == "saiu":
            motivo = rotina.limpar(str(r.get("motivo") or ""), True).rstrip(".")
            self.sairam[chave] = ("Esta oferta saiu do radar" + (f": {motivo}." if motivo else "."), self.agora())
            self.aberturas.pop(chave, None)
            self.avisar(self.sairam[chave][0] + " Não poste.", 30)
        self.atualizar_lista()

    def avisar_mudanca(self, chave, r, item, na_tela):
        """Só quando o preço mudou mesmo. Sem preço anterior no motor, só interessa a quem já copiou outro."""
        copiou = chave in self.copiados
        antes = r.get("preco_antes")
        if antes is None and copiou:
            antes = na_tela
        if antes is None or antes == r.get("preco"):
            return
        texto = f"O preço mudou agora para {item.get('preco_txt') or 'outro valor'}."
        self.copiados.discard(chave)
        self.avisar(texto + (" Copie de novo." if copiou else " Confira antes de copiar."), 30)

    def trocar_item(self, chave, item):
        """Põe o item novo no lugar do antigo, nas listas em memória e no cartão que está na tela."""
        for lista in (self.fresco, self.snap):
            for i, x in enumerate((lista or {}).get("itens", [])):
                if chave_oferta(x) == chave:
                    lista["itens"][i] = dict(item, visto=item.get("visto") or self.agora().isoformat())
        for cartao in self.ofertas_na_tela():
            if cartao.id == chave and (x := self.vigente(chave)):
                self.preencher(cartao, x)

    def copiar_oferta(self, chave):
        motivo = self.impedimento(chave)
        if motivo:
            self.renovar_ofertas()
            self.avisar(motivo)
            return
        try:
            texto = mensagem.texto(self.vigente(chave))
        except ValueError as e:
            self.avisar(str(e) or "Faltam dados para montar a mensagem.")
            return
        area = QGuiApplication.clipboard()
        area.setText(texto)
        if area.text().replace("\r\n", "\n") != texto:
            self.avisar("O Windows não deixou copiar. Tente de novo.")
            return
        self.copiados.add(chave)
        self.renovar_ofertas()
        if chave in self.da_dupla:
            self.avisar(f"Copiado, mas atenção: {self.dia_postado(chave)}.", 30)
            return
        self.avisar("Copiado. Confira preço e frete na Shopee antes de postar.", 15)

    def marcar_postado(self, chave):
        if not mensagem.marcar_postado(self.pasta / "Shopee", chave, self.agora()):
            self.avisar("Não consegui guardar o “Já postei”. Tente de novo.")
            return
        self.copiados.discard(chave)
        self.publicar_dupla()
        self.reler()
        dos_dois = " dos dois computadores" if self.estado_dupla["fase"] == "ok" else ""
        self.avisar(f"Marcado. Sai do topo{dos_dois} por 7 dias.", 30, acao="Desfazer",
                    ao_clicar=lambda: self.desfazer_postado(chave))

    def desfazer_postado(self, chave):
        if not mensagem.marcar_postado(self.pasta / "Shopee", chave, self.agora(), desfazer=True):
            self.avisar("Não consegui desfazer. Tente de novo.")
            return
        self.copiados.add(chave)
        self.publicar_dupla()
        self.reler()

    # ---- trabalhar em dupla

    def ligar_dupla(self):
        d = qt.objeto(self.pref.get("dupla"))
        self.dupla.configurar(str(d.get("pasta") or ""), str(d.get("nome") or ""), str(d.get("id") or ""))

    def publicar_dupla(self):
        if self.dupla:
            self.dupla.agora()

    def mudou_dupla(self, marcas):
        """A outra pessoa marcou ou desmarcou. Avisa se era uma oferta que ele ia postar."""
        if self.encerrando:
            return
        novas = [k for k in marcas if not self.ja_postada(k)]
        self.da_dupla = dict(marcas)
        agora = self.agora()
        for chave in novas:
            aberta = recente((self.aberturas.get(chave) or {}).get("quando"), agora, mensagem.ABERTURA_MIN)
            if chave in self.copiados or aberta:
                self.copiados.discard(chave)
                nome = str((self.vigente(chave) or {}).get("nome") or "a oferta que você abriu")
                self.avisar(f"{marcas[chave]['nome']} acabou de postar: {nome[:48]}{'…' if len(nome) > 48 else ''}", 60)
        self.atualizar_lista()

    def mudou_situacao_dupla(self, estado):
        if self.encerrando:
            return
        self.estado_dupla = dict(estado)
        self.pintar_dupla()

    def pintar_dupla(self):
        fase, nomes = self.estado_dupla["fase"], self.estado_dupla["nomes"]
        ligada = fase != "desligada"
        if fase == "ok" and nomes:
            texto_, cor = f"Ligado com {' e '.join(nomes)}. O “Já postei” vale para vocês.", VERDE
        elif fase == "ok":
            texto_, cor = "Pasta pronta. Falta ligar no outro computador, com a mesma pasta.", AMBAR
        elif fase == "sem_pasta":
            texto_, cor = ("Não achei a pasta. O Google Drive está aberto? O “Já postei” deste computador continua "
                           "funcionando e vai para a pasta quando ela voltar."), AMBAR
        elif fase == "erro":
            texto_, cor = "Não consegui gravar na pasta agora. Vou tentar de novo sozinho.", AMBAR
        elif fase == "ligando":
            texto_, cor = "Procurando a pasta…", MUDO
        else:
            texto_, cor = "Desligado. O “Já postei” vale só neste computador.", MUDO
        self.dupla_estado.setText(texto_)
        self.dupla_estado.setStyleSheet(f"background:transparent;color:{cor};font-size:14px;font-weight:600;border:none;")
        pasta = str(qt.objeto(self.pref.get("dupla")).get("pasta") or "")
        self.dupla_pasta.setText(f"Pasta: {pasta}" if ligada and pasta else "")
        self.dupla_pasta.setVisible(bool(self.dupla_pasta.text()))
        self.btn_dupla.setText("Trocar pasta ou nome" if ligada else "Ligar")
        self.btn_sem_dupla.setVisible(ligada)

    def configurar_dupla(self):
        atual = qt.objeto(self.pref.get("dupla"))
        d, box = dialogo(self, "Trabalhar em dupla",
                         "Escreva o seu nome, como a outra pessoa vai ver. Depois escolha a pasta compartilhada do "
                         "Google Drive ou do OneDrive. No outro computador, faça o mesmo com a mesma pasta.")
        nome = campo(str(atual.get("nome") or ""), "Seu nome")
        nome.setMaxLength(20)
        box.addWidget(nome)
        btn = fechar_dialogo(box, d, "Escolher a pasta")
        nome.textChanged.connect(lambda t: btn.setEnabled(bool(modulo_dupla.nome_limpo(t))))
        btn.setEnabled(bool(modulo_dupla.nome_limpo(nome.text())))
        try:
            if not d.exec():
                return
            quem = modulo_dupla.nome_limpo(nome.text())
        finally:
            d.deleteLater()
        pasta = QFileDialog.getExistingDirectory(self, "Pasta compartilhada entre os dois computadores",
                                                 str(atual.get("pasta") or Path.home()))
        if pasta:
            self.guardar_dupla(pasta=str(Path(pasta)), nome=quem)

    def guardar_dupla(self, pasta="", nome=""):
        """O número deste computador é sorteado uma vez e fica: desligar e ligar de novo não cria outro."""
        antes = qt.objeto(self.pref.get("dupla"))
        self.pref["dupla"] = {"pasta": pasta, "nome": nome or str(antes.get("nome") or ""),
                              "id": str(antes.get("id") or "") or modulo_dupla.novo_id()}
        if not self.isolado:
            qt.gravar_prefs(dupla=self.pref["dupla"])
        if self.dupla:
            self.ligar_dupla()

    def abrir_link(self, link):
        if not self.isolado:
            QDesktopServices.openUrl(QUrl(link))

    # ---- sinais da Vigia

    def mudou_radar(self, estado):
        if self.encerrando:
            return
        self.estado_radar = dict(estado)
        if not self.trabalho:
            self.faixa.atividade(estado.get("fase") == "visitando")
        self.pintar_andamento()

    def visitou(self, r):
        """Um tema terminou e já está gravado. Atualiza a lista sem trocar de aba nem bloquear nada."""
        if self.encerrando:
            return
        self.visita = dict(r)
        if r.get("estado") in ("ok", "parcial"):
            self.temas_vistos.add(str(r.get("tema") or "").casefold())
        self.atualizar_lista()

    def pulsar(self, *_):
        """A cada 500 ms: contagem, recados vencidos e a lista nova que esperava o mouse sair."""
        self.batidas += 1
        if self.segurando:
            espera = (self.agora() - self.segurando).total_seconds()
            livre = not 0 <= espera < SEGURAR_S or not self.mouse_na_lista()
            # no meio de um clique espera mais um pouco: o cartão não pode trocar de produto sob o dedo
            if livre and (QGuiApplication.mouseButtons() == Qt.NoButton or not 0 <= espera < SEGURAR_S + 5):
                self.reler()
        if self.recado:
            self.pintar_recado()
        self.pintar_andamento()
        if self.batidas % 10 == 0:
            self.renovar_ofertas()

    def vigiar(self, *_):
        """A cada VIGIA_S: relê se outro processo gravou alguma coisa."""
        if self.assinatura_paineis() != self.assinatura:
            self.atualizar_lista()

    def atualizar_agora(self):
        if self.trabalho or not self.vigia:
            return
        if self.falta_conta():
            self.selecionar(3)
            return
        self.vigia.agora()
        self.avisar("Olhando os próximos temas agora.", 6)

    # ---- Resultados

    def trocar_canal(self, *_):
        self.maximo = 16
        self.mostrar_itens()
        self.tela.widget(1).verticalScrollBar().setValue(0)

    def mostrar_itens(self, *_):
        if self.tela.currentIndex() != 1:
            return  # selecionar(1) monta a lista na hora de mostrar
        k = self.escolha.currentData()
        radar = k == RADAR
        r = self.painel_real() if radar else self.paineis.get(k)
        if radar and r and not r.get("snapshot"):
            r = None
        self.legenda_lista.setText(
            "Todas as ofertas do radar. Abra, confira na Shopee e copie a mensagem."
            if radar else "Abra o painel completo para conferir o carrinho e copiar a mensagem."
        )
        self.btn_painel.setVisible(not radar)
        self.pesq.setVisible(bool(r))
        itens = self.filtrados(r)
        self.montar_itens(r, itens, radar)
        self.dados_lista.setText(self.resumo_lista(k, r))
        self.mais_itens.setVisible(len(itens) > self.maximo)

    def filtrados(self, r):
        filtro = self.pesq.text().strip().casefold()
        return [x for x in (r or {}).get("itens", []) if filtro in f"{x.get('nome')} {x.get('loja')}".casefold()]

    def resumo_lista(self, k, r):
        if not r:
            if k == RADAR:
                titulo, corpo, _ = self.situacao_vazia()
                return f"{titulo}. {corpo}".replace("….", "…")
            return "Você ainda não tem painéis. Faça uma busca ou abra a demonstração."
        v = sum(x["confianca"].get("nivel") == "verificada" for x in r["itens"])
        contagem_ = plural(v, "queda verificada", "quedas verificadas")
        if k == RADAR:
            return (f"{plural(len(r['itens']), 'oferta', 'ofertas')}   ·   {contagem_}   ·   "
                    f"atualizado {quando_txt(r['data'], self.agora())}")
        demo = k.startswith("Demonstra")
        vencido = not demo and (self.agora() - r["data"]).total_seconds() >= 1800
        prefixo = "Dados fictícios" if demo else f"{r['data']:%d/%m às %H:%M}"
        return (
            f"{prefixo}   ·   {len(r['itens'])} para revisar   ·   {contagem_}"
            + ("   ·   Consulta vencida. Atualize a busca." if vencido else "")
        )

    def montar_itens(self, r, itens, radar):
        visiveis = itens[: self.maximo]
        if not (radar and visiveis and self.linhas_radar):
            apagar_itens(self.itens)
            self.linhas_radar = []
        if radar and visiveis:
            self.acertar(self.itens, self.linhas_radar, visiveis,
                         lambda _i, linha_: self.itens.addWidget(linha_), deitada=True)
            return
        if r and not itens:
            self.itens.addWidget(txt(
                "Nenhum item encontrado. Tente outro filtro"
                + ("." if radar else " ou consulte o painel completo."), 14, MUDO, 400, True))
        for x in visiveis:
            ficha = self.ficha_painel(x)
            self.itens.addWidget(ficha)
            ficha.show()

    def ficha_painel(self, x):
        ficha, conteudo = bloco(16, 5)
        nome = txt(x.get("nome", "Produto"), 15, INK, 650, True)
        prefixo = txt("a partir de" if x.get("variantes") else "", 12, MUDO)
        prefixo.setVisible(bool(x.get("variantes")))
        conteudo.addLayout(linha((nome, 1), prefixo, txt(x.get("preco_txt", ""), 17, INK, 700), espaco=6))
        verificado = x["confianca"]["nivel"] == "verificada"
        loja = "   ·   ".join(filter(None, (x.get("loja"), x.get("vendedor_txt"))))
        conteudo.addLayout(linha(
            (txt(loja, 13, MUDO, 400, True), 1),
            txt("Queda verificada" if verificado else "A conferir", 13, VERDE if verificado else AMBAR, 600),
        ))
        return ficha

    def ver_todas(self):
        """Do topo para a lista inteira, na mesma fonte que o topo está mostrando."""
        real = self.painel_real()
        self.pesq.clear()
        self.maximo = 16
        self.escolha.setCurrentIndex(max(0, self.escolha.findData(real["canal"] if real else RADAR)))
        self.selecionar(1)
        self.tela.widget(1).verticalScrollBar().setValue(0)

    def aumentar(self):
        self.maximo += 24
        self.sem_pular(self.mostrar_itens)

    def pasta_resultados(self):
        try:
            self.pasta.mkdir(exist_ok=True, parents=True)
            self.abrir(self.pasta)
        except OSError:
            QMessageBox.warning(self, "Resultados", "O Windows não permitiu criar a pasta de resultados.")

    def abrir_painel(self):
        k = self.escolha.currentData() if self.tela.currentIndex() == 1 else self.canal_ativo
        if k in CANAIS:
            self.abrir(local(self.pasta, k))

    def abrir(self, path):
        if self.isolado:
            return
        if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
            QMessageBox.warning(self, "Abrir arquivo", f"Não foi possível abrir o caminho.\n{path}")

    def ver_atuais(self):
        self.pesq.clear()
        self.maximo = 16
        self.escolha.setCurrentIndex(max(0, self.escolha.findData(self.canal_ativo)))
        self.selecionar(1)

    def tela_agenda(self):
        tela = self.pagina()
        tela.addLayout(
            titulo_pagina("Agenda", "Programe as consultas da Shopee no Agendador de Tarefas do Windows.")
        )
        caixa, box = bloco(23, 16)
        box.addWidget(txt("Horários diários", 18, INK, 650))
        self.horarios = campo("09:00, 13:00, 19:00", "Separe os horários com vírgulas")
        box.addWidget(self.horarios)
        self.agenda_info = txt("Consultar horários não altera as tarefas.", 14, MUDO, 400, True)
        box.addWidget(self.agenda_info)
        box.addWidget(
            txt(
                "A agenda olha todos os temas do radar (os que você buscou por último e os nichos prontos), com os filtros padrão. Deixe o PC ligado e o programa na mesma pasta. A publicação é sempre manual.",
                14,
                MUDO,
                400,
                True,
            )
        )
        salvar = botao("Salvar horários", lambda: self.agenda(True), "primary", "agenda")
        remover = botao("Remover agenda", lambda: self.agenda(False), "danger")
        consultar = botao("Atualizar", lambda: self.iniciar("agenda", sem_mudar=True))
        box.addLayout(linha(remover, None, consultar, salvar))
        self.bloqueados.extend([self.horarios, salvar, remover, consultar])
        tela.addWidget(caixa)
        tela.addStretch()

    def agenda(self, salvar):
        if salvar and not tem_shopee():
            self.agenda_info.setText("Cadastre e guarde seu acesso da Shopee em Conexões antes de agendar.")
            return
        try:
            horas = rotina.validar_horarios(self.horarios.text()) if salvar else []
        except ValueError as e:
            self.agenda_info.setText(str(e))
            return
        acao = (
            ("Substituir a agenda do QT Radar por " + ", ".join(horas) + "?")
            if salvar
            else "Remover os horários do QT Radar deste Windows?"
        )
        if self.confirmar("Agenda da Shopee", acao):
            self.iniciar(
                "agenda_salvar" if salvar else "agenda_remover", sem_mudar=True, extras={"horas": horas}
            )

    def confirmar(self, titulo, texto):
        d, box = dialogo(self, titulo, texto)
        fechar_dialogo(box, d, "Confirmar")
        return bool(d.exec())

    def tela_conexoes(self):
        tela = self.pagina()
        tela.addLayout(titulo_pagina("Conexões", "Gerencie o acesso às lojas neste computador."))
        caixa, box = bloco()
        box.addLayout(linha(icone("shopee", tam=27), txt("Shopee", 19, INK, 650), None))
        self.conexao = txt("", 14, MUDO, 400, True)
        box.addWidget(self.conexao)
        box.addWidget(
            txt(
                "Teste a Open API antes de trocar sua senha. Uma busca específica pode falhar mesmo com os testes básicos funcionando.",
                14,
                MUDO,
                400,
                True,
            )
        )
        novo = botao("Configurar acesso", lambda: self.testar(True))
        apagar = botao("Esquecer", self.esquecer, "danger")
        testar = botao("Testar conexão", self.testar, "primary", "conectar")
        box.addLayout(linha(novo, apagar, None, testar))
        tela.addWidget(caixa)
        ml, corpo = bloco()
        corpo.addLayout(linha(icone("ml", tam=27), txt("Mercado Livre", 19, INK, 650), None))
        corpo.addWidget(
            txt(
                "Use um token OAuth autorizado, válido para essa consulta, ou importe a lista em CSV. O código de afiliado deve ser gerado na sua conta.",
                14,
                MUDO,
                400,
                True,
            )
        )
        csv = botao("Importar CSV", self.importar, "neutral", "arquivo")
        ml_btn = botao("Nova busca", self.ir_ml, "primary", "lupa")
        corpo.addLayout(linha(csv, None, ml_btn))
        tela.addWidget(ml)
        self.bloqueados.extend([novo, apagar, testar, csv, ml_btn])
        dois, meio = bloco()
        meio.addLayout(linha(icone("repetir", tam=25), txt("Trabalhar em dupla", 19, INK, 650), None))
        meio.addWidget(
            txt(
                "O “Já postei” passa a valer nos dois computadores, por uma pasta compartilhada do Google Drive ou do "
                "OneDrive. A marca chega quando ele sincronizar, não é na hora. Vão só o seu nome, "
                "o número do produto e a hora: nem senha, nem link.",
                14,
                MUDO,
                400,
                True,
            )
        )
        self.dupla_estado = txt("", 14, MUDO, 600, True)
        self.dupla_pasta = txt("", 13, MUDO, 400, True)
        meio.addWidget(self.dupla_estado)
        meio.addWidget(self.dupla_pasta)
        self.btn_sem_dupla = botao("Desligar", lambda: self.guardar_dupla(), "danger")
        self.btn_dupla = botao("Ligar", self.configurar_dupla, "primary", "pasta")
        meio.addLayout(linha(self.btn_sem_dupla, None, self.btn_dupla))
        tela.addWidget(dois)
        self.pintar_dupla()
        tela.addStretch()

    def ir_ml(self):
        self.loja("mercadolivre")
        self.selecionar(0)

    def atualizar_acesso(self):
        acesso = not self.isolado and tem_shopee()
        self.conexao.setText(
            "Dados de acesso disponíveis neste computador." if acesso else "Nenhum acesso salvo identificado."
        )

    def esquecer(self):
        if not self.confirmar(
            "Esquecer acesso", "Apagar os dados da Shopee salvos pelo QT Radar para este usuário do Windows?"
        ):
            return
        try:
            qt.cofre_apagar()
            self.atualizar_acesso()
        except OSError:
            self.conexao.setText("O Windows bloqueou a remoção das credenciais.")

    def pedir_acesso(self, shopee):
        nome = "Shopee" if shopee else "Mercado Livre"
        legenda = (
            "Use os dados da Open API de afiliados."
            if shopee
            else "Use um token OAuth autorizado. Ele vale somente para esta consulta."
        )
        d, box = dialogo(self, nome, legenda)
        if shopee:
            usuario = campo("", "AppID")
            usuario.setMaxLength(20)
            box.addWidget(usuario)
        segredo = campo("", "Senha da Open API" if shopee else "Token de acesso", True)
        box.addWidget(segredo)
        guardar = QCheckBox("Guardar neste usuário do Windows após resposta válida")
        if shopee and qt.cofre_disponivel():
            box.addWidget(guardar)
        btn = fechar_dialogo(box, d, "Continuar")

        def habilitar():
            btn.setEnabled(bool(segredo.text().strip() and (not shopee or usuario.text().strip().isdigit())))

        segredo.textChanged.connect(habilitar)
        if shopee:
            usuario.textChanged.connect(habilitar)
        habilitar()
        try:
            if not d.exec():
                return None
            if shopee:
                return (usuario.text().strip(), segredo.text().strip(), guardar.isChecked())
            return (segredo.text().strip(),)
        finally:
            segredo.clear()
            d.deleteLater()

    def importar(self):
        path, _ = QFileDialog.getOpenFileName(self, "Lista do Mercado Livre", "", "Listas CSV (*.csv)")
        if path:
            self.loja("mercadolivre")
            self.iniciar("csv", extras={"csv": path})

    def demonstrar(self):
        self.iniciar("demo")

    def testar(self, configurar=False):
        acesso = None
        if configurar or not tem_shopee():
            acesso = self.pedir_acesso(True)
            if not acesso:
                return
        self.iniciar("diagnostico", acesso, extras={"loja": "shopee"})

    def buscar(self):
        if self.trabalho:
            return
        try:
            lista = temas(self.consulta.text())
        except ValueError as erro:
            self.set_status("Confira os temas", str(erro), "aviso")
            self.mostrar_status()
            return
        shopee = self.atual == "shopee"
        acesso = None
        if not (tem_shopee() if shopee else os.getenv("ML_ACCESS_TOKEN")):
            acesso = self.pedir_acesso(shopee)
            if acesso is None:
                return
        if not self.isolado:
            if shopee:
                qt.registrar_busca(lista)  # entra também nos temas do radar
                self.contar_temas()
            else:
                qt.gravar_prefs(temas_ml=lista)
            self.pref["temas_shopee" if shopee else "temas_ml"] = lista
        self.iniciar("busca", acesso, extras={"temas": lista})

    def iniciar(self, modo, acesso=None, sem_mudar=False, extras=None):
        if self.trabalho:
            return
        if not sem_mudar:
            self.selecionar(0)
        dados = {
            "modo": modo,
            "loja": self.atual,
            "saida": self.pasta,
            "comissao": self.comissao.isChecked(),
            **self.filtros,
            **(extras or {}),
        }
        self.ultimo_modo = modo
        self.loja_executada = dados["loja"]
        self.detalhes = []
        if self.vigia and not modo.startswith("agenda"):
            self.vigia.pausar()  # a consulta dele passa na frente; terminar() devolve a vez
        self.tinha_conta = tem_shopee()
        self.trabalho = Tarefa(dados, acesso, self)
        self.inicio = time.monotonic()
        self.set_status(
            "Consultando…" if modo == "busca" else "Processando…", "Preparando os dados…", "ativo"
        )
        if sem_mudar:
            self.agenda_info.setText("Consultando a agenda do Windows…")
        self.faixa.atividade(True)
        self.marcar_tempo()
        self.relogio.start()
        for b in self.bloqueados:
            b.setEnabled(False)
        self.buscar_btn.setText("  Buscando…" if modo == "busca" else "  Aguarde…")
        self.trabalho.progresso.connect(self.andamento)
        self.trabalho.finished.connect(self.terminar)
        self.trabalho.start()

    def andamento(self, mensagem):
        if self.trabalho and not self.trabalho.parar.is_set():
            self.status_texto.setText(mensagem)
            if not self.detalhes or mensagem != self.detalhes[-1]:
                self.detalhes.append(mensagem)

    def marcar_tempo(self):
        tempo = int(time.monotonic() - self.inicio)
        self.duracao.setText(f"{tempo // 60:02}:{tempo % 60:02}")

    def terminar(self):
        tarefa = self.trabalho
        self.trabalho = None
        dados = tarefa.resultado
        tarefa.deleteLater()
        self.relogio.stop()
        if self.encerrando:
            return
        self.faixa.atividade(False)
        self.buscar_btn.setText("  Buscar ofertas")
        for b in self.bloqueados:
            b.setEnabled(True)
        self.detalhes.extend(dados.get("detalhes", []))
        status = dados.get("status", ("Operação interrompida", "Tente novamente.", "aviso"))
        if self.ultimo_modo.startswith("agenda"):
            if dados.get("agenda"):
                self.horarios.setText(", ".join(dados["agenda"]))
            self.agenda_info.setText(status[0] + " • " + status[1])
        self.canal_ativo = dados.get("canal")
        self.reler(self.canal_ativo)
        self.atualizar_acesso()
        self.set_status(*status, final=True)
        if self.vigia and not self.ultimo_modo.startswith("agenda"):
            self.vigia.retomar()
            conectou = self.ultimo_modo == "diagnostico" and status[2] == "ok"
            if conectou or (not self.tinha_conta and tem_shopee()):
                self.vigia.agora()

    def set_status(self, titulo, texto, nivel, final=False):
        ativo = nivel == "ativo"
        painel = bool(final and self.canal_ativo in self.paineis)
        ic, cor = {
            "aviso": ("erro", "#bd6518"),
            "ok": ("ok", "#0b9470"),
            "normal": ("radar", ROXO),
            "ativo": ("tempo", ROXO),
        }[nivel]
        self.sinal.setPixmap(ico(ic, cor, 26).pixmap(26, 26))
        self.status_titulo.setText(titulo)
        self.status_texto.setText(texto)
        self.barra.setVisible(ativo)
        self.duracao.setVisible(ativo)
        self.cancelar.setVisible(ativo and not self.ultimo_modo.startswith("agenda"))
        self.cancelar.setEnabled(True)
        self.mais.setVisible(bool(final and self.detalhes))
        self.testar_btn.setVisible(final and nivel == "aviso" and self.loja_executada == "shopee")
        self.ver.setVisible(painel and bool(self.paineis[self.canal_ativo]["itens"]))
        self.abrir_atual.setVisible(painel)
        if final and self.tela.currentIndex() == 0:
            self.mostrar_status()

    def mostrar_status(self):
        QTimer.singleShot(0, lambda: self.tela.widget(0).ensureWidgetVisible(self.status, 0, 6))

    def cancelar_tarefa(self):
        if self.trabalho:
            self.trabalho.parar.set()
            self.cancelar.setEnabled(False)
            self.status_titulo.setText("Cancelando…")
            self.status_texto.setText("Aguardando a chamada em andamento terminar.")

    def abrir_detalhes(self):
        from PySide6.QtWidgets import QPlainTextEdit

        d, box = dialogo(
            self, "Detalhes da operação", "Etapas executadas nesta janela. Credenciais não são exibidas."
        )
        d.resize(620, 420)
        log = QPlainTextEdit("\n".join(self.detalhes))
        log.setReadOnly(True)
        box.addWidget(log)
        box.addLayout(linha(None, botao("Fechar", d.accept, "primary")))
        d.exec()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "auto"):
            self.layout().activate()
            self.caixa_recado.encostar()
        # menos cartões por linha em janelas estreitas, sem cortar a tela
        if hasattr(self, "auto") and self.colunas_destaque() != self.colunas_atuais:
            self.mostrar_destaques()

    def closeEvent(self, event):
        """Some na hora. Se há consulta em curso, ela termina escondida e só então o programa sai."""
        self.hide()
        super().closeEvent(event)
        if not self.encerrando:
            self.encerrar()
            self.tentar_sair()

    def encerrar(self):
        self.encerrando = True
        for relogio in (self.auto, self.tique, self.relogio):
            relogio.stop()
        self.faixa.atividade(False)
        if self.trabalho and not self.ultimo_modo.startswith("agenda"):
            self.trabalho.parar.set()
        if self.vigia:
            self.vigia.encerrar()
        if self.fotos:
            self.fotos.encerrar()
        if self.dupla:
            self.dupla.encerrar()

    def ocupada(self):
        return bool((self.trabalho and self.trabalho.isRunning()) or (self.vigia and self.vigia.isRunning()))

    def tentar_sair(self):
        """Avisa que o programa pode sair, assim que a tarefa e a Vigia tiverem terminado."""
        if self.ocupada():
            QTimer.singleShot(100, self.tentar_sair)
        else:
            self.encerrada.emit()


def abrir_aplicativo():
    preparar_log()
    app = QApplication.instance() or QApplication([])
    configurar(app)
    app.setQuitOnLastWindowClosed(False)  # a janela some antes de a consulta em curso terminar
    janela = Radar()
    janela.encerrada.connect(app.quit)
    janela.show()
    saida = app.exec()
    janela.vigia.wait()  # já terminou: só garante que a thread fechou antes de o objeto sumir
    return saida
