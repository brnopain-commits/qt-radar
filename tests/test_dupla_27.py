"""O "Já postei" valendo para dois computadores. Pastas temporárias, sem rede e sem conta."""

from datetime import timedelta
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import desktop_qt as ui
import dupla
import mensagem
import qt_radar as qt
from test_tela_26 import INICIO, Base, FotosFalsas, VigiaFalso, item

ANA, BRUNO = "aaaaaaaaaaaa", "bbbbbbbbbbbb"


def esperar(condicao, prazo=5.0):
    limite = time.monotonic() + prazo
    while time.monotonic() < limite:
        QApplication.processEvents()
        if condicao():
            return True
        time.sleep(0.005)
    return False


class Pasta(unittest.TestCase):
    """Dois computadores de verdade: duas threads, cada uma com o seu "Já postei"."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.nuvem = self.raiz / "Drive" / "Nossa pasta"
        self.nuvem.mkdir(parents=True)
        self.t = INICIO
        p = patch.object(dupla, "INTERVALO", 0.02)
        p.start()
        self.addCleanup(p.stop)

    def pc(self, nome, quem, ligar=True):
        local = self.raiz / nome / "Shopee"
        local.mkdir(parents=True, exist_ok=True)
        d = dupla.Dupla(local, relogio=lambda: self.t)
        d.visto, d.fases = [], []
        d.mudou.connect(d.visto.append)
        d.situacao.connect(d.fases.append)
        self.addCleanup(d.encerrar)
        if ligar:
            d.configurar(str(self.nuvem), nome, quem)
        return d

    def marcar(self, d, item_id, **k):
        self.assertTrue(mensagem.marcar_postado(d._local, item_id, self.t, **k))
        d.agora()

    def ultimo(self, d):
        return d.visto[-1] if d.visto else {}

    def test_marca_chega_no_outro_com_nome_e_hora_e_desfazer_tambem(self):
        a, b = self.pc("Ana", ANA), self.pc("Bruno", BRUNO)
        self.marcar(a, "123")
        self.assertTrue(esperar(lambda: "123" in self.ultimo(b)))
        self.assertEqual(self.ultimo(b), {"123": {"nome": "Ana", "quando": INICIO.isoformat()}})
        self.assertEqual(self.ultimo(a), {})  # a própria marca não volta como se fosse da outra pessoa
        self.marcar(b, "456")
        self.assertTrue(esperar(lambda: "456" in self.ultimo(a)))
        self.marcar(a, "123", desfazer=True)
        self.assertTrue(esperar(lambda: self.ultimo(b) == {}))
        self.assertEqual(b.fases[-1], {"fase": "ok", "nomes": ["Ana"]})

    def test_arquivo_so_leva_nome_numero_e_hora(self):
        a = self.pc("Ana", ANA)
        self.marcar(a, "123")
        arquivo = self.nuvem / f"{dupla.PREFIXO}{ANA}.json"
        self.assertTrue(esperar(lambda: arquivo.exists() and "123" in arquivo.read_text(encoding="utf-8")))
        d = json.loads(arquivo.read_text(encoding="utf-8"))
        self.assertEqual(sorted(d), ["atualizado", "id", "itens", "nome", "versao"])
        self.assertEqual(d["itens"], {"123": INICIO.isoformat()})
        self.assertEqual([p.name for p in self.nuvem.iterdir()], [arquivo.name])  # nenhum temporário sobra

    def test_pasta_some_e_volta_sem_perder_marca(self):
        a, b = self.pc("Ana", ANA), self.pc("Bruno", BRUNO)
        self.marcar(a, "1")
        self.assertTrue(esperar(lambda: "1" in self.ultimo(b)))
        fora = self.raiz / "fora"
        self.nuvem.rename(fora)
        self.assertTrue(esperar(lambda: b.fases[-1]["fase"] == "sem_pasta" and a.fases[-1]["fase"] == "sem_pasta"))
        self.assertIn("1", self.ultimo(b))  # o que já se sabia continua valendo
        self.marcar(a, "2")
        fora.rename(self.nuvem)
        self.assertTrue(esperar(lambda: set(self.ultimo(b)) == {"1", "2"}))
        self.assertTrue(esperar(lambda: b.fases[-1]["fase"] == "ok"))

    def test_arquivo_pela_metade_mantem_a_ultima_leitura_boa(self):
        a, b = self.pc("Ana", ANA), self.pc("Bruno", BRUNO)
        self.marcar(a, "1")
        self.assertTrue(esperar(lambda: "1" in self.ultimo(b)))
        a.encerrar()
        arquivo = self.nuvem / f"{dupla.PREFIXO}{ANA}.json"
        inteiro = arquivo.read_text(encoding="utf-8")
        for ruim in (inteiro[:20], "", "[]", '{"versao": 9}', "x" * (dupla.MAXIMO + 5)):
            arquivo.write_text(ruim, encoding="utf-8")
            esperar(lambda: False, 0.1)
            self.assertIn("1", self.ultimo(b), ruim[:20])
        arquivo.unlink()
        self.assertTrue(esperar(lambda: self.ultimo(b) == {}))

    def test_local_preso_nao_publica_lista_vazia(self):
        a, b = self.pc("Ana", ANA), self.pc("Bruno", BRUNO)
        self.marcar(a, "1")
        self.assertTrue(esperar(lambda: "1" in self.ultimo(b)))
        with patch.object(mensagem, "gravados", side_effect=PermissionError):
            self.assertTrue(esperar(lambda: a.fases[-1]["fase"] == "erro"))
            self.assertIn("1", self.ultimo(b))

    def test_nao_regrava_sem_novidade_mas_da_sinal_de_vida(self):
        a = self.pc("Ana", ANA)
        arquivo = self.nuvem / f"{dupla.PREFIXO}{ANA}.json"
        self.assertTrue(esperar(arquivo.exists))
        with patch.object(qt, "gravar", side_effect=qt.gravar) as gravar:
            esperar(lambda: False, 0.2)
            self.assertEqual(gravar.call_count, 0)
            self.t += dupla.SINAL_DE_VIDA
            self.assertTrue(esperar(lambda: gravar.call_count == 1))
        self.assertEqual(a.fases[-1], {"fase": "ok", "nomes": []})

    def test_desligar_limpa_e_pasta_presa_nao_trava_a_janela(self):
        a, b = self.pc("Ana", ANA), self.pc("Bruno", BRUNO)
        self.marcar(a, "1")
        self.assertTrue(esperar(lambda: "1" in self.ultimo(b)))
        b.configurar("", "Bruno", BRUNO)
        self.assertEqual((self.ultimo(b), b.fases[-1]["fase"]), ({}, "desligada"))
        esperar(lambda: False, 0.1)
        self.assertEqual(self.ultimo(b), {})
        with patch.object(dupla.Dupla, "_rodada", side_effect=lambda *_: time.sleep(1)):
            c = self.pc("Caio", "cccccccccccc")
            comeco = time.monotonic()
            c.agora()
            c.configurar(str(self.nuvem), "Caio", "cccccccccccc")
            self.assertLess(time.monotonic() - comeco, 0.1)
            comeco = time.monotonic()
            c.encerrar()
            self.assertLess(time.monotonic() - comeco, 0.5)

    def test_marca_feita_ao_fechar_ainda_sai(self):
        a = self.pc("Ana", ANA)
        self.assertTrue(esperar(lambda: a.fases[-1]["fase"] == "ok"))
        mensagem.marcar_postado(a._local, "9", self.t)
        a.encerrar()
        self.assertIn('"9"', (self.nuvem / f"{dupla.PREFIXO}{ANA}.json").read_text(encoding="utf-8"))


class Juntar(unittest.TestCase):
    def arquivo(self, itens, nome="Ana", quando=INICIO):
        return {"versao": 1, "nome": nome, "atualizado": quando.isoformat(), "itens": itens}

    def test_copia_do_drive_vale_a_mais_nova_e_itens_estranhos_saem(self):
        velho = self.arquivo({"1": INICIO.isoformat()}, quando=INICIO - timedelta(hours=1))
        novo = self.arquivo({"2": INICIO.isoformat(), "abc": INICIO.isoformat(), "3": "lixo",
                             "4": (INICIO - timedelta(days=8)).isoformat()})
        for ordem in ([(ANA, velho), (ANA, novo)], [(ANA, novo), (ANA, velho)]):
            marcas, nomes = dupla.juntar(ordem, BRUNO, INICIO)
            self.assertEqual((sorted(marcas), nomes), (["2"], ["Ana"]))

    def test_duas_pessoas_na_mesma_oferta_vale_a_ultima(self):
        depois = INICIO + timedelta(minutes=5)
        marcas, nomes = dupla.juntar([(ANA, self.arquivo({"1": INICIO.isoformat()})),
                                      ("cccccccccccc", self.arquivo({"1": depois.isoformat()}, "Caio"))], BRUNO, depois)
        self.assertEqual((marcas["1"]["nome"], nomes), ("Caio", ["Ana", "Caio"]))

    def test_nome(self):
        for v, esperado in (("  Ana \n Lu ", "Ana Lu"), ("x" * 50, "x" * 20), (None, ""), ("\u202eana", "ana"), (3, "")):
            self.assertEqual(dupla.nome_limpo(v), esperado)
        self.assertEqual(dupla.juntar([(ANA, self.arquivo({"1": INICIO.isoformat()}, ""))], BRUNO, INICIO)[0]["1"]["nome"],
                         dupla.SEM_NOME)


class Tela(Base):
    """Duas janelas, duas pastas de resultado, uma pasta compartilhada."""

    def setUp(self):
        super().setUp()
        self.nuvem = self.tmp / "Drive"
        self.nuvem.mkdir()
        p = patch.object(dupla, "INTERVALO", 0.02)
        p.start()
        self.addCleanup(p.stop)
        self.janelas = {}
        for nome, quem in (("Bruno", BRUNO), ("Ana", ANA)):
            pasta = self.tmp / nome
            (pasta / "Shopee").mkdir(parents=True)
            self.lista(pasta, [item(n, loja=f"Loja {n}") for n in range(1, 10)])
            d = dupla.Dupla(pasta / "Shopee", relogio=lambda: self.t)
            w = ui.Radar(pasta, isolado=True, vigia=VigiaFalso(), fotos=FotosFalsas(), dupla=d)
            w.tique.stop()
            w.agora = lambda: self.t
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.resize(1536, 780)
            w.show()
            w.reler()
            self.addCleanup(w.close)
            w.pref["dupla"] = {"id": quem}
            w.guardar_dupla(str(self.nuvem), nome)
            self.janelas[nome] = w
        self.bruno, self.ana = self.janelas["Bruno"], self.janelas["Ana"]
        self.w = self.bruno
        self.assertTrue(esperar(lambda: self.bruno.estado_dupla["nomes"] == ["Ana"]
                                and self.ana.estado_dupla["nomes"] == ["Bruno"]))

    def lista(self, pasta, itens):
        quando = self.t.isoformat()
        (pasta / "Shopee" / qt.SNAPSHOT_ARQUIVO).write_text(json.dumps(
            {"versao": "2.7.0", "plataforma": "Shopee", "temas": [], "estado": "ok", "gerado_em": quando, "hora": "",
             "tentativa": {"quando": quando, "hora": quando[11:19], "estado": "ok", "tema": "", "erro": None},
             "novas": 0, "descartadas": 0, "total": len(itens), "motivos": [], "itens": itens}), encoding="utf-8")

    def texto_recado(self, w):
        return w.caixa_recado.rotulo.text() if w.caixa_recado.isVisible() else ""

    def test_postou_em_um_sai_do_topo_do_outro_e_desfazer_devolve(self):
        primeira = self.ana.cartoes[0].id
        self.assertEqual(self.bruno.cartoes[0].id, primeira)
        self.ana.marcar_postado(primeira)
        self.assertIn("dos dois computadores", self.texto_recado(self.ana))
        self.assertTrue(esperar(lambda: primeira not in self.ids(self.bruno.cartoes)))
        self.assertEqual(len(self.bruno.cartoes), 6)  # o próximo entrou no lugar
        self.assertEqual(self.bruno.postados, {})
        self.ana.desfazer_postado(primeira)
        self.assertTrue(esperar(lambda: self.bruno.cartoes[0].id == primeira))

    def test_resultados_mostra_quem_postou_e_so_quem_marcou_desfaz(self):
        self.ana.marcar_postado("1")
        self.assertTrue(esperar(lambda: "1" in self.bruno.da_dupla))
        self.bruno.ver_todas()
        self.app.processEvents()
        linha = next(c for c in self.bruno.linhas_radar if c.id == "1")
        self.assertIn("Ana postou em 22/12 às 14:32", linha.idade.text())
        self.assertEqual(self.bruno.situacao_postei("1", linha), "")

    def test_avisa_quem_ia_postar_a_mesma(self):
        self.bruno.abrir_oferta("2")
        self.bruno.copiar_oferta("2")
        self.ana.marcar_postado("2")
        self.assertTrue(esperar(lambda: "Ana acabou de postar" in self.texto_recado(self.bruno)))
        self.assertIn("Produto de teste 002", self.texto_recado(self.bruno))
        self.assertNotIn("2", self.ids(self.bruno.cartoes))
        self.bruno.recado = None
        self.bruno.copiar_oferta("2")  # ainda pode copiar, para outro grupo, mas avisado
        self.assertIn("mas atenção: Ana postou em", self.texto_recado(self.bruno))

    def test_marca_alheia_que_nao_interessa_nao_incomoda(self):
        self.ana.marcar_postado("3")
        self.assertTrue(esperar(lambda: "3" in self.bruno.da_dupla))
        self.assertEqual(self.texto_recado(self.bruno), "")

    def test_mouse_em_cima_nao_troca_o_cartao(self):
        antes = self.ids(self.bruno.cartoes)
        with patch.object(self.bruno, "mouse_na_lista", return_value=True):
            self.ana.marcar_postado(antes[0])
            self.assertTrue(esperar(lambda: antes[0] in self.bruno.da_dupla))
            self.assertEqual(self.ids(self.bruno.cartoes), antes)
        self.bruno.pulsar()
        self.assertNotIn(antes[0], self.ids(self.bruno.cartoes))

    def test_conexoes_mostra_a_situacao(self):
        self.assertIn("Ligado com Ana", self.bruno.dupla_estado.text())
        self.assertIn(str(self.nuvem), self.bruno.dupla_pasta.text())
        numero = self.bruno.pref["dupla"]["id"]
        self.bruno.guardar_dupla()
        self.assertIn("Desligado", self.bruno.dupla_estado.text())
        self.assertFalse(self.bruno.btn_sem_dupla.isVisibleTo(self.bruno))
        self.bruno.guardar_dupla(str(self.nuvem))
        self.assertEqual((self.bruno.pref["dupla"]["id"], self.bruno.pref["dupla"]["nome"]), (numero, "Bruno"))
        for fase, trecho in (("sem_pasta", "Não achei a pasta"), ("erro", "Não consegui gravar"), ("ok", "Falta ligar")):
            self.bruno.mudou_situacao_dupla({"fase": fase, "nomes": []})
            self.assertIn(trecho, self.bruno.dupla_estado.text())


if __name__ == "__main__":
    unittest.main()
