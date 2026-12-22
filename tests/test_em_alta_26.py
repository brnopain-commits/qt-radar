"""Parada "Em alta na Shopee" do radar: isolamento, barreira de acessório, limites e ritmo. Sem rede."""
import io
import json
import os
import re
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ciclo  # noqa: E402
import qt_radar as qt  # noqa: E402
from test_ciclo_26 import INICIO, TRES, Base, Loja, no  # noqa: E402


class LojaEmAlta(Loja):
    """Loja falsa que também responde a listType:2. alta: {página: [nós]}; recusa: como ela falha."""

    def __init__(self, temas=TRES, por_tema=10, alta=None, recusa=None):
        super().__init__(temas, por_tema)
        self.alta, self.recusa, self.recusa_extra = alta or {}, recusa, None

    def listas(self):
        return [q for q in self.consultas if "listType" in q]

    def open(self, req, timeout):
        q = json.loads(req.data)["query"]
        if "listType" not in q:
            return super().open(req, timeout)
        self.consultas.append(q)
        if self.ao_consultar:
            self.ao_consultar(q)
        assert "keyword" not in q and "sortType" not in q and "limit:50)" in q
        pagina = int(re.search(r"page:(\d+)", q)[1])
        recusa = self.recusa if pagina == 1 else self.recusa_extra or self.recusa
        if recusa == "401":
            raise urllib.error.HTTPError("https://exemplo", 401, "erro", {}, None)
        if recusa == "rede":
            raise urllib.error.URLError("sem rede")
        if recusa == "sem lista":
            return self._ok({"productOfferV2": None})
        if recusa == "lista nula":
            return self._ok({"productOfferV2": {"nodes": None}})
        if recusa == "vazia":
            return self._ok({"productOfferV2": {"nodes": []}})
        if recusa:
            return self._erro(recusa)
        return self._ok({"productOfferV2": {"nodes": self.alta.get(pagina, [])}})


def solto(i, nome="Garrafa térmica", **k):
    return no(i, nome, **{"shopType": [1], **k})


def cheia(pagina, quantos=50, **k):
    return [solto(90000 + pagina * 1000 + i, **k) for i in range(quantos)]


class Alta(Base):
    def setUp(self):
        super().setUp()
        self.em_alta(True)

    def parar(self, api, minutos=0.0):
        with redirect_stdout(io.StringIO()):
            return qt.visitar_em_alta(api, self.args, self.pasta, INICIO + timedelta(minutes=minutos))

    def alta(self):
        return self.ler("ciclo.json")["alta"]


