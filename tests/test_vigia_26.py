"""Radar automático (execucao_qt.Vigia) e convivência com Tarefa. Motor falso, sem rede e sem conta."""

from contextlib import ExitStack
import io
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QObject
from PySide6.QtWidgets import QApplication

import execucao_qt as operacao
import qt_radar as qt
import rotina

CHAVE = "chave-ficticia-da-visita"
FILTROS = {"piso": 50, "nota": 4.0, "vendas": 50}


class Api:
    """No lugar de qt.Shopee: só guarda o que o Vigia entrega ao motor."""

    cancelamento = None
    informar = None


class Motor:
    """No lugar das funções do ciclo. Conta chamadas e simula demora que respeita o cancelamento."""

    def __init__(self):
        self.visitas = []
        self.conferidos = []
        self.rajadas = 0
        self.demora = 0.0
        self.espera = 0.0
        self.erro = None
        self.retorno = {}
        self.dentro = threading.Event()
        self.args = None

    def _demorar(self, api):
        self.dentro.set()
        if self.demora and api.cancelamento.wait(self.demora):
            raise qt.Cancelada()
        if self.erro:
            raise self.erro

    def espera_do_ciclo(self, pasta, agora=None):
        return {"segundos": self.espera, "motivo": "intervalo", "tema": "air fryer"}

    def visitar_proximo(self, api, args, pasta, agora=None):
        self.visitas.append(time.monotonic())
        self.args = args
        self._demorar(api)
        return {"estado": "ok", "tema": "air fryer", "quando": "2026-01-02T10:00:00-03:00", "novas": 1,
                "total": 3, "requisicoes": 4, "erro": None, **self.retorno}

    def conferir_item(self, api, args, pasta, item_id, agora=None):
        self.conferidos.append(item_id)
        self._demorar(api)
        return {"resultado": "igual", "preco_antes": 100, "preco": 100, "item": {"id": item_id}, "motivo": ""}

    def pedir_rajada(self, pasta, visitas=5):
        self.rajadas += 1


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saida = Path(tmp.name) / "Resultados_QT"
        self.motor = Motor()
        self.conta = True
        pilha = ExitStack()
        self.addCleanup(pilha.close)
        pilha.enter_context(patch.dict(os.environ, APPDATA=str(Path(tmp.name) / "conta"), SHOPEE_APP_ID="",
                                       SHOPEE_APP_SECRET=""))
        pilha.enter_context(patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("rede")))
        for nome in ("espera_do_ciclo", "visitar_proximo", "conferir_item", "pedir_rajada"):
            pilha.enter_context(patch.object(qt, nome, getattr(self.motor, nome), create=True))
        pilha.enter_context(patch.object(operacao, "tem_shopee", lambda: self.conta))
        pilha.enter_context(patch.object(operacao, "criar_cliente", self.criar_cliente))
        self.ritmo(PAUSA_VISITAS=0.02, ESPERA_ERRO=0.05, ESPERA_OCUPADO=0.1, ESPERA_CONTA=0.05, FATIA=0.05)
        self.estados, self.visitas, self.respostas = [], [], []

    def ritmo(self, **valores):
        for nome, valor in valores.items():
            p = patch.object(operacao, nome, valor)
            p.start()
            self.addCleanup(p.stop)

    def criar_cliente(self, loja, credenciais=None):
        rotina.registrar_segredo(CHAVE)
        return Api()

    def vigia(self, ligar=True):
        v = operacao.Vigia(self.saida, FILTROS)
        v.estado.connect(self.estados.append)
        v.visitou.connect(self.visitas.append)
        v.conferiu.connect(lambda i, r: self.respostas.append((i, r)))
        self.addCleanup(self.parar, v)
        if ligar:
            v.start()
        return v

    def parar(self, v):
        v.encerrar()
        self.assertTrue(v.wait(5000), "a thread não parou")
        QCoreApplication.processEvents()

    def ate(self, condicao, limite=5.0, msg="não aconteceu a tempo"):
        fim = time.monotonic() + limite
        while not condicao():
            self.assertLess(time.monotonic(), fim, msg)
            time.sleep(0.003)  # QTest.qWait segura o GIL e deixaria a thread do radar quase parada
            QCoreApplication.processEvents()

    def deixar(self, ms):
        fim = time.monotonic() + ms / 1000
        self.ate(lambda: time.monotonic() >= fim)

    def fases(self):
        return [e["fase"] for e in self.estados]


