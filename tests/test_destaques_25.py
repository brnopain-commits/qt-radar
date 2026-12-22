"""Melhores ofertas no topo da tela inicial. Dados falsos, sem rede.

Na 2.6.0 o topo passou a mostrar sempre o snapshot do radar, e quem consulta a Shopee sozinho é a
Vigia (execucao_qt), não mais a janela. O que era da varredura da janela saiu daqui; o que a tela
faz com os sinais da Vigia está em test_tela_26.py.
"""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import desktop_qt as ui
import qt_radar as qt


def oferta(nome, nivel, link="https://s.shopee.com.br/x", **extra):
    return {"nome": nome, "preco_txt": "R$ 99,90", "queda_txt": "20%", "loja": "Loja",
            "vendedor_txt": "", "link": link, "confianca": {"nivel": nivel, "pontos": 50},
            "ref": f"ref-{nome}", **extra}


class Destaques(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ui.configurar(cls.app)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in [
            patch.dict(os.environ, APPDATA=str(Path(tmp.name) / "conta"), SHOPEE_APP_ID="",
                       SHOPEE_APP_SECRET=""),
            patch.object(qt, "cofre_ler", side_effect=AssertionError),
            patch("urllib.request.OpenerDirector.open", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ]:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.w = ui.Radar(Path(tmp.name) / "painel", isolado=True)
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.addCleanup(self.w.close)

    def cartoes(self):
        return [w for w in self.w.destaques_caixa.findChildren(QPushButton)
                if w.text() in ("Abrir", "Sem link")]

    def nomes_em_ordem(self):
        grade = self.w.destaques_cartoes
        botoes = [grade.itemAt(i).widget().b_abrir for i in range(grade.count())]
        return [b.accessibleName().replace("Abrir oferta: ", "") for b in botoes]

    def textos(self):
        self.app.processEvents()
        return [w.text() for w in self.w.destaques_caixa.findChildren(QLabel) if w.isVisibleTo(self.w)]

    def pintar(self, itens, chave="Shopee", demo=False, quando=None):
        nome = "Demonstração" if demo else chave
        quando = quando or datetime.now(qt.FUSO)
        self.w.paineis = {nome: {"data": quando, "nome": "Shopee", "itens": itens, "verificadas": 0}}
        self.w.mostrar_destaques()

    def test_sem_painel_mostra_orientacao_sem_cartoes(self):
        self.w.paineis = {}
        self.w.mostrar_destaques()
        self.assertEqual(self.cartoes(), [])
        self.assertEqual(self.w.destaques_estado.text(), "")
        self.assertIn("Atualizar agora", [b.text().strip() for b in self.w.destaques_caixa.findChildren(QPushButton)])

    def test_demonstracao_nao_entra_no_topo(self):
        self.pintar([oferta("Fictício", "verificada")], demo=True)
        self.assertEqual(self.cartoes(), [])

    def test_verificadas_vem_primeiro_e_limite_por_largura(self):
        # antes eram sempre 4; agora o limite é o número de colunas que cabem (1124 px: 4)
        self.w.resize(1124, 770)
        itens = [oferta(f"P{i}", "provavel") for i in range(3)] + [oferta(f"V{i}", "verificada") for i in range(3)]
        self.pintar(itens)
        self.assertEqual(self.nomes_em_ordem(), ["V0", "V1", "V2", "P0"])

    def test_triagem_e_queda_ordenam_dentro_do_grupo(self):
        self.pintar([
            oferta("Baixa", "verificada", triagem="Observar", queda=10.0),
            oferta("Alta", "verificada", triagem="Priorizar", queda=5.0),
            oferta("Maior", "verificada", triagem="Priorizar", queda=30.0),
        ])
        self.assertEqual(self.nomes_em_ordem(), ["Maior", "Alta", "Baixa"])

    def test_sem_queda_verificada_nao_recebe_rotulo_de_verificada(self):
        self.pintar([oferta("Provavel", "provável")])
        textos = self.textos()
        self.assertIn("A conferir · 0 de 7 dias", textos)  # o selo agora diz quanto falta
        self.assertIn("-20%", textos)
        self.assertNotIn("Queda verificada", textos)

    def test_sem_link_fica_desativado(self):
        self.pintar([oferta("Sem", "verificada", link="")])
        botao = self.cartoes()[0]
        self.assertEqual(botao.text(), "Sem link")
        self.assertFalse(botao.isEnabled())

    def test_novas_vem_do_motor_e_duram_meia_hora(self):
        # a janela não compara mais listas: NOVO é decisão do motor, com a hora em "novo_em"
        agora = datetime.now(qt.FUSO)
        self.pintar([oferta("A", "verificada", nova=True, novo_em=(agora - timedelta(minutes=5)).isoformat()),
                     oferta("B", "verificada", nova=True, novo_em=(agora - timedelta(minutes=45)).isoformat()),
                     oferta("C", "verificada")])
        self.assertEqual(self.textos().count("NOVO"), 1)
        self.assertIn("2 novas na última hora", self.w.destaques_estado.text())

    def test_ordem_muda_sem_recarregar_quando_painel_muda(self):
        antes = datetime.now(qt.FUSO) - timedelta(minutes=5)
        self.pintar([oferta("P", "provável", triagem="Priorizar", queda=50.0),
                     oferta("V", "verificada", triagem="Observar", queda=5.0)], quando=antes)
        self.assertEqual(self.nomes_em_ordem()[0], "P")  # Priorizar sobe, como no motor
        self.pintar([oferta("P", "provável", triagem="Observar", queda=50.0),
                     oferta("V", "verificada", triagem="Observar", queda=5.0)])
        self.assertEqual(self.nomes_em_ordem()[0], "V")  # sem Priorizar, verificada na frente

    def test_estado_mostra_hora_da_ultima_atualizacao(self):
        gerado = datetime(2026, 12, 20, 9, 5, tzinfo=qt.FUSO)
        self.w.agora = lambda: gerado + timedelta(minutes=3)  # relógio fixo: o texto muda no dia seguinte
        self.pintar([oferta("A", "verificada")], quando=gerado)
        self.assertIn("Última atualização às 09:05", self.w.destaques_estado.text())
        self.w.agora = lambda: gerado + timedelta(days=2)
        self.w.pintar_andamento()
        self.assertIn("Última atualização em 20/12 às 09:05", self.w.destaques_estado.text())

    def test_painel_shopee_tem_prioridade_no_topo(self):
        agora = datetime.now(qt.FUSO)
        self.w.paineis = {
            "Shopee": {"data": agora - timedelta(hours=2), "nome": "Shopee", "itens": [oferta("S", "verificada")], "verificadas": 1},
            "MercadoLivre": {"data": agora, "nome": "ML", "itens": [oferta("M", "verificada")], "verificadas": 1},
        }
        self.assertEqual(self.w.painel_real()["canal"], "Shopee")

    def test_isolado_nao_liga_consulta_nem_fotos(self):
        self.assertIsNone(self.w.vigia)
        self.assertIsNone(self.w.fotos)
        self.w.atualizar_agora()
        self.assertIsNone(self.w.trabalho)

    def test_vigia_recarrega_quando_arquivo_muda(self):
        self.w.assinatura = ("velha",)
        with patch.object(self.w, "reler") as reler:
            self.w.vigiar()
        reler.assert_called_once()

    def test_colunas_se_ajustam_a_janela(self):
        for largura, colunas in ((1920, 6), (1536, 6), (1124, 4), (852, 2), (600, 1)):
            with self.subTest(largura), patch.object(self.w, "width", return_value=largura):
                self.assertEqual(self.w.colunas_destaque(), colunas)

    # ---- snapshot do motor (fakes, sem rede) ----

    def gravar_snapshot(self, itens, estado="ok", novas=0, gerado=None, tentativa=None):
        agora = datetime.now(qt.FUSO)
        gerado = gerado or agora
        dados = {"versao": "2.5.1", "plataforma": "Shopee", "estado": estado, "gerado_em": gerado.isoformat(),
                 "hora": f"{gerado:%d/%m/%Y às %H:%M}", "novas": novas, "descartadas": 0,
                 "total": len(itens), "itens": itens, "motivos": [],
                 "tentativa": tentativa or {"quando": agora.isoformat(timespec="seconds"),
                                            "hora": agora.strftime("%H:%M:%S"), "estado": estado, "erro": None}}
        pasta = self.w.pasta / "Shopee"
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / qt.SNAPSHOT_ARQUIVO).write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
        self.w.reler()
        return dados

    def item_snapshot(self, nome, nivel, nova=False):
        x = oferta(nome, nivel, nova=nova)
        x["novo_em"] = datetime.now(qt.FUSO).isoformat() if nova else ""
        x["ref"] = "ref-" + nome
        return x

    def test_snapshot_mantem_ordem_do_motor_e_contagem_de_novas(self):
        self.gravar_snapshot([self.item_snapshot("B", "provável"),
                              self.item_snapshot("A", "verificada", nova=True)], novas=1)
        self.assertEqual(self.nomes_em_ordem(), ["B", "A"])  # não reordena: a ordem é do motor
        self.assertEqual(self.textos().count("NOVO"), 1)
        self.assertIn("1 nova na última hora", self.w.destaques_estado.text())

    def test_snapshot_falhou_mantem_ultima_lista_e_mostra_erro(self):
        bom = self.gravar_snapshot([self.item_snapshot("A", "verificada")])
        agora = datetime.now(qt.FUSO)
        self.gravar_snapshot(bom["itens"], estado="falhou", gerado=datetime.fromisoformat(bom["gerado_em"]),
                             tentativa={"quando": agora.isoformat(timespec="seconds"),
                                        "hora": agora.strftime("%H:%M:%S"), "estado": "falhou",
                                        "erro": {"codigo": "10000", "mensagem": "erro 10000 da Shopee"}})
        self.assertEqual(self.nomes_em_ordem(), ["A"])
        aviso = self.w.destaques_aviso.text()
        self.assertTrue(self.w.destaques_aviso.isVisibleTo(self.w))
        self.assertIn("erro 10000 da Shopee", aviso)
        self.assertIn(f"{agora:%H:%M}", aviso)
        self.assertIn("última lista boa", aviso)

    def test_sem_snapshot_usa_o_painel_atual(self):
        self.pintar([oferta("P", "provável"), oferta("V", "verificada")])
        self.assertEqual(self.nomes_em_ordem(), ["V", "P"])
        self.assertFalse(self.w.destaques_aviso.isVisibleTo(self.w))

    def test_snapshot_vale_mesmo_mais_antigo_que_o_painel(self):
        # decisão da 2.6.0: a busca manual também funde no snapshot, então não há mais disputa de datas
        antigo = datetime.now(qt.FUSO) - timedelta(hours=3)
        self.gravar_snapshot([self.item_snapshot("S", "verificada")], gerado=antigo)
        self.w.paineis["Shopee"] = {"data": datetime.now(qt.FUSO), "nome": "Shopee",
                                    "itens": [oferta("M", "verificada")], "verificadas": 1}
        self.w.mostrar_destaques()
        self.assertEqual(self.nomes_em_ordem(), ["S"])


if __name__ == "__main__":
    unittest.main()