class Isolamento(Alta):
    def mundo(self, nome):
        """Outra pasta e outro perfil: uma execução não pode herdar nada da anterior."""
        os.environ["APPDATA"] = str(self.raiz / nome / "perfil")
        self.saida = self.raiz / nome / "QT_Radar_2.6" / "Resultados_QT"
        self.pasta = self.saida / "Shopee"
        self.pasta.mkdir(parents=True)
        self.args = qt.ler_argumentos(["--saida", str(self.saida), "--historico"])

    def um_dia(self, api, horas=24):
        t, diario = 0.0, []
        while t < horas * 60:
            t += self.espera(t)["segundos"] / 60
            r = self.visitar(api, t)
            diario.append((round(t * 60, 1), r["tema"], r["estado"], r["novas"], r["total"]))
            t += 5 / 60
        return diario, self.ler("snapshot_shopee.json")["itens"], self.ler("minimas.json")

    def test_recusada_ou_vazia_uma_chamada_por_dia_e_o_resto_identico(self):
        # Relógio do computador parado: só o relógio falso anda, e os dois dias são comparáveis.
        with mock.patch.object(qt.time, "monotonic", return_value=1000.0):
            self.mundo("sem")
            self.em_alta(False)
            sem = self.um_dia(LojaEmAlta(por_tema=1))
            self.em_alta(True)
            for recusa in ("10010", "11001", "10020", "10035", "401", "vazia", "sem lista", "lista nula", "10000"):
                with self.subTest(recusa=recusa):
                    self.mundo(recusa)
                    api = LojaEmAlta(por_tema=1, recusa=recusa)
                    self.assertEqual(self.um_dia(api), sem)
                    # o 10000 tem três tentativas (duas requisições cada) antes de desligar
                    self.assertEqual(len(api.listas()), 6 if recusa == "10000" else 1)
                    self.assertTrue(self.alta()["desligada"])
                    self.assertIsNone(self.ler("ciclo.json")["acesso"])

    def test_26_temas_com_o_teto_apertado_tambem_ficam_identicos(self):
        self.temas = [f"produto {letra * 4}" for letra in "abcdefghijklmnopqrstuvwxyz"]
        dias = {}
        with mock.patch.object(qt.time, "monotonic", return_value=1000.0):
            for ligada in (False, True):
                self.mundo(str(ligada))
                self.em_alta(ligada)
                api = LojaEmAlta(self.temas, 20, recusa="11001")
                for tema in self.temas:
                    for k, n in enumerate(api.produtos[tema, 2]):
                        n["shopId"] = str(700 + k % 16)
                dias[ligada] = self.um_dia(api, 2)
        self.assertEqual(dias[True], dias[False])
        self.assertEqual(len(api.listas()), 1)

    def test_a_mesma_chamada_visita_o_proximo_tema(self):
        api = LojaEmAlta(recusa="10020")
        self.volta(api)
        self.assertEqual(self.espera(6)["tema"], qt.EM_ALTA)
        api.consultas.clear()
        with self.assertLogs("qt_radar", "INFO") as log:
            r = self.visitar(api, 6)
        self.assertEqual((r["estado"], r["tema"], r["erro"]), ("ok", TRES[0], None))
        self.assertEqual(["listType" in q for q in api.consultas[:2]], [True, False])
        self.assertEqual([x.getMessage() for x in log.records], ["em alta desligada por 24 h (10020)"])
        self.assertEqual(self.espera(6)["motivo"], "intervalo")

    def test_10030_pausa_o_ciclo_e_cede_a_vez(self):
        api = LojaEmAlta(recusa="10030")
        self.volta(api)
        r = self.visitar(api, 6)
        self.assertEqual((r["estado"], r["tema"], r["requisicoes"], len(api.listas())), ("limite", qt.EM_ALTA, 1, 1))
        e = self.espera(6)
        self.assertEqual((e["motivo"], round(e["segundos"] / 60), e["tema"]), ("limite", 15, TRES[0]))
        self.assertFalse(self.alta()["desligada"])
        self.assertEqual(len(self.lista()), 30)

    def test_10000_tenta_em_60_min_e_na_terceira_desliga(self):
        api = LojaEmAlta(recusa="10000")
        self.volta(api)
        horas, t = [], 6.0
        while t < 40 * 60:
            antes = len(api.listas())
            self.assertEqual(self.visitar(api, t)["estado"], "ok")
            horas += [t] if len(api.listas()) > antes else []
            t += 10
        self.assertEqual([round((b - a) / 60) for a, b in zip(horas, horas[1:])][:4], [1, 1, 24, 1])
        self.assertEqual(self.ler("ciclo.json")["falhas_seguidas"], 0)

    def test_sem_internet_e_falha_normal_do_ciclo(self):
        api = LojaEmAlta(recusa="rede")
        self.volta(api)
        api.http_erro = 503, {}
        r = self.visitar(api, 6)
        self.assertEqual((r["estado"], r["tema"], r["erro"]["codigo"]), ("falhou", TRES[0], "conexão"))
        self.assertEqual((self.alta()["falhas"], self.alta()["repetir"]), (0, None))
        self.assertEqual(self.ler("ciclo.json")["falhas_seguidas"], 1)

    def test_so_a_complementar_falhou(self):
        for recusa in ("10000", "10020", "11001", "401", "vazia"):
            with self.subTest(recusa=recusa):
                self.mundo(recusa)
                api = LojaEmAlta(alta={1: cheia(1)})
                api.recusa_extra = recusa
                r = self.parar(api)
                self.assertEqual((r["estado"], r["erro"], r["total"]), ("ok", None, 50))
                self.assertEqual((self.alta()["desligada"], self.alta()["repetir"]), (False, None))

    def test_tres_leituras_sem_aprovado_desligam(self):
        api = LojaEmAlta(alta={1: cheia(1, sales=1)})
        with self.assertLogs("qt_radar", "INFO") as log:
            for k in range(3):
                self.assertFalse(self.alta()["desligada"] if k else False)
                self.assertEqual(self.parar(api, k * 60)["estado"], "ok")
        self.assertTrue(self.alta()["desligada"])
        self.assertIsNone(self.parar(api, 180))
        self.assertIn("em alta desligada por 24 h (sem ofertas aprovadas)", log.output[-1])

    def test_loja_sem_resposta_nao_conta_como_leitura_vazia_nem_aparece(self):
        api = LojaEmAlta(alta={1: cheia(1, 10, shopType=[])})
        api.lojas_falham = True
        for k in range(4):
            r = self.parar(api, k * 60)
            self.assertEqual((r["estado"], r["erro"], r["total"]), ("ok", None, 0))
        self.assertFalse(self.alta()["desligada"])
        self.assertIsNone(self.ler("snapshot_shopee.json")["tentativa"]["erro"])

    def test_desligada_nas_preferencias_ou_no_codigo(self):
        api = LojaEmAlta(alta={1: cheia(1)})
        qt.gravar_prefs(em_alta=False)
        self.um_dia(api, 2)
        self.assertIsNone(self.parar(api, 121))
        qt.gravar_prefs(em_alta=True)
        self.em_alta(False)
        self.um_dia(api, 1)
        self.assertEqual(api.listas(), [])

    def test_cancelada_nao_grava_nada(self):
        api = LojaEmAlta(alta={1: cheia(1)})
        self.volta(api)
        antes = {f.name: f.read_bytes() for f in self.pasta.iterdir()}

        def cancelar(q):
            if "listType" in q:
                raise qt.Cancelada()
        api.ao_consultar = cancelar
        with self.assertRaises(qt.Cancelada):
            self.visitar(api, 6)
        self.assertEqual({f.name: f.read_bytes() for f in self.pasta.iterdir()}, antes)