class Ciclo(Base):
    def test_visita_com_a_trava_na_mao_e_avisa_a_janela(self):
        presa = []
        original = self.motor.visitar_proximo

        def visitar(api, args, pasta, agora=None):
            presa.append((rotina.pasta_dados() / rotina.NOME_TRAVA).is_file())
            self.assertEqual(pasta, self.saida / "Shopee")
            return original(api, args, pasta, agora)

        with patch.object(qt, "visitar_proximo", visitar):
            self.vigia()
            self.ate(lambda: len(self.visitas) >= 2)
        self.assertTrue(all(presa))
        self.assertEqual(self.visitas[0]["tema"], "air fryer")
        self.assertIn("visitando", self.fases())
        self.assertEqual((self.motor.args.piso, float(self.motor.args.nota), self.motor.args.vendas,
                          self.motor.args.historico, self.motor.args.saida), (5000, 4.0, 50, True, self.saida))

    def test_formato_do_estado(self):
        self.motor.espera = 120
        self.vigia()
        self.ate(lambda: "esperando" in self.fases())
        e = self.estados[-1]
        self.assertEqual(set(e), {"fase", "motivo", "tema", "proxima", "mensagem"})
        self.assertEqual((e["motivo"], e["tema"]), ("intervalo", "air fryer"))
        falta = operacao.datetime.fromisoformat(e["proxima"]) - operacao.datetime.now(qt.FUSO)
        self.assertTrue(110 < falta.total_seconds() <= 121)
        self.assertEqual(self.motor.visitas, [])

    def test_duzentos_ciclos_sem_sobrar_thread(self):
        self.ritmo(PAUSA_VISITAS=0)
        antes = threading.active_count()
        v = self.vigia()
        self.ate(lambda: len(self.visitas) >= 200, 30)
        self.parar(v)
        self.assertTrue(v.isFinished())
        self.assertLessEqual(threading.active_count(), antes)
        self.assertFalse((rotina.pasta_dados() / rotina.NOME_TRAVA).exists())

    def test_pausa_minima_mesmo_se_o_motor_disser_zero(self):
        self.ritmo(PAUSA_VISITAS=0.2)
        self.vigia()
        self.ate(lambda: len(self.motor.visitas) >= 3)
        a, b, c = self.motor.visitas[:3]
        self.assertGreaterEqual(min(b - a, c - b), 0.17)  # folga do relógio do Windows (15 ms)

    def test_configurar_vale_na_visita_seguinte(self):
        v = self.vigia()
        v.configurar({"piso": 80, "vendas": 200})
        self.ate(lambda: self.motor.args and self.motor.args.piso == 8000)
        self.assertEqual((self.motor.args.vendas, float(self.motor.args.nota)), (200, 4.0))

    def test_agora_pede_rajada_e_fura_a_espera(self):
        self.motor.espera = 300
        v = self.vigia()
        self.ate(lambda: "esperando" in self.fases())
        v.agora()
        self.ate(lambda: self.motor.rajadas == 1)
        self.deixar(100)
        self.assertEqual(self.motor.rajadas, 1)

    def test_limite_segura_mesmo_que_o_motor_esqueca(self):
        self.motor.retorno = {"estado": "limite", "erro": {"codigo": "10030", "mensagem": "limite"}}
        v = self.vigia()
        self.ate(lambda: self.visitas)
        v.agora()
        self.deixar(200)
        self.assertEqual(len(self.motor.visitas), 1)
        self.assertEqual(self.estados[-1]["motivo"], "limite")


class Pausa(Base):
    def test_pausar_volta_na_hora_e_segura_ate_retomar(self):
        self.motor.demora = 5
        v = self.vigia()
        self.assertTrue(self.motor.dentro.wait(3))
        inicio = time.monotonic()
        v.pausar()
        gasto = time.monotonic() - inicio
        self.assertLess(gasto, 0.05)
        self.ate(lambda: self.fases()[-1:] == ["pausado"])
        self.motor.demora = 0
        feitas = len(self.motor.visitas)
        self.deixar(300)
        self.assertEqual(len(self.motor.visitas), feitas)
        self.assertEqual(self.visitas, [])  # a visita cancelada não conta
        v.retomar()
        self.ate(lambda: self.visitas)

    def test_nenhum_metodo_bloqueia_com_a_thread_presa(self):
        def surda(api, args, pasta, agora=None):  # consulta que não atende o cancelamento
            self.motor.dentro.set()
            time.sleep(0.6)
            return {"estado": "ok"}

        with patch.object(qt, "visitar_proximo", surda):
            v = self.vigia()
            self.assertTrue(self.motor.dentro.wait(3))
            for chamada in (v.pausar, v.retomar, v.agora, lambda: v.conferir("9"), lambda: v.configurar({}),
                            v.encerrar):
                inicio = time.monotonic()
                chamada()
                self.assertLess(time.monotonic() - inicio, 0.2)  # preso, seriam 0,6 s
            self.parar(v)
        self.assertEqual([i for i, _ in self.respostas], ["9"])

    def test_comeca_pausado_se_pausar_vier_antes_do_start(self):
        v = self.vigia(ligar=False)
        v.pausar()
        v.start()
        self.ate(lambda: "pausado" in self.fases())
        self.assertEqual(self.motor.visitas, [])

    def test_encerrar_durante_a_visita(self):
        self.motor.demora = 10
        v = self.vigia()
        self.assertTrue(self.motor.dentro.wait(3))
        inicio = time.monotonic()
        v.encerrar()
        self.assertTrue(v.wait(2000))
        self.assertLess(time.monotonic() - inicio, 1.0)


