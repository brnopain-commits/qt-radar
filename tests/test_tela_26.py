"""Tela da 2.6.0: topo vivo, Resultados com o radar, copiar, "Já postei" e fechar. Sem rede e sem conta."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

import desktop_qt as ui
import execucao_qt as operacao
import mensagem
import qt_radar as qt

INICIO = datetime(2026, 12, 22, 14, 32, 10, tzinfo=qt.FUSO)


class VigiaFalso(QObject):
    """O mesmo do contrato 2.2: guarda as chamadas e deixa o teste emitir os sinais."""

    estado = Signal(dict)
    visitou = Signal(dict)
    conferiu = Signal(str, dict)
    finished = Signal()

    def __init__(self):
        super().__init__()
        self.chamadas = []

    def __getattr__(self, nome):
        if nome in ("start", "configurar", "agora", "conferir", "pausar", "retomar", "encerrar"):
            return lambda *a: self.chamadas.append((nome, *a))
        raise AttributeError(nome)

    def isRunning(self):
        return False


class FotosFalsas(QObject):
    pronta = Signal(str, QImage)

    def __init__(self):
        super().__init__()
        self.pedidas = []

    def pedir(self, url):
        self.pedidas.append(url)

    def encerrar(self):
        self.pedidas.append("encerrar")


def item(n, agora=INICIO, **extra):
    """Oferta fictícia no formato do snapshot (contrato 2.1)."""
    x = {
        "pos": n, "id": str(n), "ref": f"shopee24:7:{n}", "nome": f"Produto de teste {n:03}", "loja": "Loja Fictícia",
        "loja_id": "7", "selo_loja": "Preferida", "tema": "air fryer", "afiliado": True,
        "link": f"https://s.shopee.com.br/teste{n}", "img": f"https://cf.shopee.com.br/file/teste{n}",
        "preco": 6098, "preco_txt": "R$ 60,98", "variantes": False, "base": None, "base_txt": "",
        "queda": None, "queda_txt": "", "desconto": 40.0, "desconto_txt": "40%", "ganho": 183,
        "ganho_txt": "R$ 1,83", "comissao_txt": "3%", "nota_txt": "4,8", "vendas": 2263,
        "vendedor_aprovado": True, "vendedor_txt": "Vendedor 4,9 ★", "triagem": "Conferir desconto",
        "confianca": {"nivel": "provavel", "pontos": 62, "motivos": ["Confira a opção exata."]},
        "hist": [["2026-12-20", 6098], ["2026-12-21", 6098], ["2026-12-22", 6098]],
        "origem_manual": False, "manual_em": None, "visto": (agora - timedelta(minutes=12)).isoformat(),
        "primeira": agora.isoformat(), "nova": False, "novo_em": "", "novo_motivo": "",
    }
    x.update(extra)
    return x


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ui.configurar(cls.app)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.conta = True
        for p in [
            patch.dict(os.environ, APPDATA=str(self.tmp / "conta"), SHOPEE_APP_ID="", SHOPEE_APP_SECRET=""),
            patch.object(qt, "cofre_ler", side_effect=AssertionError),
            patch.object(ui, "tem_shopee", side_effect=lambda: self.conta),
            patch("urllib.request.OpenerDirector.open", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ]:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.t = INICIO
        self.vigia, self.fotos = VigiaFalso(), FotosFalsas()
        self.w = None

    def abrir(self, largura=1124, altura=770):
        self.w = ui.Radar(self.tmp / "saida", isolado=True, vigia=self.vigia, fotos=self.fotos)
        self.w.tique.stop()  # o teste é quem marca o tempo
        self.w.agora = lambda: self.t
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(largura, altura)
        self.w.show()
        self.w.reler()
        self.app.processEvents()
        self.addCleanup(self.w.close)
        return self.w

    def ativar(self, w):
        """Janela de verdade (no offscreen), para o teste ter foco e mouse."""
        w.hide()
        w.setAttribute(Qt.WA_DontShowOnScreen, False)
        w.show()
        w.activateWindow()
        QTest.qWait(50)
        if not w.isActiveWindow():
            self.skipTest("Sem janela ativa neste ambiente.")
        return w

    def gravar(self, itens, quando=None, **extra):
        quando = (quando or self.t).isoformat()
        dados = {"versao": "2.6.0", "plataforma": "Shopee", "temas": [], "estado": "ok", "gerado_em": quando,
                 "tentativa": {"quando": quando, "hora": quando[11:19], "estado": "ok", "tema": "air fryer",
                               "erro": None},
                 "hora": "", "novas": 0, "descartadas": 0, "total": len(itens), "motivos": [], "itens": itens}
        dados.update(extra)
        pasta = self.tmp / "saida" / "Shopee"
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / qt.SNAPSHOT_ARQUIVO).write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")

    def visitar(self, itens, tema="air fryer"):
        self.gravar(itens)
        self.vigia.visitou.emit({"estado": "ok", "tema": tema, "quando": self.t.isoformat(), "novas": 0,
                                 "total": len(itens), "requisicoes": 4, "erro": None})
        self.app.processEvents()

    def estado(self, fase="esperando", motivo="intervalo", tema="ssd", segundos=92):
        proxima = (self.t + timedelta(seconds=segundos)).isoformat() if segundos else ""
        self.vigia.estado.emit({"fase": fase, "motivo": motivo, "tema": tema, "proxima": proxima, "mensagem": ""})
        self.app.processEvents()

    def assentar(self):
        for _ in range(5):
            self.app.processEvents()

    def ids(self, cartoes):
        return [c.id for c in cartoes]

    def na_tela(self, pai):
        self.app.processEvents()
        return [r.text() for r in pai.findChildren(QLabel) if r.isVisibleTo(self.w) and r.text()]

    def recado(self):
        return self.w.caixa_recado.rotulo.text() if self.w.caixa_recado.isVisible() else ""

    def rolagem(self, aba):
        return self.w.tela.widget(aba).verticalScrollBar()


class Topo(Base):
    def test_largura_colunas_e_botao_sem_rolar(self):
        self.gravar([item(n) for n in range(30)])
        for largura, altura, colunas, total in ((1536, 780, 6, 6), (1124, 770, 4, 4), (852, 700, 2, 4),
                                                (1920, 1010, 6, 6)):
            with self.subTest(largura):
                w = self.abrir(largura, altura)
                self.assertEqual((w.colunas_atuais, len(w.cartoes)), (colunas, total))
                caixa = w.destaques_caixa
                fim = max(c.mapTo(caixa, QPoint(c.width(), 0)).x() for c in w.cartoes)
                self.assertLessEqual(caixa.width() - fim, 45)
                larguras = [c.width() for c in w.cartoes]
                self.assertLessEqual(max(larguras) - min(larguras), 1)
                self.assertEqual(len({c.height() for c in w.cartoes}), 1)
                base = w.cartoes[0].b_abrir.mapTo(w, QPoint(0, w.cartoes[0].b_abrir.height())).y()
                self.assertLess(base, altura)
                self.assertEqual(w.tela.widget(0).horizontalScrollBar().maximum(), 0)
                w.close()

    def test_em_alta_vai_na_linha_da_idade_sem_selo(self):
        self.gravar([item(1, em_alta=True, tema=""), item(2, em_alta=False), item(3)])
        w = self.abrir()
        primeiro = w.cartoes[0]
        self.assertEqual(primeiro.idade.text(), "Em alta na Shopee · visto há 12 min")
        self.assertTrue(primeiro.idade.visivel()[-1].endswith("visto há 12 min"))  # a idade nunca é cortada
        self.assertIn("Não quer dizer que o preço caiu.", primeiro.toolTip())
        self.assertEqual([primeiro.selo.text(), primeiro.novo.isVisible()], [w.cartoes[1].selo.text(), False])
        for outro in w.cartoes[1:]:
            self.assertEqual(outro.idade.text(), "visto há 12 min")
            self.assertNotIn("segundo a Shopee", outro.toolTip())
        w.renovar_ofertas()
        self.assertEqual(primeiro.idade.text(), "Em alta na Shopee · visto há 12 min")

    def test_cartao_completo_e_sem_prometer(self):
        self.gravar([item(1, variantes=True, hist=[]), item(2)])
        w = self.abrir()
        textos = self.na_tela(w.cartoes[0])
        for esperado in ("Preço varia por opção", "a partir de", "R$ 60,98", "Você ganha ~R$ 1,83 (3%)",
                         "★ 4,8 · 2.263 vendidos", "Loja Fictícia · Preferida", "visto há 12 min"):
            self.assertIn(esperado, textos)
        self.assertNotIn("40", " ".join(textos))  # desconto da loja só na dica
        self.assertIn("anunciado pela loja, não confirmado", w.cartoes[0].toolTip())
        outro = self.na_tela(w.cartoes[1])
        self.assertIn("A conferir · 2 de 7 dias", outro)  # o preço de hoje não conta
        self.assertNotIn("a partir de", outro)

    def test_nome_comprido_cabe_em_duas_linhas_e_fica_inteiro_na_dica(self):
        nome = "Fritadeira Elétrica Sem Óleo Digital <b>Preta</b> " * 4
        self.gravar([item(1, nome=nome, loja="Loja de Nome Muito Comprido Mesmo do Brasil"), item(2)])
        w = self.abrir()
        rotulo = w.cartoes[0].nome
        self.assertEqual(len(rotulo.visivel()), 2)
        self.assertTrue(rotulo.visivel()[1].endswith("…"))
        self.assertIn("&lt;b&gt;Preta", rotulo.toolTip())  # nome da loja não vira formatação
        self.assertTrue(w.cartoes[0].loja.visivel()[0].endswith("… · Preferida"))
        self.assertEqual(w.cartoes[0].height(), w.cartoes[1].height())

    def test_selo_novo_dura_meia_hora_e_nao_muda_a_altura(self):
        self.gravar([item(1, nova=True, novo_em=INICIO.isoformat()), item(2)])
        w = self.abrir()
        self.assertTrue(w.cartoes[0].novo.isVisible())
        self.assertFalse(w.cartoes[1].novo.isVisible())
        self.assertEqual(w.cartoes[0].height(), w.cartoes[1].height())
        self.t += timedelta(minutes=31)
        w.reler()
        self.assertFalse(w.cartoes[0].novo.isVisible())

    def test_andamento_conta_o_que_o_radar_faz(self):
        self.gravar([item(n, novo_em=(INICIO - timedelta(minutes=20)).isoformat() if n < 3 else "")
                     for n in range(118)])
        w = self.abrir()
        self.estado()
        texto = w.destaques_estado.text()
        for parte in ("118 ofertas", "3 novas na última hora", "próximo tema em 01:32"):
            self.assertIn(parte, texto)
        self.t += timedelta(seconds=30)
        w.pulsar()
        self.assertIn("em 01:02", w.destaques_estado.text())
        self.estado(fase="visitando", tema="air fryer", segundos=0)
        self.assertTrue(w.destaques_estado.text().startswith("Olhando air fryer…"))
        self.assertEqual(w.btn_todas.text(), "Ver todas (118)")

    def test_limite_instavel_e_acesso_tem_frase_e_hora_da_volta(self):
        self.gravar([item(1)])
        w = self.abrir()
        for motivo, trecho, conexoes in (("limite", "pediu uma pausa", False), ("falhas", "não está respondendo", False),
                                         ("acesso", "recusou o acesso", True)):
            with self.subTest(motivo):
                self.estado(motivo=motivo, segundos=1800)
                self.assertTrue(w.linha_aviso.isVisible())
                self.assertIn(trecho, w.destaques_aviso.text())
                self.assertIn("às 15:02", w.destaques_aviso.text())
                self.assertEqual(w.btn_conexoes.isVisible(), conexoes)
                self.assertEqual(self.ids(w.cartoes), ["1"])  # a lista continua
        self.estado()
        self.assertFalse(w.linha_aviso.isVisible())

    def test_vazio_ocupa_a_largura_e_explica(self):
        w = self.abrir()
        self.estado(fase="visitando", tema="ssd", segundos=0)
        self.assertEqual(w.vazio_titulo.text(), "Procurando ofertas…")
        self.assertGreaterEqual(w.vazio_texto.width(), 400)
        self.visitar([], "geladeira")
        self.assertIn("Já olhei 1 de", w.vazio_texto.text())
        self.estado(motivo="limite", segundos=1800)
        self.assertIn("às 15:02", w.vazio_texto.text())
        w.temas_vistos = {str(n) for n in range(w.total_temas)}
        self.estado()
        self.assertIn("Nenhuma oferta passou", w.vazio_titulo.text())
        self.assertIn("7 dias sem queda de verdade saem da lista", w.vazio_texto.text())
        self.assertIn("o radar continua olhando", w.vazio_texto.text())
        self.assertNotIn("Filtros", w.vazio_texto.text())  # baixar o filtro não traz esses produtos de volta
        self.visitar([item(1)])
        self.assertFalse(w.vazio.isVisible())
        self.assertEqual(self.ids(w.cartoes), ["1"])

    def test_sem_conta_leva_a_conexoes_e_nada_escreve_fora_da_tela(self):
        self.conta = False
        w = self.abrir(1536, 780)
        self.estado(fase="sem_conta", tema="", segundos=0)
        self.assertEqual(w.vazio_botao.text().strip(), "Conectar Shopee")
        self.assertGreaterEqual(w.vazio_texto.width(), 400)
        antes = w.status_titulo.text()
        for clicar in (w.vazio_botao, w.btn_atualizar):
            w.selecionar(0)
            clicar.click()
            self.assertEqual(w.tela.currentIndex(), 3)
        self.assertEqual(w.status_titulo.text(), antes)
        self.assertNotIn(("agora",), self.vigia.chamadas)
        # Buscar com o campo vazio escreve o motivo e leva a tela até ele
        w.selecionar(0)
        w.consulta.clear()
        w.buscar_btn.click()
        QTest.qWait(30)
        area = w.tela.widget(0)
        y = w.status_titulo.mapTo(area.viewport(), QPoint(0, 0)).y()
        self.assertTrue(0 <= y < area.viewport().height(), y)

    def test_conta_removida_com_lista_na_tela_avisa(self):
        self.gravar([item(1)])
        w = self.abrir()
        self.estado(fase="sem_conta", tema="", segundos=0)
        self.assertIn("falta conectar", w.destaques_aviso.text())
        self.assertTrue(w.btn_conexoes.isVisible())

    def test_falha_ao_ler_o_arquivo_mantem_a_lista(self):
        self.gravar([item(1), item(2)])
        w = self.abrir()
        with patch.object(qt, "ler_snapshot", return_value=None):
            w.reler()
        self.assertEqual(self.ids(w.cartoes), ["1", "2"])

    def test_snapshot_da_versao_anterior_abre(self):
        velho = item(1)
        for campo in ("visto", "primeira", "novo_em", "novo_motivo"):
            del velho[campo]
        self.gravar([dict(velho, nova=True)], quando=INICIO - timedelta(hours=2, minutes=5), versao="2.5.1")
        w = self.abrir()
        self.assertEqual(w.cartoes[0].idade.text(), "visto há 2 h 5 min")
        self.assertFalse(w.cartoes[0].novo.isVisible())

    def test_foto_chega_depois_e_so_no_cartao_certo(self):
        self.gravar([item(1), item(2)])
        w = self.abrir()
        self.assertEqual(sorted(set(self.fotos.pedidas)), [item(1)["img"], item(2)["img"]])
        imagem = QImage(240, 120, QImage.Format_RGB32)
        imagem.fill(Qt.red)
        self.fotos.pronta.emit(item(2)["img"], imagem)
        self.assertEqual([c.foto.tem_foto for c in w.cartoes], [False, True])

    def test_mouse_em_cima_segura_a_lista_por_dois_minutos(self):
        self.gravar([item(n) for n in range(8)])
        w = self.abrir()
        botoes = [c.b_abrir for c in w.cartoes]
        with patch.object(w, "mouse_na_lista", return_value=True):
            self.visitar([item(n) for n in range(20, 28)])
            self.assertEqual([c.b_abrir for c in w.cartoes], botoes)
            self.assertEqual(self.ids(w.cartoes), ["0", "1", "2", "3"])
            self.assertEqual(self.recado(), "Lista nova")
            self.t += timedelta(seconds=119)
            w.pulsar()
            self.assertEqual([c.b_abrir for c in w.cartoes], botoes)
            self.t += timedelta(seconds=1)
            w.pulsar()
            self.assertEqual(self.ids(w.cartoes), ["20", "21", "22", "23"])
            self.assertEqual(self.recado(), "")

    def test_mouse_de_verdade_sobre_o_bloco(self):
        self.gravar([item(n) for n in range(8)])
        w = self.ativar(self.abrir())
        botao = w.cartoes[1].b_copiar
        QCursor.setPos(botao.mapToGlobal(QPoint(5, 5)))
        self.addCleanup(QCursor.setPos, 0, 0)
        self.assertTrue(w.mouse_na_lista())
        self.visitar([item(n) for n in range(20, 28)])
        self.assertIs(w.cartoes[1].b_copiar, botao)
        QCursor.setPos(w.mapToGlobal(QPoint(20, 20)))  # menu lateral
        w.pulsar()
        self.assertEqual(w.cartoes[1].id, "21")
        # página rolada: o bloco saiu da vista, então o mouse não está sobre ele
        w.resize(1124, 600)
        self.assentar()
        self.rolagem(0).setValue(self.rolagem(0).maximum())
        QCursor.setPos(w.tela.widget(0).viewport().mapToGlobal(QPoint(200, 560)))
        self.assertFalse(w.mouse_na_lista())

    def test_mouse_saiu_ou_mostrar_aplica_na_hora(self):
        self.gravar([item(n) for n in range(8)])
        w = self.abrir()
        for passo in ("saiu", "mostrar"):
            with self.subTest(passo):
                inicio = 30 if passo == "saiu" else 50
                with patch.object(w, "mouse_na_lista", return_value=True):
                    self.visitar([item(n) for n in range(inicio, inicio + 8)])
                    self.assertNotEqual(w.cartoes[0].id, str(inicio))
                    if passo == "mostrar":
                        w.caixa_recado.acao.click()
                w.pulsar()
                self.assertEqual(w.cartoes[0].id, str(inicio))

    def test_no_meio_de_um_clique_o_cartao_nao_troca_de_produto(self):
        self.gravar([item(n) for n in range(8)])
        w = self.abrir()
        with patch.object(ui.QGuiApplication, "mouseButtons", return_value=Qt.LeftButton):
            self.visitar([item(n) for n in range(20, 28)])
            w.pulsar()
            self.assertEqual(w.cartoes[0].id, "0")
        w.pulsar()  # soltou o botão
        self.assertEqual(w.cartoes[0].id, "20")

    def test_cartao_reaproveitado_nao_herda_nada_da_oferta_anterior(self):
        self.gravar([item(1, variantes=True, nova=True, novo_em=INICIO.isoformat())])
        w = self.abrir()
        imagem = QImage(240, 120, QImage.Format_RGB32)
        self.fotos.pronta.emit(item(1)["img"], imagem)
        w.cartoes[0].b_abrir.click()
        w.cartoes[0].b_copiar.click()
        self.visitar([item(2)])
        c = w.cartoes[0]
        self.assertEqual(c.id, "2")
        self.assertFalse(c.b_copiar.isEnabled() or c.foto.tem_foto or c.novo.isVisible() or c.b_postei.isVisible())
        self.assertNotIn("a partir de", self.na_tela(c))
        self.assertIn("Produto de teste 002", c.b_abrir.accessibleName())
        self.fotos.pronta.emit(item(1)["img"], imagem)  # foto atrasada da oferta anterior
        self.assertFalse(c.foto.tem_foto)

    def test_segurando_nao_deixa_copiar_o_preco_velho(self):
        self.gravar([item(1)])
        w = self.abrir()
        w.cartoes[0].b_abrir.click()
        self.assertTrue(w.cartoes[0].b_copiar.isEnabled())
        with patch.object(w, "mouse_na_lista", return_value=True):
            self.visitar([item(1, preco=9900, preco_txt="R$ 99,00")])
            self.assertFalse(w.cartoes[0].b_copiar.isEnabled())
            self.visitar([item(2)])
            self.assertIn("saiu da lista", w.cartoes[0].b_copiar.toolTip())

    def test_aviso_nao_empurra_os_botoes_sob_o_mouse(self):
        self.gravar([item(1)])
        w = self.abrir()
        with patch.object(w, "mouse_na_lista", return_value=True):
            self.estado(motivo="limite", segundos=1800)
            self.assertFalse(w.linha_aviso.isVisible())
        w.pulsar()
        self.assertTrue(w.linha_aviso.isVisible())


class Copiar(Base):
    def setUp(self):
        super().setUp()
        QGuiApplication.clipboard().setText("antes")
        self.gravar([item(n, variantes=n == 1) for n in range(1, 9)])
        self.abrir()

    def test_apagado_aceso_e_o_texto_copiado(self):
        c = self.w.cartoes[0]
        self.assertFalse(c.b_copiar.isEnabled())
        self.assertIn("Abra", c.b_copiar.toolTip())
        with patch.object(self.w, "abrir_link") as abrir:
            c.b_abrir.click()
        abrir.assert_called_once_with("https://s.shopee.com.br/teste1")
        self.assertIn(("conferir", "1"), self.vigia.chamadas)
        self.assertTrue(c.b_copiar.isEnabled())
        self.assertFalse(self.w.cartoes[1].b_copiar.isEnabled())  # só a que ele abriu
        c.b_copiar.click()
        texto = QGuiApplication.clipboard().text()
        self.assertIn("a partir de R$ 60,98", texto)
        self.assertIn("https://s.shopee.com.br/teste1", texto)
        self.assertEqual(texto.splitlines()[-1], mensagem.AVISO)
        self.assertEqual(self.recado(), "Copiado. Confira preço e frete na Shopee antes de postar.")

    def test_preco_mudou_apaga_de_novo(self):
        self.w.cartoes[1].b_abrir.click()
        self.assertTrue(self.w.cartoes[1].b_copiar.isEnabled())
        self.visitar([item(n, preco=5000 if n == 2 else 6098) for n in range(1, 9)])
        self.assertFalse(self.w.cartoes[1].b_copiar.isEnabled())
        self.assertIn("mudou", self.w.cartoes[1].b_copiar.toolTip())
        self.assertEqual(QGuiApplication.clipboard().text(), "antes")

    def test_quinze_minutos_depois_apaga(self):
        self.w.cartoes[0].b_abrir.click()
        self.t += timedelta(minutes=14, seconds=59)
        self.w.renovar_ofertas()
        self.assertTrue(self.w.cartoes[0].b_copiar.isEnabled())
        self.t += timedelta(seconds=1)
        # o clique confere de novo, mesmo que o botão ainda não tenha sido redesenhado
        self.w.cartoes[0].b_copiar.click()
        self.assertFalse(self.w.cartoes[0].b_copiar.isEnabled())
        self.assertEqual(QGuiApplication.clipboard().text(), "antes")
        self.assertIn("15 min", self.recado())

    def test_o_tempo_apaga_sozinho_sem_clique(self):
        self.w.cartoes[0].b_abrir.click()
        self.t += timedelta(minutes=16)
        for _ in range(10):
            self.w.pulsar()
        self.assertFalse(self.w.cartoes[0].b_copiar.isEnabled())

    def test_conferir_devolve_preco_novo_e_mantem_a_liberacao(self):
        self.w.cartoes[1].b_abrir.click()
        novo = item(2, preco=5500, preco_txt="R$ 55,00", visto=self.t.isoformat())
        self.gravar([item(1, variantes=True), novo, *[item(n) for n in range(3, 9)]])
        self.vigia.conferiu.emit("2", {"resultado": "mudou", "preco_antes": 6098, "preco": 5500, "item": novo,
                                       "motivo": ""})
        c = self.w.cartoes[1]
        self.assertEqual((c.id, c.preco.text(), c.idade.text()), ("2", "R$ 55,00", "visto agora"))
        self.assertTrue(c.b_copiar.isEnabled())
        self.assertIn("R$ 55,00", self.recado())
        c.b_copiar.click()
        self.assertIn("R$ 55,00", QGuiApplication.clipboard().text())

    def test_preco_mudou_depois_de_copiar_pede_para_copiar_de_novo(self):
        self.w.cartoes[1].b_abrir.click()
        self.w.cartoes[1].b_copiar.click()
        novo = item(2, preco=9900, preco_txt="R$ 99,00")
        self.gravar([item(1), novo])
        self.vigia.conferiu.emit("2", {"resultado": "mudou", "preco_antes": 6098, "preco": 9900, "item": novo,
                                       "motivo": ""})
        self.assertIn("Copie de novo", self.recado())
        self.assertNotIn("2", self.w.copiados)

    def test_oferta_que_saiu_nao_copia_nem_se_a_tela_segurar(self):
        self.w.cartoes[1].b_abrir.click()
        with patch.object(self.w, "mouse_na_lista", return_value=True):
            self.vigia.conferiu.emit("2", {"resultado": "saiu", "item": None, "motivo": "vendedor reprovado"})
            self.assertFalse(self.w.cartoes[1].b_copiar.isEnabled())
            self.assertIn("vendedor reprovado", self.w.cartoes[1].b_copiar.toolTip())
        self.assertIn("Não poste", self.recado())
        # voltou a aparecer numa visita posterior: vale de novo
        self.t += timedelta(minutes=3)
        self.visitar([item(2, visto=self.t.isoformat())])
        self.assertEqual(self.w.cartoes[0].b_copiar.toolTip(), "Abra a oferta antes de copiar.")

    def test_sem_resposta_nao_muda_nada(self):
        self.w.cartoes[1].b_abrir.click()
        self.vigia.conferiu.emit("2", {"resultado": "sem_resposta", "item": None, "motivo": ""})
        self.assertTrue(self.w.cartoes[1].b_copiar.isEnabled())
        self.assertEqual(self.w.cartoes[1].preco.text(), "R$ 60,98")

    def test_clique_no_copiar_apagado_explica(self):
        QTest.mouseClick(self.w.cartoes[0].b_copiar, Qt.LeftButton)
        self.assertIn("Abra a oferta", self.recado())
        self.assertEqual(QGuiApplication.clipboard().text(), "antes")

    def test_area_de_transferencia_presa_nao_diz_que_copiou(self):
        self.w.cartoes[0].b_abrir.click()

        class Presa:
            def setText(self, texto):
                pass

            def text(self):
                return "de outro programa"

        with patch.object(ui.QGuiApplication, "clipboard", return_value=Presa()):
            self.w.cartoes[0].b_copiar.click()
        self.assertIn("não deixou copiar", self.recado())
        self.assertEqual(self.w.copiados, set())

    def test_ja_postei_sai_do_topo_puxa_a_proxima_e_desfaz(self):
        c = self.w.cartoes[0]
        self.assertFalse(c.b_postei.isVisible())
        altura = c.height()
        c.b_abrir.click()
        c.b_copiar.click()
        self.app.processEvents()
        self.assertTrue(c.b_postei.isVisible())
        self.assertEqual(c.height(), altura)
        c.b_postei.click()
        self.assertEqual(self.ids(self.w.cartoes), ["2", "3", "4", "5"])
        self.assertIn("1", mensagem.ler_postados(self.w.pasta / "Shopee", self.t))
        self.w.caixa_recado.acao.click()  # Desfazer
        self.assertEqual(self.ids(self.w.cartoes), ["1", "2", "3", "4"])
        self.assertEqual(mensagem.ler_postados(self.w.pasta / "Shopee", self.t), {})

    def test_duplo_clique_em_ja_postei_marca_uma_so(self):
        for n in (0, 1):  # a vizinha também foi copiada: ela entra no lugar já com "Já postei"
            self.w.cartoes[n].b_abrir.click()
            self.w.cartoes[n].b_copiar.click()
        self.assentar()
        botao = self.w.cartoes[0].b_postei
        QTest.mouseClick(botao, Qt.LeftButton)
        self.assertEqual(self.w.cartoes[0].id, "2")
        abriu = self.vigia.chamadas.count(("conferir", "2"))
        QTest.mouseDClick(botao, Qt.LeftButton)
        QTest.mouseClick(self.w.cartoes[0].b_abrir, Qt.LeftButton)
        self.assertEqual(list(mensagem.ler_postados(self.w.pasta / "Shopee", self.t)), ["1"])
        self.assertEqual(self.vigia.chamadas.count(("conferir", "2")), abriu)
        QTest.qWait(650)  # passou o tempo do duplo clique: o botão volta a valer
        QTest.mouseClick(botao, Qt.LeftButton)
        self.assertEqual(sorted(mensagem.ler_postados(self.w.pasta / "Shopee", self.t)), ["1", "2"])

    def test_duplo_clique_em_resultados_nao_marca_e_desfaz(self):
        self.w.ver_todas()
        linha = self.w.linhas_radar[0]
        linha.b_abrir.click()
        linha.b_copiar.click()
        self.assentar()
        QTest.mouseClick(linha.b_postei, Qt.LeftButton)
        self.assertEqual(linha.b_postei.text(), "Desfazer")  # mesmo lugar, ação contrária
        QTest.mouseClick(linha.b_postei, Qt.LeftButton)
        self.assertEqual(list(mensagem.ler_postados(self.w.pasta / "Shopee", self.t)), ["1"])

    def test_oferta_aberta_nao_some_do_topo_antes_de_copiar(self):
        velhas = [item(n) for n in range(1, 9)]
        self.w.cartoes[3].b_abrir.click()
        self.visitar([item(20), item(21), *velhas])
        self.assertEqual(self.ids(self.w.cartoes), ["20", "21", "1", "4"])
        self.assertTrue(self.w.cartoes[3].b_copiar.isEnabled())
        self.t += timedelta(minutes=15)
        self.visitar([item(20), item(21), *velhas])
        self.assertEqual(self.ids(self.w.cartoes), ["20", "21", "1", "2"])

    def test_oferta_aberta_que_saiu_da_lista_ou_foi_postada_sai_do_topo(self):
        for n in (2, 3):
            self.w.cartoes[n].b_abrir.click()
        self.w.marcar_postado("3")
        self.visitar([item(n) for n in (20, 21, 22, 23, 24, 3)])  # a 4 foi reprovada; a 3, postada
        self.assertEqual(self.ids(self.w.cartoes), ["20", "21", "22", "23"])

    def test_abertas_nao_passam_do_numero_de_cartoes(self):
        self.w.resize(1536, 780)
        self.assentar()
        self.assertEqual(len(self.w.cartoes), 6)
        for c in self.w.cartoes:
            c.b_abrir.click()
        self.visitar([item(20), *[item(n) for n in range(1, 9)]])
        self.assertEqual(self.ids(self.w.cartoes), ["1", "2", "3", "4", "5", "6"])
        self.w.resize(1124, 770)
        self.assentar()
        self.assertEqual(self.ids(self.w.cartoes), ["1", "2", "3", "4"])

    def test_produto_repetido_na_lista_nao_cria_cartao_a_mais(self):
        self.w.cartoes[3].b_abrir.click()
        self.visitar([item(20), item(21), *[item(n) for n in range(1, 9)], item(20), item(21), item(4)])
        self.assertEqual(self.ids(self.w.cartoes), ["20", "21", "1", "4"])

    def test_aberta_em_resultados_nao_fura_a_fila_do_topo(self):
        self.w.ver_todas()
        self.w.linhas_radar[7].b_abrir.click()
        self.visitar([item(n) for n in range(1, 9)])
        self.assertEqual(self.ids(self.w.cartoes), ["1", "2", "3", "4"])

    def test_abrir_com_a_lista_segurada_mostra_o_preco_que_vai_no_texto(self):
        with patch.object(self.w, "mouse_na_lista", return_value=True):
            self.visitar([item(2, preco=9900, preco_txt="R$ 99,00"), item(1)])
            self.assertEqual(self.w.cartoes[1].preco.text(), "R$ 60,98")  # ainda segurada
            self.w.cartoes[1].b_abrir.click()
            self.assertEqual(self.ids(self.w.cartoes), ["1", "2", "3", "4"])
            self.assertEqual(self.w.cartoes[1].preco.text(), "R$ 99,00")
            self.w.cartoes[1].b_copiar.click()
        self.assertIn("R$ 99,00", QGuiApplication.clipboard().text())

    def test_mudou_sem_preco_diferente_nao_avisa(self):
        for antes in (None, 6098):
            with self.subTest(antes):
                self.w.recado = None
                self.w.cartoes[1].b_abrir.click()
                self.w.cartoes[1].b_copiar.click()
                self.w.recado = None
                self.vigia.conferiu.emit("2", {"resultado": "mudou", "preco_antes": antes, "preco": 6098,
                                               "item": item(2), "motivo": ""})
                self.assertEqual(self.recado(), "")
                self.assertIn("2", self.w.copiados)  # o texto copiado continua certo

    def test_sem_preco_anterior_ainda_avisa_quem_ja_copiou_outro_preco(self):
        novo = item(2, preco=5500, preco_txt="R$ 55,00")
        self.w.cartoes[1].b_abrir.click()
        self.w.cartoes[1].b_copiar.click()
        self.vigia.conferiu.emit("2", {"resultado": "mudou", "preco_antes": None, "preco": 5500, "item": novo,
                                       "motivo": ""})
        self.assertIn("Copie de novo", self.recado())

    def test_postados_continuam_em_resultados_com_desfazer(self):
        for n in range(1, 9):
            mensagem.marcar_postado(self.w.pasta / "Shopee", str(n), self.t)
        self.w.reler()
        self.assertEqual(self.w.cartoes, [])
        self.assertIn("já postou todas", self.w.vazio_titulo.text())
        self.w.ver_todas()
        linha = self.w.linhas_radar[0]
        self.assertEqual(len(self.w.linhas_radar), 8)
        self.assertIn("você postou em 22/12", linha.idade.text())
        self.assertEqual(linha.b_postei.text(), "Desfazer")
        linha.b_postei.click()
        self.assertNotIn("1", mensagem.ler_postados(self.w.pasta / "Shopee", self.t))

    def test_nao_guardou_o_ja_postei_avisa(self):
        self.w.cartoes[0].b_abrir.click()
        self.w.cartoes[0].b_copiar.click()
        with patch.object(mensagem, "marcar_postado", return_value=False):
            self.w.cartoes[0].b_postei.click()
        self.assertEqual(self.w.cartoes[0].id, "1")
        self.assertIn("Não consegui guardar", self.recado())

    def test_nada_na_tela_chama_a_oferta_de_conferida(self):
        self.w.cartoes[0].b_abrir.click()
        self.w.cartoes[0].b_copiar.click()
        tudo = " ".join(self.na_tela(self.w.destaques_caixa) + [self.recado()]).casefold()
        for palavra in ("conferida", "confirmada", "aprovada"):
            self.assertNotIn(palavra, tudo)


class Resultados(Base):
    def test_tres_visitas_nao_tiram_ele_do_lugar(self):
        self.gravar([item(n) for n in range(60)])
        w = self.abrir()
        w.ver_todas()
        w.pesq.setText("teste")
        self.assentar()
        barra = self.rolagem(1)
        barra.setValue(barra.maximum() // 2)
        meio = barra.value()
        self.assertGreater(meio, 200)
        w.linhas_radar[3].b_abrir.setFocus()
        for rodada in range(3):
            self.estado(fase="visitando", tema="ssd", segundos=0)
            self.visitar([item(200 + rodada), *[item(n) for n in range(60)]])
            self.estado()
            self.assertEqual(w.tela.currentIndex(), 1)
            self.assertEqual(w.pesq.text(), "teste")
            self.assertEqual(barra.value(), meio)
            self.assentar()
            self.assertEqual(barra.value(), meio)
            self.assertEqual([b for b in w.bloqueados if not b.isEnabled()], [])
            self.assertEqual(w.linhas_radar[0].id, str(200 + rodada))
        self.assertIsNone(w.trabalho)

    def test_ver_todas_abre_16_e_visita_mantem_40(self):
        self.gravar([item(n) for n in range(60)])
        w = self.abrir()
        self.assertEqual(w.btn_todas.text(), "Ver todas (60)")
        w.btn_todas.click()
        self.assertEqual((w.tela.currentIndex(), w.escolha.currentText()), (1, "Radar automático"))
        self.assertEqual(w.itens.count(), 16)
        self.assertTrue(w.mais_itens.isVisible())
        self.assertFalse(w.btn_painel.isVisible())
        w.mais_itens.click()
        self.assertEqual(w.itens.count(), 40)
        self.visitar([item(n) for n in range(5, 65)])
        self.assertEqual(w.itens.count(), 40)

    def test_variacao_aparece_no_topo_no_radar_e_no_painel(self):
        self.gravar([item(1, variantes=True), item(2)])
        w = self.abrir()
        self.assertIn("a partir de", self.na_tela(w.cartoes[0]))
        w.ver_todas()
        self.assertIn("a partir de", self.na_tela(w.linhas_radar[0]))
        self.assertNotIn("a partir de", self.na_tela(w.linhas_radar[1]))
        painel = {"nome": "Shopee", "data": self.t, "verificadas": 0, "itens": [item(1, variantes=True), item(2)]}
        with patch.object(ui, "ler_painel", side_effect=lambda _p, k: painel if k == "Shopee" else None):
            w.reler("Shopee")
        self.assertEqual(w.escolha.currentData(), "Shopee")
        self.assertIn("a partir de", self.na_tela(w.itens.itemAt(0).widget()))
        self.assertNotIn("a partir de", self.na_tela(w.itens.itemAt(1).widget()))
        self.assertTrue(w.btn_painel.isVisible())

    def test_abrir_e_copiar_na_lista_inteira(self):
        self.gravar([item(n) for n in range(20)])
        w = self.abrir()
        w.ver_todas()
        w.linhas_radar[9].b_abrir.click()
        self.assertIn(("conferir", "9"), self.vigia.chamadas)
        w.linhas_radar[9].b_copiar.click()
        self.assertIn("Produto de teste 009", QGuiApplication.clipboard().text())
        self.assentar()
        self.assertTrue(w.linhas_radar[9].b_postei.isVisible())

    def test_foco_do_teclado_segue_a_oferta(self):
        self.gravar([item(n) for n in range(10)])
        w = self.ativar(self.abrir())
        w.ver_todas()
        w.linhas_radar[2].b_abrir.setFocus()
        self.visitar([item(50), *[item(n) for n in range(10)]])
        self.assertIs(QApplication.focusWidget(), w.linhas_radar[3].b_abrir)
        self.assertEqual(w.linhas_radar[3].id, "2")

    def test_menu_resultados_mantem_o_canal_que_ele_escolheu(self):
        self.gravar([item(1)])
        w = self.abrir()
        w.canal_ativo = "Shopee"
        painel = {"nome": "Shopee", "data": self.t, "verificadas": 0, "itens": [item(9)]}
        with patch.object(ui, "ler_painel", side_effect=lambda _p, k: painel if k == "Shopee" else None):
            w.reler()
            w.ver_atuais()
            self.assertEqual(w.escolha.currentData(), "Shopee")
            w.escolha.setCurrentIndex(0)
            w.selecionar(0)
            w.selecionar(1)
        self.assertEqual(w.escolha.currentData(), ui.RADAR)

    def test_sem_oferta_a_lista_explica(self):
        w = self.abrir()
        w.selecionar(1)
        self.assertIn("Procurando ofertas", w.dados_lista.text())
        self.assertFalse(w.pesq.isVisible())

    def test_trezentos_itens_em_ate_150_ms(self):
        self.gravar([item(n) for n in range(300)])
        w = self.abrir(1536, 780)
        for aba in (0, 1):
            w.selecionar(aba)
            tempos = []
            for n in range(5):
                self.gravar([item(400 + n), *[item(i) for i in range(299)]])
                inicio = time.perf_counter()
                w.reler()
                tempos.append(time.perf_counter() - inicio)
            self.assertLessEqual(sorted(tempos)[2], 0.150, tempos)


class VezDaBusca(Base):
    """Quem passa na frente quando ele clica em Buscar (contrato 2.6)."""

    def esperar(self):
        fim = time.monotonic() + 7
        while self.w.trabalho and time.monotonic() < fim:
            QTest.qWait(15)
        self.assertIsNone(self.w.trabalho)

    def test_demonstracao_pausa_e_devolve_a_vez(self):
        w = self.abrir()
        w.demo.click()
        self.assertEqual([c[0] for c in self.vigia.chamadas], ["start", "pausar"])
        self.esperar()
        self.assertEqual([c[0] for c in self.vigia.chamadas], ["start", "pausar", "retomar"])

    def test_agenda_nao_pausa(self):
        w = self.abrir()
        with patch.object(qt.rotina, "listar_agendamentos", return_value=[]):
            w.iniciar("agenda", sem_mudar=True)
            self.esperar()
        self.assertEqual([c[0] for c in self.vigia.chamadas], ["start"])

    def test_diagnostico_que_deu_certo_acorda_o_radar(self):
        w = self.abrir()
        with patch.object(operacao, "criar_cliente", return_value=qt.shopee_simular):
            w.testar()
            self.esperar()
        self.assertEqual([c[0] for c in self.vigia.chamadas], ["start", "pausar", "retomar", "agora"])

    def test_atualizar_agora_e_filtros_falam_com_a_vigia(self):
        w = self.abrir()
        w.btn_atualizar.click()
        self.assertIn(("agora",), self.vigia.chamadas)
        self.assertIsNone(w.trabalho)
        with patch.object(ui.QDialog, "exec", return_value=1):
            w.ajustar()
        self.assertEqual(self.vigia.chamadas[-1], ("configurar", {"piso": 50, "nota": 4.0, "vendas": 50}))

    def test_busca_registra_os_temas_no_radar(self):
        w = self.abrir()
        w.isolado = False
        w.consulta.setText("natal, presépio")
        with patch.object(qt, "registrar_busca") as registrar, patch.object(w, "iniciar"):
            w.buscar()
        registrar.assert_called_once_with(["natal", "presépio"])

    def test_radar_funciona_com_mercado_livre_selecionado(self):
        w = self.abrir()
        w.meli.click()
        self.visitar([item(1)])
        self.assertEqual(self.ids(w.cartoes), ["1"])
        w.btn_atualizar.click()
        self.assertEqual(w.atual, "mercadolivre")

    def test_agenda_fala_dos_temas_do_radar(self):
        w = self.abrir()
        self.assertTrue(any("temas do radar" in t.text() for t in w.tela.widget(2).findChildren(QLabel)))


FECHAR = '''
import sys, time
from pathlib import Path
from PySide6.QtCore import QTimer, QThread, Signal
import desktop_qt as ui, execucao_qt, qt_radar as qt

class Vigia(QThread):
    estado, visitou, conferiu = Signal(dict), Signal(dict), Signal(str, dict)
    def __init__(self, saida, filtros, parent=None): super().__init__(parent)
    def configurar(self, f): pass
    def agora(self): pass
    def conferir(self, i): pass
    def pausar(self): pass
    def retomar(self): pass
    def encerrar(self): pass
    def run(self): time.sleep(2)

execucao_qt.Vigia = Vigia
qt.pasta_base = lambda: Path(sys.argv[1])
original = ui.Radar.show

def mostrar(janela):
    original(janela)
    def fechar():
        t = time.perf_counter()
        janela.close()
        print("escondeu_ms", round((time.perf_counter() - t) * 1000), int(janela.isVisible()), int(janela.vigia.isRunning()))
    QTimer.singleShot(300, fechar)

ui.Radar.show = mostrar
inicio = time.perf_counter()
codigo = ui.abrir_aplicativo()
print("saiu_ms", round((time.perf_counter() - inicio) * 1000), codigo)
'''


class Fechar(Base):
    def test_fechar_no_meio_da_visita(self):
        """Processo de verdade, com uma visita de 2 s em curso."""
        raiz = Path(ui.__file__).resolve().parent
        ambiente = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(raiz), PYTHONIOENCODING="utf-8",
                        APPDATA=str(self.tmp / "perfil"))
        r = subprocess.run([sys.executable, "-c", FECHAR, str(self.tmp)], env=ambiente, cwd=self.tmp,
                           capture_output=True, text=True, timeout=40)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Destroyed", r.stderr)
        linhas = dict((p[0], p[1:]) for p in (x.split() for x in r.stdout.splitlines()) if p)
        ms, visivel, rodando = map(int, linhas["escondeu_ms"])
        self.assertLessEqual(ms, 200)
        self.assertEqual((visivel, rodando), (0, 1))
        self.assertGreaterEqual(int(linhas["saiu_ms"][0]), 1900)

    def test_fechar_encerra_vigia_e_fotos_uma_vez(self):
        w = self.abrir()
        saiu = []
        w.encerrada.connect(lambda: saiu.append(1))
        w.close()
        w.close()
        self.assertEqual(self.vigia.chamadas.count(("encerrar",)), 1)
        self.assertEqual(self.fotos.pedidas.count("encerrar"), 1)
        self.assertEqual(saiu, [1])
        self.visitar([item(1)])  # sinal atrasado não mexe em janela fechada
        self.assertEqual(w.cartoes, [])

    def test_fechar_durante_a_busca_cancela_e_espera(self):
        w = self.abrir()
        saiu = []
        w.encerrada.connect(lambda: saiu.append(1))

        def lenta(query):
            if lenta.cancelamento.wait(4):
                raise qt.Cancelada()
            return qt.shopee_simular(query)

        with patch.object(operacao, "criar_cliente", return_value=lenta):
            w.consulta.setText("fone")
            w.buscar()
            QTest.qWait(60)
            w.close()
            self.assertFalse(w.isVisible())
            fim = time.monotonic() + 5
            while not saiu and time.monotonic() < fim:
                QTest.qWait(20)
        self.assertEqual(saiu, [1])
        self.assertIsNone(w.trabalho)


class TextosPuros(unittest.TestCase):
    def test_idade(self):
        for minutos, esperado in ((0, "visto agora"), (1, "visto há 1 min"), (59, "visto há 59 min"),
                                  (60, "visto há 1 h"), (95, "visto há 1 h 35 min"),
                                  (1500, "visto em 21/12 às 13:32"), (-10, "visto em 22/12 às 14:42")):
            with self.subTest(minutos):
                quando = (INICIO - timedelta(minutes=minutos)).isoformat()
                self.assertEqual(ui.idade_txt(quando, INICIO), esperado)
        self.assertEqual(ui.idade_txt("lixo", INICIO), "")

    def test_selo_conta_dias_antes_de_hoje_e_nunca_promete(self):
        dias = [[(INICIO.date() - timedelta(days=d)).isoformat(), 1] for d in range(9)]
        self.assertEqual(ui.selo_txt(item(1, hist=dias[:1]), INICIO)[0], "A conferir · 0 de 7 dias")
        self.assertEqual(ui.selo_txt(item(1, hist=dias[:4]), INICIO)[0], "A conferir · 3 de 7 dias")
        self.assertEqual(ui.selo_txt(item(1, hist=dias), INICIO)[0], "A conferir")
        self.assertEqual(ui.selo_txt(item(1, hist=dias, confianca={"nivel": "verificada"}), INICIO)[0],
                         "Queda verificada")

    def test_contagem_e_andamento(self):
        daqui = (INICIO + timedelta(seconds=3700)).isoformat()
        self.assertEqual(ui.contagem(daqui, INICIO), "em 1:01:40")
        self.assertEqual(ui.contagem("", INICIO), "em instantes")
        falhou = ui.andamento_do_radar({"fase": "esperando", "motivo": "intervalo", "proxima": ""},
                                       {"estado": "falhou", "tema": "ssd"}, INICIO)
        self.assertEqual(falhou[0], "ssd não respondeu, volto nele depois")
        local = ui.andamento_do_radar(
            {"fase": "esperando", "motivo": "intervalo", "proxima": ""},
            {"estado": "falhou", "tema": "ssd", "erro": {"codigo": "arquivo", "mensagem": "Não consegui gravar."}}, INICIO)
        self.assertEqual(local[0], "Não consegui gravar")  # problema do computador não vira culpa da Shopee
        self.assertEqual(ui.andamento_do_radar({}, {}, INICIO), ("", ""))


if __name__ == "__main__":
    unittest.main()