class Barreira(Alta):
    temas = None

    def test_acessorio_fica_fora_e_produto_entra_com_o_tema_certo(self):
        nomes = {1: "Filtro para air fryer kit 100", 2: "Pulseira compatível com smartwatch",
                 3: "Capinhas para iPhone 15", 4: "Kit 100 folhas para air fryer",
                 5: "Garrafa térmica 1 litro inox", 6: "Air fryer 5 litros digital"}
        api = LojaEmAlta(alta={1: [solto(i, productName=nome) for i, nome in nomes.items()]})
        vistos, avaliar = [], qt.verificacao.avaliar

        def gravar(x, hist, tema=None, hoje=None):
            vistos.append(json.dumps([str(tema), str(x)], ensure_ascii=False))
            return avaliar(x, hist, tema, hoje)
        with mock.patch.object(qt.verificacao, "avaliar", gravar), self.assertLogs("qt_radar", "INFO") as log:
            r = self.parar(api)
        self.assertEqual((r["tema"], r["total"]), ("Em alta na Shopee", 2))
        self.assertEqual({i["nome"]: (i["tema"], i["em_alta"]) for i in self.lista().values()},
                         {nomes[5]: ("", True), nomes[6]: ("air fryer", True)})
        self.assertTrue(vistos)
        self.assertFalse([v for v in vistos if "Em alta" in v])
        self.assertFalse([q for q in api.consultas if "Em alta" in q or "keyword" in q])
        self.assertEqual([x.getMessage() for x in log.records], ["em alta: 6 recebidos, 2 aprovados"])

    def test_tema_curto_nao_serve_de_prova(self):
        qt.registrar_busca(["tv", "4k"])  # verificacao.py aceita qualquer nome para um tema sem palavra longa
        api = LojaEmAlta(alta={1: [solto(1, productName="Capinhas para iPhone 15"), solto(2)]})
        self.parar(api)
        self.assertEqual({i["id"]: i["tema"] for i in self.lista().values()}, {"2": ""})

    def test_item_que_ja_tinha_tema_so_ganha_a_marca_e_ela_dura_24_horas(self):
        api = LojaEmAlta([qt.SHOPEE_TEMAS[0]], 3)
        self.visitar(api)
        self.assertEqual({i["em_alta"] for i in self.lista().values()}, {False})
        api.alta = {1: [dict(api.produtos["fone bluetooth", 2][0])]}
        self.parar(api, 5)
        self.assertEqual({i["id"]: (i["tema"], i["em_alta"]) for i in self.lista().values()},
                         {"1001": ("fone bluetooth", True), "1002": ("fone bluetooth", False),
                          "1003": ("fone bluetooth", False)})
        api.alta = {}
        with mock.patch.object(qt, "temas_do_radar", lambda prefs=None: ["fone bluetooth"]):
            self.em_alta(False)
            for minutos, marca in ((23 * 60, True), (24 * 60 + 4, True), (24 * 60 + 6, False)):
                self.visitar(api, minutos)
                self.assertEqual(self.lista()["1001"]["em_alta"], marca)

    def test_item_sem_tema_que_aparece_em_outra_busca_continua_valendo(self):
        api = LojaEmAlta(["fone bluetooth"], 3, alta={1: [solto(5)]})
        self.parar(api)
        api.produtos["fone bluetooth", 2].append(solto(5))
        self.assertEqual(self.visitar(api, 10)["tema"], "fone bluetooth")
        item = self.lista()["5"]
        self.assertEqual((item["tema"], item["em_alta"], item["visto"][11:16]), ("", True, "10:10"))

    def test_conferir_usa_a_mesma_barreira(self):
        api = LojaEmAlta(alta={1: [solto(5), solto(6)]})
        self.parar(api)
        api.produtos["alta", 2] = [solto(5), solto(6, productName="Capinhas para iPhone 15")]
        r = self.conferir(api, "5", 3)
        self.assertEqual((r["resultado"], r["item"]["tema"], r["item"]["em_alta"]), ("igual", "", True))
        r = self.conferir(api, "6", 4)
        self.assertEqual((r["resultado"], r["motivo"]), ("saiu", "Acessório ou peça"))
        self.assertEqual(list(self.lista()), ["5"])