class Conferir(Base):
    def setUp(self):
        super().setUp()
        self.motor.espera = 300  # sem visitas no caminho

    def test_fura_a_fila(self):
        v = self.vigia()
        self.ate(lambda: "esperando" in self.fases())
        v.conferir("123")
        self.ate(lambda: self.respostas)
        self.assertEqual(self.respostas[0][0], "123")
        self.assertEqual(self.respostas[0][1]["resultado"], "igual")
        self.assertEqual(self.motor.visitas, [])

    def test_clique_repetido_responde_uma_vez(self):
        self.motor.demora = 0.2
        v = self.vigia()
        v.conferir("1")
        v.conferir("1")
        v.conferir("2")
        self.ate(lambda: len(self.respostas) == 2)
        self.deixar(50)
        self.assertEqual([i for i, _ in self.respostas], ["1", "2"])

    def test_pausado_sem_conta_e_encerrado_respondem(self):
        v = self.vigia()
        v.pausar()
        v.conferir("1")
        self.ate(lambda: len(self.respostas) == 1)
        self.conta = False
        v.retomar()
        v.conferir("2")
        self.ate(lambda: len(self.respostas) == 2)
        self.assertEqual(self.estados[-1]["fase"], "sem_conta")
        self.parar(v)
        v.conferir("3")
        self.assertEqual([(i, r["resultado"]) for i, r in self.respostas],
                         [(i, "sem_resposta") for i in "123"])
        self.assertTrue(all(set(r) == {"resultado", "preco_antes", "preco", "item", "motivo"}
                            for _, r in self.respostas))
        self.assertEqual(self.motor.conferidos, [])

    def test_prazo_vencido_responde_e_solta_a_thread(self):
        self.ritmo(PRAZO_CONFERIR=0.1)
        self.motor.demora = 30
        v = self.vigia(ligar=False)
        v._fiscal.setInterval(20)
        v.start()
        v.conferir("1")
        self.ate(lambda: self.respostas)
        self.assertEqual(self.respostas[0][1]["resultado"], "sem_resposta")
        self.ate(lambda: v._cancelar is None)
        self.deixar(50)
        self.assertEqual(len(self.respostas), 1)
        self.assertFalse(v._fiscal.isActive())

    def test_prazo_vale_ate_sem_a_thread_ligada(self):
        self.ritmo(PRAZO_CONFERIR=0.05)
        v = self.vigia(ligar=False)
        v._fiscal.setInterval(20)
        v.conferir("1")
        self.ate(lambda: self.respostas)

    def test_erro_do_motor_vira_sem_resposta(self):
        self.motor.erro = KeyError("x")
        v = self.vigia()
        v.conferir("1")
        self.ate(lambda: self.respostas)
        self.assertEqual(self.respostas[0][1]["resultado"], "sem_resposta")
        self.assertTrue(v.isRunning())


class Falhas(Base):
    def test_excecao_nao_mata_a_thread_e_o_log_so_tem_o_tipo(self):
        saida = io.StringIO()
        ouvinte = logging.StreamHandler(saida)
        rotina.log().addHandler(ouvinte)
        self.addCleanup(rotina.log().removeHandler, ouvinte)
        for erro in (RuntimeError("detalhe-interno"), SystemExit(2), None):
            self.motor.erro = erro
            antes = len(self.motor.visitas)
            v = v if antes else self.vigia()  # noqa: F821 (definida na primeira volta)
            self.ate(lambda n=antes: len(self.motor.visitas) >= n + 2)
        self.assertTrue(v.isRunning())
        self.assertIn("RuntimeError", saida.getvalue())
        self.assertNotIn("detalhe-interno", saida.getvalue())

    def test_erro_ao_ler_o_ciclo_espera_em_vez_de_girar(self):
        self.ritmo(ESPERA_ERRO=0.3)
        chamadas = []

        def quebrado(pasta, agora=None):
            chamadas.append(1)
            raise ValueError("ciclo ilegível")

        with patch.object(qt, "espera_do_ciclo", quebrado):
            v = self.vigia()
            self.deixar(200)
            self.assertEqual(len(chamadas), 1)
            self.parar(v)

    def test_trava_ocupada_nao_e_falha(self):
        with rotina.trava(rotina.pasta_dados()):
            self.vigia()
            self.ate(lambda: "ocupado" in self.fases())
            self.deixar(150)
            self.assertEqual(self.motor.visitas, [])
            self.assertNotEqual([e for e in self.estados if e["fase"] == "ocupado"][0]["proxima"], "")
        self.ate(lambda: self.visitas)

    def test_rajada_pedida_com_trava_ocupada_nao_se_perde(self):
        with rotina.trava(rotina.pasta_dados()):
            v = self.vigia()
            v.agora()
            self.ate(lambda: "ocupado" in self.fases())
            self.assertEqual(self.motor.rajadas, 0)
        self.ate(lambda: self.motor.rajadas == 1)

    def test_conta_cadastrada_depois_comeca_sozinha(self):
        self.conta = False
        self.vigia()
        self.ate(lambda: "sem_conta" in self.fases())
        self.assertEqual(self.motor.visitas, [])
        self.conta = True
        self.ate(lambda: self.visitas)

    def test_conta_ilegivel_vira_sem_conta(self):
        with patch.object(operacao, "criar_cliente", side_effect=qt.Parar("Abra Conexões.")):
            self.vigia()
            self.ate(lambda: "sem_conta" in self.fases())
        self.assertIn("Conexões", self.estados[-1]["mensagem"])

    def test_erro_da_shopee_chega_mascarado(self):
        self.motor.retorno = {"estado": "falhou", "erro": {"codigo": "x", "mensagem": f"falhou {CHAVE}"}}
        self.vigia()
        self.ate(lambda: self.visitas)
        self.assertNotIn(CHAVE, str(self.visitas))
        self.assertIn("****", self.visitas[0]["erro"]["mensagem"])


