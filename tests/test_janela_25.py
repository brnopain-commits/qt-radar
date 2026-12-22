"""Testes de regressão da versão de janela. Não acessam a rede ou a conta."""

import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

import qt_radar as qt
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import desktop_qt as ui
import execucao_qt as operacao


class Janela(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ui.configurar(cls.app)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pasta = Path(tmp.name)
        for p in [
            patch.dict(os.environ, APPDATA=str(pasta / "conta"), SHOPEE_APP_ID="", SHOPEE_APP_SECRET=""),
            patch.object(qt, "cofre_ler", side_effect=AssertionError),
            patch("urllib.request.OpenerDirector.open", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ]:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.w = ui.Radar(pasta / "painel", isolado=True)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(1000, 690)
        self.w.show()
        self.addCleanup(self.fechar)

    def fechar(self):
        if self.w.trabalho:
            self.w.cancelar_tarefa()
            self.w.trabalho.wait(3000)
            self.app.processEvents()
        self.w.close()
        self.w.deleteLater()

    def aguardar(self):
        inicio = time.monotonic()
        while self.w.trabalho and time.monotonic() - inicio < 7:
            QTest.qWait(15)
        self.assertIsNone(self.w.trabalho)
        self.assertTrue(self.w.isVisible())
        self.assertTrue(self.w.buscar_btn.isEnabled())

    def test_dois_ciclos_sem_sair(self):
        for _ in range(2):
            self.w.demo.click()
            self.aguardar()
            self.assertTrue(self.w.ver.isVisible())
            self.w.ver.click()
            self.assertEqual(self.w.itens.count(), 3)
            self.w.pesq.setText("fryer")
            self.assertEqual(self.w.itens.count(), 1)
            self.w.selecionar(0)

    def test_erro_e_nova_busca_no_mesmo_aplicativo(self):
        def falsa(query):
            if 'keyword:"eletrodomesticos"' in query:
                raise qt.ErroInterno("10000")
            return qt.shopee_simular(query)

        with (
            patch.object(ui, "tem_shopee", return_value=True),
            patch.object(operacao, "criar_cliente", return_value=falsa),
            patch.object(qt, "relatorio_ganhos", return_value=None),
        ):
            self.w.consulta.setText("eletrodomesticos")
            QTest.keyClick(self.w.consulta, Qt.Key_Return)
            self.aguardar()
            self.assertIn("10000", self.w.status_titulo.text())
            self.assertIn("5 testes básicos", self.w.status_texto.text())
            self.assertTrue(self.w.testar_btn.isVisible())
            self.w.consulta.setText("air fryer")
            self.w.buscar_btn.click()
            self.aguardar()
            self.assertEqual(self.w.status_titulo.text(), "Busca concluída")
            self.assertTrue(self.w.ver.isVisible())
            self.assertTrue((self.w.pasta / "Shopee" / "Radar.html").exists())

    def test_busca_cancelavel(self):
        def falsa(query):
            if falsa.cancelamento.wait(4):
                raise qt.Cancelada()
            return qt.shopee_simular(query)

        with (
            patch.object(ui, "tem_shopee", return_value=True),
            patch.object(operacao, "criar_cliente", return_value=falsa),
        ):
            self.w.consulta.setText("fone")
            self.w.buscar_btn.click()
            self.assertFalse(self.w.buscar_btn.isEnabled())
            self.w.cancelar.click()
            self.aguardar()
            self.assertEqual(self.w.status_titulo.text(), "Busca cancelada")

    def test_temas_independentes_e_grupos(self):
        self.w.consulta.setText("natal")
        self.w.chips["Eletros"].click()
        self.assertIn("air fryer", self.w.consulta.text())
        self.w.chips["Eletros"].click()
        self.assertEqual(self.w.consulta.text(), "natal")
        self.w.meli.click()
        self.assertTrue(self.w.b_csv.isVisible())
        self.w.consulta.setText("TV")
        self.w.shopee.click()
        self.assertEqual(self.w.consulta.text(), "natal")
        self.w.consulta.clear()
        self.w.buscar_btn.click()
        self.assertIn("Confira os temas", self.w.status_titulo.text())
        self.assertTrue(self.w.isVisible())

    def test_diagnostico_permanece_e_sem_vazar(self):
        with (
            patch.object(ui, "tem_shopee", return_value=True),
            patch.object(operacao, "criar_cliente", return_value=qt.shopee_simular),
        ):
            self.w.testar()
            self.aguardar()
            self.assertIn("5 de 5", self.w.status_texto.text())
            self.assertTrue(self.w.mais.isVisible())

    def test_agenda_opera_so_quando_solicitado(self):
        with (
            patch.object(qt.rotina, "listar_agendamentos", return_value=[{"horario": "12:00"}]),
            patch.object(qt.rotina, "agendar", side_effect=AssertionError),
        ):
            self.w.iniciar("agenda", sem_mudar=True)
            self.aguardar()
            self.assertEqual(self.w.horarios.text(), "12:00")


class Regressao(unittest.TestCase):
    def test_nao_perde_todos_os_temas_se_um_falhar(self):
        args = qt.ler_argumentos(["--tema", "geladeira", "--tema", "air fryer"])
        args.progresso = Mock()
        api = Mock(side_effect=[qt.ErroInterno("10000"), qt.ErroInterno("10000"), qt.shopee_simular("")])
        cache = {}
        produtos = []
        with redirect_stdout(io.StringIO()):
            qt.coletar_shopee(api, args, qt.Counter(), cache, produtos)
        self.assertTrue(cache["tema_indisponivel"])
        self.assertEqual(produtos[0]["tema"], "air fryer")
        self.assertEqual(api.call_count, 3)

    def test_consulta_compacta_10000(self):
        args = qt.ler_argumentos(["--tema", "eletrodomesticos", "--maior-comissao"])
        api = Mock(side_effect=[qt.ErroInterno("10000"), qt.shopee_simular("")])
        cache = {}
        with redirect_stdout(io.StringIO()):
            qt.coletar_shopee(api, args, qt.Counter(), cache, [])
        self.assertTrue(cache["shopee"]["compacta"])
        consulta = api.call_args_list[1].args[0]
        self.assertIn('keyword:"eletrodomesticos",page:1,limit:5', consulta)
        self.assertIn("shopType", consulta)
        self.assertNotIn("sortType:", consulta)
        self.assertNotIn("commission", consulta)

    def test_terminal_so_sai_com_zero(self):
        with (
            patch.object(qt.sys.stdin, "isatty", return_value=True),
            patch.object(qt, "ler_prefs", return_value={}),
            patch("builtins.input", side_effect=["3", "3", "0"]),
            patch.object(qt, "executar", side_effect=[qt.Parar("falha"), None]) as rodar,
            patch.object(qt.rotina, "configurar_log"),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(qt.principal([]), 0)
        self.assertEqual(rodar.call_count, 2)

    def test_validar_temas(self):
        self.assertEqual(operacao.temas(" Fone,fone,  TV  4k  "), ["Fone", "TV 4k"])
        with self.assertRaises(ValueError):
            operacao.temas("  ")
        with self.assertRaises(ValueError):
            operacao.temas(", ".join(map(str, range(21))))