class ListaEmAlta(Alta):
    def test_paginas_giram_e_a_primeira_leitura_de_cada_uma_e_base(self):
        api = LojaEmAlta(alta={p: cheia(p) for p in range(1, 5)})
        paginas = []
        for k in range(4):
            api.consultas.clear()
            self.assertEqual(self.parar(api, k * 50)["novas"], 0)
            paginas.append([int(re.search(r"page:(\d+)", q)[1]) for q in api.listas()])
        self.assertEqual(paginas, [[1, 2], [1, 3], [1, 4], [1, 2]])
        api.alta[1] = [*cheia(1)[1:], solto(99999)]
        self.assertEqual(self.parar(api, 200)["novas"], 1)
        self.assertEqual(self.lista()["99999"]["novo_motivo"], "produto")

    def test_complementar_curta_ou_vazia_volta_para_a_2(self):
        api = LojaEmAlta(alta={1: cheia(1), 2: cheia(2), 3: cheia(3, 7)})
        for k in range(3):
            self.parar(api, k * 50)
        self.assertEqual([re.search(r"page:(\d+)", q)[1] for q in api.listas()], ["1", "2", "1", "3", "1", "2"])
        curta = LojaEmAlta(alta={1: cheia(1, 20)})
        self.parar(curta, 200)
        self.assertEqual(len(curta.listas()), 1)

    def test_item_sem_tema_segue_os_90_minutos_e_o_desligamento(self):
        api = LojaEmAlta(alta={1: cheia(1, 5)})
        self.volta(api)
        self.assertEqual(self.visitar(api, 6)["tema"], qt.EM_ALTA)
        api.recusa = "10000"
        for k in range(1, 12):                         # sem resposta não tira nada
            self.visitar(api, 6 + k * 10)
        self.assertEqual(sum(not i["tema"] for i in self.lista().values()), 5)
        api.recusa = "11001"                           # desligada: como tema fora do radar
        for k in range(12, 20):
            self.visitar(api, 6 + k * 10)
        self.assertTrue(self.alta()["desligada"])
        self.assertEqual(sum(not i["tema"] for i in self.lista().values()), 0)

    def test_filtro_mais_alto_tira_tambem_os_em_alta(self):
        api = LojaEmAlta(alta={1: [solto(1), solto(2, preco="60.00"), solto(3, sales=70)]})
        self.parar(api)
        self.assertEqual(set(self.lista()), {"1", "2", "3"})
        historico = self.ler("minimas.json")
        self.args = qt.ler_argumentos(["--saida", str(self.saida), "--historico", "--piso", "80", "--vendas", "100"])
        self.assertEqual(self.visitar(api, 5)["tema"], TRES[0])
        self.assertEqual({i for i, x in self.lista().items() if x["em_alta"]}, {"1"})
        self.assertLessEqual(historico.items(), self.ler("minimas.json").items())
        self.args = qt.ler_argumentos(["--saida", str(self.saida), "--historico"])
        self.assertEqual(self.parar(api, 10)["novas"], 0)
        self.assertLessEqual({"1", "2", "3"}, set(self.lista()))

    def test_historico_de_preco_e_gravado_igual(self):
        self.parar(LojaEmAlta(alta={1: cheia(1, 3)}))
        self.assertEqual({tuple(d.items()) for d in self.ler("minimas.json").values()}, {(("2026-12-22", 10000),)})
        self.assertEqual(len(self.ler("minimas.json")), 3)

    def test_no_maximo_dois_sem_tema_por_bloco_de_seis(self):
        self.temas = [f"produto {letra * 4}" for letra in "abcdefghijklmnopqrstuvwxyz"]
        api = LojaEmAlta(self.temas, 4, alta={1: cheia(1, ratingStar="5.0", sales=99999)})
        for k, tema in enumerate(self.temas):          # lojas comuns, com menos pontos
            for n in api.produtos[tema, 2]:
                n.update(shopId=str(500 + k), sales=60, ratingStar="4.6")
        self.volta(api)
        self.assertEqual(self.visitar(api, 60)["tema"], qt.EM_ALTA)
        itens = sorted(self.lista().values(), key=lambda i: i["pos"])
        self.assertEqual(len(itens), 26 * 4 + 50)
        self.assertGreater(min(i["confianca"]["pontos"] for i in itens if not i["tema"]),
                           max(i["confianca"]["pontos"] for i in itens if i["tema"]))
        com_tema = [k for k, i in enumerate(itens) if i["tema"]]
        for b in range(0, com_tema[-1] - 5, 6):        # até acabarem os outros, em toda a lista
            self.assertLessEqual(sum(not i["tema"] for i in itens[b:b + 6]), 2)
        self.assertEqual(len({i["loja_id"] for i in itens[:6]}), 6)

    def test_nao_entra_na_busca_manual_nem_nas_preferencias(self):
        api = LojaEmAlta(alta={1: cheia(1)})
        self.volta(api)
        self.visitar(api, 6)
        self.assertNotIn(qt.EM_ALTA, qt.temas_do_radar())
        self.assertNotIn(qt.EM_ALTA, self.ler("snapshot_shopee.json")["temas"])
        api.consultas.clear()
        self.buscar(api, "smartwatch")
        self.assertEqual(api.listas(), [])

    def test_estado_antigo_do_ciclo_sem_a_parada(self):
        api = LojaEmAlta(alta={1: cheia(1)})
        self.volta(api)
        estado = self.ler("ciclo.json")
        del estado["alta"], estado["avulsos"]
        (self.pasta / "ciclo.json").write_text(json.dumps(estado), encoding="utf-8")
        self.assertEqual(self.visitar(api, 6)["tema"], qt.EM_ALTA)