class ComTarefa(Base):
    def buscar(self, **extra):
        t = operacao.Tarefa({"modo": "demo", "saida": self.saida, "loja": "shopee", **extra})
        self.addCleanup(t.wait, 10000)
        t.start()
        return t

    def test_busca_manual_com_visita_em_curso(self):
        def surda(api, args, pasta, agora=None):  # 2 s dentro de uma requisição, sem atender o cancelamento
            self.motor.dentro.set()
            time.sleep(2)
            return {"estado": "ok"}

        with patch.object(qt, "visitar_proximo", surda):
            v = self.vigia()
            self.assertTrue(self.motor.dentro.wait(3))
            v.pausar()
            t = self.buscar()
            self.assertTrue(t.wait(15000))
        self.assertEqual(t.resultado["status"][0], "Demonstração pronta")

    def test_cancelar_enquanto_espera_a_trava(self):
        with rotina.trava(rotina.pasta_dados()):
            t = self.buscar()
            self.deixar(150)
            inicio = time.monotonic()
            t.parar.set()
            self.assertTrue(t.wait(2000))
            self.assertLess(time.monotonic() - inicio, 0.5)
        self.assertEqual(t.resultado["status"][0], "Busca cancelada")

    def test_fim_da_agenda_nao_tira_a_mascara_da_visita(self):
        self.motor.demora = 10
        v = self.vigia()
        self.assertTrue(self.motor.dentro.wait(3))
        self.assertEqual(rotina.limpar(CHAVE), "****")
        with patch.object(rotina, "listar_agendamentos", return_value=[]):
            t = self.buscar(modo="agenda")
            self.assertTrue(t.wait(5000))
        self.assertEqual(t.resultado["status"][0], "Horários consultados")
        self.assertEqual(rotina.limpar(CHAVE), "****")
        self.parar(v)
        self.assertEqual(rotina.limpar(CHAVE), CHAVE)  # visita encerrada: não sobra segredo na memória

    def test_fim_da_visita_nao_tira_a_mascara_da_tarefa(self):
        presa, solta = threading.Event(), threading.Event()

        def tarefa_lenta(_):
            rotina.registrar_segredo("senha-da-tarefa")
            presa.set()
            solta.wait(5)
            return {}

        with patch.object(operacao.Tarefa, "executar", tarefa_lenta):
            t = self.buscar()
            self.assertTrue(presa.wait(3))
            self.vigia()
            self.ate(lambda: len(self.visitas) >= 2)
            self.assertEqual(rotina.limpar("senha-da-tarefa"), "****")
            solta.set()
            self.assertTrue(t.wait(3000))
        self.assertEqual(rotina.limpar("senha-da-tarefa"), "senha-da-tarefa")


class Sinais(Base):
    def test_chegam_na_thread_da_janela(self):
        onde = []

        class Janela(QObject):
            def recebeu(self, dados):
                onde.append(threading.current_thread() is threading.main_thread())

        janela = Janela()
        v = self.vigia(ligar=False)
        v.visitou.connect(janela.recebeu)
        v.visitou.connect(lambda d: onde.append(threading.current_thread() is threading.main_thread()))
        v.start()
        self.ate(lambda: len(onde) >= 4)
        self.assertTrue(all(onde))


if __name__ == "__main__":
    unittest.main()