class RitmoComEmAlta(Alta):
    temas = None

    def test_oito_horas_27_posicoes_e_9_requisicoes_na_parada(self):
        qt.registrar_busca(["controle ps5", "mouse gamer", "teclado gamer", "perfume", "geladeira", "micro-ondas"])
        todos = qt.temas_do_radar()
        self.assertEqual(len(todos), 26)
        paginas = {p: cheia(p, shopType=[]) for p in range(1, 5)}
        for nos in paginas.values():
            for k, n in enumerate(nos):
                n["shopId"] = str(900 + k)              # 50 lojas na página 1 e outras 6 na complementar
        for p in (2, 3, 4):
            for k in range(6):
                paginas[p][k]["shopId"] = str(980 + k)
        api = LojaEmAlta(todos, 20, alta=paginas)
        for tema in todos:
            for k, n in enumerate(api.produtos[tema, 2]):
                n["shopId"] = str(700 + k % 16)
        t, pedidos, vistos, ordem, mais_velho = 0.0, [], {}, [], 0.0
        api.ao_consultar = lambda q: pedidos.append(t)
        while t < 480:
            espera = self.espera(t)
            t += espera["segundos"] / 60
            r = self.visitar(api, t)
            self.assertEqual((r["estado"], r["tema"], r["requisicoes"]),
                             ("ok", espera["tema"], 9 if r["tema"] == qt.EM_ALTA else 4))
            ordem.append(r["tema"])
            if len(vistos) == 27:
                mais_velho = max(mais_velho, t - min(vistos.values()))
            vistos[r["tema"]] = t
            t += 5 / 60
        self.assertEqual(ordem[:27], [*todos, qt.EM_ALTA])   # entra no fim da primeira volta
        pior = max(sum(p <= q < p + 60 for q in pedidos) for p in pedidos)
        self.medido = pior, mais_velho, ordem.count(qt.EM_ALTA)
        self.assertLessEqual(pior, 200)
        self.assertLessEqual(mais_velho, 70)
        self.assertGreaterEqual(ordem.count(qt.EM_ALTA), 7)

    def test_relogio_atrasado_leva_a_parada_junto(self):
        t0 = INICIO.timestamp()
        estado = ciclo.carregar(None, t0)
        ciclo.anotar_alta(estado, "desligar", t0, t0)
        ciclo.anotar_gasto(estado, 1, t0, "avulsos")
        atrasado = ciclo.carregar(json.loads(json.dumps(estado)), t0 - 3600)
        self.assertEqual(atrasado["alta"]["repetir"] - (t0 - 3600), ciclo.DIA)
        self.assertEqual(ciclo.disponivel(atrasado, t0 - 3600), ciclo.TETO - 1)


if __name__ == "__main__":
    unittest.main()
