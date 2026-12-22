"""Radar automático: ciclo, fusão, NOVO, histórico e limites. Sem rede, sem conta, com relógio injetado.

A loja falsa responde no lugar do HTTP. O cliente é o de verdade: assinatura, repetição,
contagem de requisições e tratamento de 10000, 10030, 429 e 401 são os do programa.
"""
import contextlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import ciclo
import qt_radar as qt

INICIO = datetime(2026, 12, 22, 10, 0, tzinfo=qt.FUSO)
TRES = ["fone bluetooth", "smartwatch", "air fryer"]
RAIZ = Path(__file__).resolve().parent.parent
ARQUIVOS = ("snapshot_shopee.json", "minimas.json", "ciclo.json")


def no(i, tema, preco="100.00", **k):
    return {"itemId": str(i), "productName": f"{tema} modelo {i}", "priceMin": preco, "priceMax": preco,
            "priceDiscountRate": 0, "sales": 900, "ratingStar": "4.9", "shopName": f"Loja {i}",
            "offerLink": f"https://s.shopee.com.br/{i}", "productLink": "", "imageUrl": "", "shopType": [],
            "shopId": str(700000 + int(i)), "commissionRate": "0.05", "commission": "5", **k}


class Loja(qt.Shopee):
    """Shopee falsa. produtos: {(tema, sortType): [nós]}; sem a ordem, vale a de mais vendidos."""
    pausa = 0

    def __init__(self, temas=TRES, por_tema=10):
        super().__init__("123456", "teste")
        self.http = self
        self.produtos = {(t, 2): [no(1000 * (k + 1) + i, t) for i in range(1, por_tema + 1)]
                         for k, t in enumerate(temas)}
        self.falham, self.ordens_que_falham, self.lojas_falham = set(), set(), False
        self.erro, self.http_erro, self.ao_consultar = None, None, None
        self.consultas, self.esperas, self.notas = [], [], {}
        self.aceita_loja_no_item = True

    def esperar(self, segundos):
        if segundos > 0:
            self.esperas.append(segundos)

    def open(self, req, timeout):
        q = json.loads(req.data)["query"]
        self.consultas.append(q)
        if self.ao_consultar:
            self.ao_consultar(q)
        if self.http_erro:
            codigo, cabecalhos = self.http_erro
            raise urllib.error.HTTPError("https://exemplo", codigo, "erro", cabecalhos, None)
        if self.erro:
            return self._erro(self.erro)
        if "shopOfferV2" in q:
            if self.lojas_falham is True or (self.lojas_falham and re.search(self.lojas_falham, q)):
                return self._erro("10000")
            return self._ok({m[1] or "shopOfferV2": {"nodes": [
                {"shopId": m[2], "ratingStar": self.notas.get(m[2], "4.8"), "shopType": []}]}
                for m in re.finditer(r"(?:(loja\d+):)?shopOfferV2\(shopId:(\d+)", q)})
        if m := re.search(r"itemId:(\d+)(,shopId:\d+)?", q):
            if m[2] and not self.aceita_loja_no_item:
                return self._ok({"productOfferV2": {"nodes": []}})
            achado = [n for nos in self.produtos.values() for n in nos if n["itemId"] == m[1]][:1]
            return self._ok({"productOfferV2": {"nodes": achado}})
        tema = json.loads(re.search(r'keyword:("(?:[^"\\]|\\.)*")', q)[1])
        ordem = int((re.search(r"sortType:(\d)", q) or [0, 0])[1])
        if tema in self.falham or ordem in self.ordens_que_falham:
            return self._erro("10000")
        pagina, limite = int(re.search(r"page:(\d+)", q)[1]), int(re.search(r"limit:(\d+)", q)[1])
        nos = self.produtos.get((tema, ordem), self.produtos.get((tema, 2), []))
        return self._ok({"productOfferV2": {"nodes": nos[(pagina - 1) * limite:pagina * limite]}})

    @staticmethod
    def _ok(dados):
        return io.BytesIO(json.dumps({"data": dados}).encode())

    @staticmethod
    def _erro(codigo):
        return io.BytesIO(json.dumps({"errors": [{"message": "x", "extensions": {"code": codigo}}]}).encode())

    def precos(self, novos):
        for nos in self.produtos.values():
            for n in nos:
                if n["itemId"] in novos:
                    n.update(priceMin=novos[n["itemId"]], priceMax=novos[n["itemId"]])

    def buscas(self):
        return [q for q in self.consultas if "keyword" in q]


class Base(unittest.TestCase):
    temas = TRES

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.raiz = Path(temp.name)
        self.appdata = self.raiz / "appdata"
        self.saida = self.raiz / "QT_Radar_2.6" / "Resultados_QT"
        self.pasta = self.saida / "Shopee"
        self.pasta.mkdir(parents=True)
        # A parada "em alta" tem testes próprios (test_em_alta_26): aqui só andam os temas.
        self.em_alta(False)
        ambiente = {"APPDATA": str(self.appdata), "SHOPEE_APP_ID": "", "SHOPEE_APP_SECRET": ""}
        for p in (mock.patch.dict(os.environ, ambiente), mock.patch.object(qt.time, "sleep"),
                  mock.patch.dict(qt._gasto_sem_registro, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        if self.temas:
            p = mock.patch.object(qt, "temas_do_radar", lambda prefs=None: list(self.temas))
            p.start()
            self.addCleanup(p.stop)
        self.args = qt.ler_argumentos(["--saida", str(self.saida), "--historico", "--paginas", "2", "--sem-ganhos"])

    def em_alta(self, ligada):
        p = mock.patch.object(qt, "EM_ALTA_LIGADA", ligada)
        p.start()
        self.addCleanup(p.stop)

    def visitar(self, api, minutos=0.0):
        with redirect_stdout(io.StringIO()):
            return qt.visitar_proximo(api, self.args, self.pasta, INICIO + timedelta(minutes=minutos))

    def volta(self, api, minutos=0.0):
        return [self.visitar(api, minutos + k * 2) for k in range(len(self.temas))]

    def varrer(self, api, minutos=0.0, temas=None):
        with redirect_stdout(io.StringIO()):
            return qt.snapshot_shopee(api, self.args, self.pasta, temas or self.temas,
                                      INICIO + timedelta(minutes=minutos))

    def conferir(self, api, item, minutos=0.0):
        with redirect_stdout(io.StringIO()):
            return qt.conferir_item(api, self.args, self.pasta, item, INICIO + timedelta(minutes=minutos))

    def buscar(self, api, *temas):
        args = qt.ler_argumentos(["--saida", str(self.saida), "--historico", "--paginas", "2", "--sem-ganhos",
                                  *[a for t in temas for a in ("--tema", t)]])
        with redirect_stdout(io.StringIO()):
            qt.rodada(api, args)
        return args.resumo

    def ler(self, nome):
        return json.loads((self.pasta / nome).read_text(encoding="utf-8"))

    def lista(self):
        return {i["id"]: i for i in self.ler("snapshot_shopee.json")["itens"]}

    def espera(self, minutos=0.0):
        return qt.espera_do_ciclo(self.pasta, INICIO + timedelta(minutes=minutos))


class Erro10000(Base):
    def test_no_ultimo_tema_mantem_a_lista_e_grava_o_historico(self):
        self.assertEqual(self.varrer(Loja())["total"], 30)
        (self.pasta / "minimas.json").unlink()
        ruim = Loja()
        ruim.falham = {"air fryer"}
        dados = self.varrer(ruim, 60)
        self.assertEqual((dados["estado"], dados["total"]), ("parcial", 30))
        self.assertEqual(dados["tentativa"]["erro"]["codigo"], "10000")
        self.assertEqual(len(self.ler("minimas.json")), 30)  # os 20 de agora e os 10 da cópia

    def test_so_nos_vendedores_mantem_a_lista_e_avisa_que_foi_parcial(self):
        self.varrer(Loja())
        ruim = Loja()
        ruim.lojas_falham = True
        dados = self.varrer(ruim, 60)
        self.assertEqual((dados["estado"], dados["total"]), ("parcial", 30))
        # não confirmado agora: continua com a hora em que foi visto de verdade
        self.assertEqual({i["visto"] for i in dados["itens"]}, {INICIO.isoformat()})

    def test_lote_de_lojas_com_erro_nao_cancela_os_seguintes(self):
        api = Loja(["fone bluetooth"], 20)
        api.lojas_falham = r"loja0:shopOfferV2\(shopId:701001\b"
        dados = self.varrer(api, temas=["fone bluetooth"])
        self.assertEqual((dados["estado"], dados["total"]), ("parcial", 12))  # faltou só o 1º lote de 8

    def test_vendedores_nao_sao_consultados_depois_de_limite_ou_recusa(self):
        for codigo, estado in (("10030", "limite"), ("10020", "acesso")):
            with self.subTest(codigo=codigo):
                api = Loja()

                def consulta(q, api=api, codigo=codigo):
                    if "smartwatch" in q:
                        api.erro = codigo
                api.ao_consultar = consulta
                self.assertEqual(self.varrer(api)["estado"], estado)
                self.assertFalse([q for q in api.consultas if "shopOfferV2" in q])

    def test_busca_manual_com_10000_no_ultimo_tema(self):
        self.buscar(Loja(), *TRES)
        ruim = Loja()
        ruim.falham = {"air fryer"}
        resumo = self.buscar(ruim, *TRES)
        self.assertTrue(resumo["parcial"])
        self.assertEqual(resumo["total"], 20)
        self.assertEqual(len(self.lista()), 30)
        dia = self.ler("ofertas_hoje.json")["itens"].values()
        self.assertEqual((len(dia), sum(1 for i in dia if i["atual"] and i["link"])), (30, 30))


class Fusao(Base):
    def test_tres_temas_uma_volta_sem_novo_e_sem_link_apagado(self):
        api = Loja()
        self.assertEqual([r["novas"] for r in self.volta(api)], [0, 0, 0])
        for k in range(1, 4):
            self.volta(api, k * 10)
        dados = self.ler("snapshot_shopee.json")
        self.assertEqual((dados["total"], dados["novas"], dados["estado"]), (30, 0, "ok"))
        self.assertTrue(all(i["link"] for i in dados["itens"]))
        self.assertFalse(any(i["nova"] or i["novo_em"] or i["novo_motivo"] for i in dados["itens"]))
        self.assertEqual([i["pos"] for i in dados["itens"]], list(range(30)))

    def test_item_que_volta_reprovado_sai_na_mesma_visita(self):
        api = Loja()
        self.volta(api)
        fones = api.produtos["fone bluetooth", 2]
        fones[0].update(sales=3)                                 # poucas vendas
        fones[1].update(priceMin="100.00", priceMax="900.00")    # preço isca
        api.notas["701003"] = "3.1"                              # loja mal avaliada
        fones[3].update(offerLink="")                            # sem link de afiliado
        self.visitar(api, 10)
        self.assertEqual(sorted(set(map(str, range(1001, 1011))) - set(self.lista())),
                         ["1001", "1002", "1003", "1004"])

    def test_ausente_fica_ate_90_min_e_depois_da_nova_leitura_do_tema(self):
        api = Loja()
        self.volta(api)
        del api.produtos["fone bluetooth", 2][0]
        self.volta(api, 60)
        self.assertIn("1001", self.lista())
        self.assertEqual(self.lista()["1001"]["visto"], INICIO.isoformat())
        self.visitar(api, 91)
        self.assertNotIn("1001", self.lista())
        self.assertEqual(len(self.lista()), 29)

    def test_item_de_tema_que_falhou_nao_sai(self):
        api = Loja()
        self.volta(api)
        api.falham = {"fone bluetooth"}
        for k in range(1, 60):
            self.visitar(api, k * 5)
        self.assertEqual(sum(i["tema"] == "fone bluetooth" for i in self.lista().values()), 10)
        self.assertEqual(self.lista()["1001"]["visto"], INICIO.isoformat())

    def test_limite_absoluto_de_dez_horas(self):
        api = Loja()
        self.volta(api)
        api.falham = set(TRES)
        self.visitar(api, 599)
        self.assertEqual(len(self.lista()), 30)
        self.visitar(api, 606)
        self.assertEqual(self.lista(), {})

    def test_tema_fora_do_radar_sai_depois_da_validade(self):
        api = Loja()
        self.volta(api)
        self.temas = TRES[:2]
        self.visitar(api, 80)
        self.assertEqual(len(self.lista()), 30)
        self.visitar(api, 100)
        self.visitar(api, 102)
        self.assertEqual({i["tema"] for i in self.lista().values()}, set(TRES[:2]))

    def test_vendedor_sem_resposta_mantem_o_item_mas_nao_o_preco_antigo(self):
        api = Loja()
        self.volta(api)
        api.lojas_falham = True
        api.precos({"1001": "80.00"})
        r = self.visitar(api, 10)
        self.assertEqual(r["estado"], "parcial")
        self.assertNotIn("1001", self.lista())
        self.assertEqual(len(self.lista()), 29)

    def test_mesmo_item_em_outro_tema_continua_valendo_pelo_tema_do_nome(self):
        # O teclado aparece também na busca de "fone bluetooth", onde estaria fora do tema.
        api = Loja()
        self.volta(api)
        api.produtos["fone bluetooth", 2].append(dict(api.produtos["smartwatch", 2][0]))
        self.visitar(api, 10)
        item = self.lista()["2001"]
        self.assertEqual((item["tema"], item["visto"][11:16]), ("smartwatch", "10:10"))

    def test_anuncio_que_ganhou_variacao_nao_duplica_nem_vira_novo(self):
        api = Loja()
        self.volta(api)
        api.produtos["fone bluetooth", 2][0].update(priceMin="70.00", priceMax="120.00")
        self.visitar(api, 10)
        item = self.lista()["1001"]
        self.assertEqual((item["ref"], item["preco"], item["nova"]), ("shopee:1001", 7000, False))
        self.assertEqual(len(self.lista()), 30)

    def filtrar(self, **k):
        args = [x for nome, v in k.items() for x in ("--" + nome, str(v))]
        self.args = qt.ler_argumentos(["--saida", str(self.saida), "--historico", *args])

    def test_filtro_mais_alto_tira_os_antigos_na_visita_seguinte(self):
        api = Loja()
        smart = api.produtos["smartwatch", 2]
        smart[0].update(priceMin="60.00", priceMax="60.00")
        smart[1].update(sales=70)
        api.notas["702003"] = "4.3"
        self.volta(api)
        historico = self.ler("minimas.json")
        for filtro, sai in (({"piso": 80}, "2001"), ({"vendas": 100}, "2002"), ({"nota": 4.5}, "2003")):
            with self.subTest(filtro=filtro):
                self.filtrar(**filtro)
                self.assertEqual(self.visitar(api, 10)["tema"], "fone bluetooth")  # o tema deles não é revisitado
                self.assertEqual(set(map(str, range(2001, 2011))) - set(self.lista()), {sai})
                self.assertEqual(self.ler("minimas.json"), historico)
                self.filtrar()
                novas = [self.visitar(api, 12 + k * 2)["novas"] for k in range(5)]
                self.assertEqual((novas, len(self.lista())), ([0] * 5, 30))         # voltou, e não como NOVO
                self.assertFalse(self.lista()[sai]["novo_em"])
                for nome in ARQUIVOS:
                    (self.pasta / nome).unlink()
                self.volta(api)
                historico = self.ler("minimas.json")

    def test_filtro_vale_com_a_shopee_fora_do_ar_e_nao_na_agendada(self):
        api = Loja()
        api.produtos["smartwatch", 2][0].update(priceMin="60.00", priceMax="60.00")
        self.volta(api)
        self.filtrar(piso=80)
        self.args.auto = True   # a agendada não conhece os filtros da janela
        self.visitar(api, 10)
        self.assertEqual(len(self.lista()), 30)
        self.args.auto = False
        api.falham = set(TRES)
        self.assertEqual(self.visitar(api, 12)["estado"], "falhou")
        self.assertEqual(len(self.lista()), 29)

    def test_lista_da_versao_anterior_filtrada_nao_volta_como_novo(self):
        api = Loja()
        api.produtos["fone bluetooth", 2][0].update(priceMin="60.00", priceMax="60.00")
        self.volta(api)
        (self.pasta / "ciclo.json").unlink()       # como na 2.5.1: há lista, mas não há memória
        self.filtrar(piso=80)
        self.volta(api, 10)
        self.assertNotIn("1001", self.lista())
        self.filtrar()
        self.assertEqual([r["novas"] for r in self.volta(api, 20)], [0, 0, 0])
        self.assertIn("1001", self.lista())

    def test_busca_manual_e_ciclo_alimentam_a_mesma_lista(self):
        with mock.patch.object(qt, "datetime", wraps=datetime) as relogio:
            relogio.now.side_effect = lambda tz=None: INICIO + timedelta(minutes=5)
            api = Loja()
            self.visitar(api)
            self.buscar(api, "smartwatch")
            self.assertEqual({i["tema"] for i in self.lista().values()}, {"fone bluetooth", "smartwatch"})
            self.assertEqual(self.espera(6)["tema"], "air fryer")  # os outros dois já estão em dia
            self.buscar(api, "air fryer")
            painel = self.ler("ofertas_hoje.json")["itens"].values()
            self.assertEqual((len(painel), sum(i["atual"] for i in painel)), (20, 20))


class SeloNovo(Base):
    def test_produto_inedito_dura_30_minutos(self):
        api = Loja()
        self.volta(api)
        api.produtos["fone bluetooth", 2].append(no(1099, "fone bluetooth"))
        r = self.visitar(api, 10)
        self.assertEqual((r["novas"], r["total"]), (1, 31))
        novo = self.lista()["1099"]
        self.assertEqual((novo["nova"], novo["novo_motivo"], novo["novo_em"]),
                         (True, "produto", (INICIO + timedelta(minutes=10)).isoformat()))
        self.assertEqual(self.ler("snapshot_shopee.json")["novas"], 1)
        self.visitar(api, 39)
        self.assertTrue(self.lista()["1099"]["nova"])
        self.assertEqual(self.visitar(api, 40)["novas"], 0)
        self.assertFalse(self.lista()["1099"]["nova"])
        self.assertEqual(self.ler("snapshot_shopee.json")["novas"], 0)

    def test_queda_de_preco(self):
        for preco, novas, motivo in (("70.00", 1, "preco"), ("97.00", 1, "preco"), ("97.01", 0, ""),
                                     ("99.00", 0, ""), ("130.00", 0, "")):
            with self.subTest(preco=preco):
                for nome in ARQUIVOS:
                    (self.pasta / nome).unlink(missing_ok=True)
                api = Loja()
                self.volta(api)
                api.precos({"1001": preco})
                self.assertEqual(self.visitar(api, 10)["novas"], novas)
                self.assertEqual(self.lista()["1001"]["novo_motivo"], motivo)

    def test_pagina_complementar_lida_pela_primeira_vez_e_base(self):
        api = Loja(por_tema=20)
        api.produtos["fone bluetooth", 5] = [no(1500 + i, "fone bluetooth") for i in range(20)]
        self.volta(api)
        r = self.visitar(api, 10)  # segunda visita do dia: a complementar é a de comissão
        self.assertIn("sortType:5,page:1", api.buscas()[-1])
        self.assertEqual((r["novas"], r["total"]), (0, 80))
        api.produtos["fone bluetooth", 5][0] = no(1599, "fone bluetooth")
        for minutos in (12, 14, 16, 18, 20, 22, 24, 26, 28):  # mais três voltas: a comissão vem de novo
            self.visitar(api, minutos)
        self.assertEqual({i["id"] for i in self.lista().values() if i["novo_motivo"]}, {"1599"})

    def test_quem_some_e_volta_na_semana_nao_e_novo_e_depois_de_7_dias_e(self):
        api = Loja()
        self.volta(api)
        fora = api.produtos["fone bluetooth", 2].pop()
        for dia in (1, 2, 3):
            self.volta(api, dia * 1440)
        self.assertNotIn(fora["itemId"], self.lista())
        api.produtos["fone bluetooth", 2].append(fora)
        self.assertEqual(self.visitar(api, 4 * 1440)["novas"], 0)
        api.produtos["fone bluetooth", 2].pop()
        self.visitar(api, 4 * 1440 + 2)
        self.visitar(api, 4 * 1440 + 4)
        for dia in range(5, 13):
            self.volta(api, dia * 1440)
        api.produtos["fone bluetooth", 2].append(fora)
        self.assertEqual(self.visitar(api, 13 * 1440)["novas"], 1)


class Visita(Base):
    def test_no_maximo_duas_buscas_e_a_complementar_alterna(self):
        self.temas = ["fone bluetooth"]
        api = Loja(self.temas, 45)
        vistos = []
        for minutos in (0, 2, 4, 6, 1440):
            api.consultas.clear()
            self.assertEqual(self.visitar(api, minutos)["estado"], "ok")
            primeira, segunda = api.buscas()
            self.assertIn("sortType:2,page:1", primeira)
            vistos.append(re.search(r"sortType:\d,page:\d", segunda)[0])
        # página 2 dos mais vendidos, comissão, relevância; e a página 2 abre o dia seguinte
        self.assertEqual(vistos, ["sortType:2,page:2", "sortType:5,page:1", "sortType:1,page:1",
                                  "sortType:2,page:2", "sortType:2,page:2"])

    def test_falha_da_complementar_nao_conta_contra_o_tema(self):
        api = Loja(por_tema=20)
        self.volta(api)
        api.ordens_que_falham = {5}
        r = self.visitar(api, 10)
        self.assertEqual((r["estado"], r["erro"]), ("ok", None))
        ficha = self.ler("ciclo.json")["temas"]["fone bluetooth"]
        self.assertEqual((ficha["falhas"], ficha["repetir"]), (0, None))
        self.assertEqual(self.lista()["1001"]["visto"][11:16], "10:10")

    def test_preco_divergente_entre_as_duas_paginas_nao_entra(self):
        api = Loja(por_tema=20)
        self.volta(api)
        api.produtos["fone bluetooth", 5] = [no(1001, "fone bluetooth", "50.00")]
        self.visitar(api, 10)
        self.assertNotIn("1001", self.lista())

    def test_retorno_e_formato_dos_itens(self):
        api = Loja()
        r = self.visitar(api)
        self.assertEqual(r, {"estado": "ok", "tema": "fone bluetooth", "quando": "2026-12-22T10:00:00-03:00",
                             "novas": 0, "total": 10, "requisicoes": 3, "erro": None})
        self.assertEqual(r["requisicoes"], len(api.consultas))
        dados = self.ler("snapshot_shopee.json")
        self.assertEqual(dados["tentativa"], {"quando": "2026-12-22T10:00:00-03:00", "hora": "10:00:00",
                                              "estado": "ok", "tema": "fone bluetooth", "erro": None})
        self.assertEqual(dados["gerado_em"], "2026-12-22T10:00:00-03:00")
        self.assertLessEqual({"pos", "id", "ref", "nome", "loja", "loja_id", "selo_loja", "tema", "afiliado", "link",
                              "img", "preco", "preco_txt", "variantes", "base", "base_txt", "queda", "queda_txt",
                              "desconto", "desconto_txt", "ganho", "ganho_txt", "comissao_txt", "nota_txt", "vendas",
                              "vendedor_aprovado", "vendedor_txt", "triagem", "confianca", "hist", "visto",
                              "primeira", "nova", "novo_em", "novo_motivo"}, set(dados["itens"][0]))

    def test_cancelada_no_meio_nao_muda_nenhum_arquivo(self):
        api = Loja()
        self.volta(api)
        antes = {n: (self.pasta / n).read_bytes() for n in ARQUIVOS}

        def cancelar(q):
            if "shopOfferV2" in q:
                raise qt.Cancelada()
        api.ao_consultar = cancelar
        with self.assertRaises(qt.Cancelada):
            self.visitar(api, 10)
        self.assertEqual({n: (self.pasta / n).read_bytes() for n in ARQUIVOS}, antes)
        # não conta como falha, o tema continua o próximo e o gasto entra na conta seguinte
        self.assertEqual(self.espera(14)["tema"], "fone bluetooth")
        api.ao_consultar = None
        self.visitar(api, 14)
        self.assertEqual(sum(n for _, n in self.ler("ciclo.json")["gastos"]), 4 * 3 + 2)

    def test_10030_para_na_primeira_requisicao_e_pausa_15_30_60(self):
        api = Loja()
        self.volta(api)
        api.erro = "10030"
        minutos = 10
        for pausa in (15, 30, 60, 60):
            api.consultas.clear()
            r = self.visitar(api, minutos)
            self.assertEqual((r["estado"], r["requisicoes"], len(api.consultas), api.esperas),
                             ("limite", 1, 1, []))
            e = self.espera(minutos)
            self.assertEqual((e["motivo"], round(e["segundos"] / 60)), ("limite", pausa))
            minutos += pausa + 1
        self.assertEqual(len(self.lista()), 30)
        self.assertEqual(self.ler("ciclo.json")["temas"]["fone bluetooth"]["falhas"], 0)

    def test_durante_a_pausa_ninguem_consulta_nem_a_rajada_libera(self):
        api = Loja()
        api.erro = "10030"
        self.visitar(api)
        api.erro = None
        with mock.patch.object(qt, "_relogio", lambda a: a or INICIO + timedelta(minutes=1)):
            qt.pedir_rajada(self.pasta)
        self.assertEqual(self.espera(2)["motivo"], "limite")
        self.assertEqual(self.visitar(api, 2)["requisicoes"], 0)
        self.assertEqual(self.conferir(api, "1001", 2)["resultado"], "sem_resposta")
        self.assertEqual(len(api.consultas), 1)

    def test_429_respeita_o_retry_after(self):
        for cabecalho, minutos in (({"Retry-After": "7200"}, 120), ({"Retry-After": "10"}, 15), ({}, 15)):
            with self.subTest(cabecalho=cabecalho):
                (self.pasta / "ciclo.json").unlink(missing_ok=True)
                api = Loja()
                api.http_erro = 429, cabecalho
                r = self.visitar(api)
                self.assertEqual((r["estado"], r["erro"]["codigo"], r["requisicoes"]), ("limite", "HTTP 429", 1))
                self.assertEqual(round(self.espera()["segundos"] / 60), minutos)

    def test_acesso_recusado_pausa_uma_hora_e_a_rajada_limpa(self):
        for preparar in (lambda a: setattr(a, "erro", "10020"), lambda a: setattr(a, "http_erro", (401, {}))):
            (self.pasta / "ciclo.json").unlink(missing_ok=True)
            api = Loja()
            preparar(api)
            self.assertEqual(self.visitar(api)["estado"], "acesso")
            e = self.espera(1)
            self.assertEqual((e["motivo"], round(e["segundos"] / 60)), ("acesso", 59))
            with mock.patch.object(qt, "_relogio", lambda a: a or INICIO + timedelta(minutes=1)):
                qt.pedir_rajada(self.pasta, 2)
            self.assertEqual(self.espera(1), {"segundos": 0, "motivo": "rajada", "tema": "fone bluetooth"})

    def test_teto_do_cliente_corta_a_visita_no_meio(self):
        self.temas = ["fone bluetooth"]
        api = Loja(self.temas, 40)
        self.visitar(api)
        estado = self.ler("ciclo.json")
        estado["gastos"] = [[(INICIO + timedelta(minutes=1)).timestamp(), ciclo.TETO - ciclo.RESERVA]]
        (self.pasta / "ciclo.json").write_text(json.dumps(estado), encoding="utf-8")
        api.lojas_falham = True  # cada lote sem resposta gasta duas
        r = self.visitar(api, 2)
        self.assertLessEqual(r["requisicoes"], ciclo.RESERVA)
        self.assertEqual((r["estado"], r["total"]), ("parcial", 40))

    def test_arquivo_que_nao_grava_vira_falha_e_nao_perde_a_lista(self):
        api = Loja()
        self.volta(api)
        antes = self.lista()
        original = Path.replace

        def ocupado(origem, destino):
            if Path(destino).name == "snapshot_shopee.json":
                raise PermissionError(13, "em uso")
            return original(origem, destino)
        with mock.patch.object(Path, "replace", ocupado):
            r = self.visitar(api, 10)
        self.assertEqual((r["estado"], r["erro"]["codigo"]), ("falhou", "arquivo"))
        self.assertEqual(self.lista(), antes)
        self.assertFalse(list(self.pasta.glob(".tmp_*")))

    def test_erro_inesperado_vira_estado_e_conta_como_falha(self):
        with mock.patch.object(qt, "avaliar_ofertas", side_effect=KeyError("x")), self.assertLogs("qt_radar") as log:
            r = self.visitar(Loja())
        self.assertEqual((r["estado"], r["erro"]["codigo"]), ("falhou", "interno"))
        self.assertIn("KeyError", log.output[0])
        self.assertNotEqual(self.espera(1)["tema"], "fone bluetooth")


class Ritmo(Base):
    temas = None  # usa os temas de verdade: 6 buscados por ele e os 20 nichos

    def setUp(self):
        super().setUp()
        qt.registrar_busca(["controle ps5", "mouse gamer", "teclado gamer", "perfume", "geladeira", "micro-ondas"])
        self.todos = qt.temas_do_radar()

    def simular(self, falha, semente=1, horas=8, minimo=0.0):
        """Oito horas de relógio falso só com as decisões do ciclo. 4 requisições e 5 s por visita."""
        sorte, t0 = random.Random(semente), INICIO.timestamp()
        t, fim, estado = t0, t0 + horas * 3600, ciclo.carregar(None, t0)
        vistos, gastos, visitas, idades = {}, [], [], []
        while True:
            espera = ciclo.espera(estado, self.todos, t)
            proxima = t + espera["segundos"]
            while t < min(proxima, fim):
                if t - t0 > ciclo.VALIDADE:
                    idades.append([t - vistos.get(x, t0) for x in self.todos])
                t = min(proxima, t + 30)
            if t >= fim:
                break
            tema, _ = ciclo.escolher(estado, self.todos, t)
            self.assertEqual((tema, ciclo.bloqueio(estado, t)), (espera["tema"], ""))
            resultado, inicio = "falhou" if sorte.random() < falha else "ok", t
            t += 5
            visitas.append(t)
            gastos.append((t, 4))
            ciclo.anotar_visita(estado, tema, resultado, resultado == "ok", inicio, t, "dia")
            ciclo.anotar_gasto(estado, 4, t)
            if resultado == "ok":
                vistos[tema] = inicio
            estado = ciclo.carregar(json.loads(json.dumps(estado)), t)
        por_hora = max(sum(n for q, n in gastos if v - 3600 < q <= v) for v in visitas)
        seguidas = max(sum(v - 3600 < q <= v for q in visitas) for v in visitas)
        em_dia = sum(i <= ciclo.VALIDADE for linha in idades for i in linha) / max(1, sum(map(len, idades)))
        return por_hora, seguidas, max(map(max, idades)) / 60, em_dia

    def test_oito_horas_sem_falhas(self):
        self.assertEqual(len(self.todos), 26)
        por_hora, _, mais_velho, em_dia = self.simular(0)
        self.assertLessEqual(por_hora, 200)
        self.assertLessEqual(mais_velho, 65)
        self.assertEqual(em_dia, 1)

    def test_dez_por_cento_de_falhas_em_vinte_sementes(self):
        dias = [self.simular(0.1, s) for s in range(20)]
        self.assertLessEqual(max(d[0] for d in dias), 200)
        self.assertGreaterEqual(sum(d[3] for d in dias) / 20, 0.99)

    def test_tudo_falhando_reduz_o_passo(self):
        por_hora, visitas, _, _ = self.simular(1)
        self.assertLessEqual(visitas, 8)
        self.assertLessEqual(por_hora, 200)

    def test_oito_horas_com_o_motor_inteiro(self):
        """O mesmo, mas com cliente, fusão e arquivos de verdade; na última parte, tudo falha."""
        api = Loja(self.todos, 20)
        for tema in self.todos:  # 16 lojas por tema: 2 buscas e 2 lotes de lojas
            for k, n in enumerate(api.produtos[tema, 2]):
                n["shopId"] = str(700 + k % 16)
        t, pedidos, vistos, falhas = 0.0, [], {}, 0
        api.ao_consultar = lambda q: pedidos.append(t)
        while t < 480:
            espera = self.espera(t)
            t += espera["segundos"] / 60
            r = self.visitar(api, t)
            self.assertEqual((r["estado"], r["tema"], r["requisicoes"]), ("ok", espera["tema"], 4))
            vistos[r["tema"]] = t
            if t > 60:
                self.assertLessEqual(t - min(vistos.values()), 65)
            t += 5 / 60
        self.assertEqual(len(vistos), 26)
        self.assertLessEqual(max(sum(p <= q < p + 60 for q in pedidos) for p in pedidos), 200)
        cheia = self.lista()
        self.assertEqual(len(cheia), 26 * 20)
        api.falham, inicio = set(self.todos), t
        while t < inicio + 240:
            t += self.espera(t)["segundos"] / 60
            r = self.visitar(api, t)
            falhas += r["estado"] == "falhou"
            t += 5 / 60
        self.assertGreater(falhas, 10)
        self.assertEqual(set(self.lista()), set(cheia))
        self.assertEqual(self.ler("snapshot_shopee.json")["tentativa"]["estado"], "falhou")

    def test_primeira_volta_em_rajada_com_os_temas_dele_na_frente(self):
        api = Loja(self.todos, 3)
        t, ordem = 0.0, []
        for _ in self.todos:
            t += self.espera(t)["segundos"] / 60
            ordem.append(self.visitar(api, t)["tema"])
            t += 5 / 60
        self.assertEqual(ordem, self.todos)
        self.assertLess(t, 5)
        self.assertEqual(self.espera(t)["motivo"], "intervalo")
        self.assertAlmostEqual(self.espera(t)["segundos"], 115, delta=1)

    def test_tema_com_falha_volta_em_10_10_30_60(self):
        t0, estado = INICIO.timestamp(), ciclo.carregar(None, INICIO.timestamp())
        for minutos in (10, 10, 30, 60, 60):
            ciclo.anotar_visita(estado, "perfume", "falhou", False, t0, t0, "dia")
            self.assertEqual(estado["temas"]["perfume"]["repetir"] - t0, minutos * 60)
        for falhas, minutos in ((3, 4), (4, 8), (5, 16), (9, 16)):
            estado["falhas_seguidas"] = falhas
            self.assertEqual(ciclo.espera(estado, self.todos, t0)["segundos"], minutos * 60)

    def test_relogio_atrasado_nao_trava(self):
        api = Loja(self.todos, 3)
        for k in range(26):
            self.visitar(api, k / 10)
        e = self.espera(-60)
        self.assertLessEqual(e["segundos"], 120)
        self.assertEqual(self.visitar(api, -58)["estado"], "ok")
        self.assertLessEqual(self.espera(-58)["segundos"], 120)

    def test_depois_de_um_limite_os_atrasados_voltam_devagar(self):
        api = Loja(self.todos, 3)
        api.erro = "10030"
        self.visitar(api)
        api.erro = None
        self.visitar(api, 16)
        self.assertEqual(self.espera(16)["motivo"], "intervalo")

    def test_segundo_processo_ve_a_visita_do_primeiro(self):
        agora = datetime.now(qt.FUSO)
        with redirect_stdout(io.StringIO()):
            qt.visitar_proximo(Loja(self.todos, 3), self.args, self.pasta, agora)
        codigo = ("import sys, json, pathlib, datetime, qt_radar as q;"
                  "print(json.dumps(q.espera_do_ciclo(pathlib.Path(sys.argv[1]),"
                  "datetime.datetime.fromisoformat(sys.argv[2]))))")
        r = subprocess.run([sys.executable, "-B", "-c", codigo, str(self.pasta), agora.isoformat()], cwd=RAIZ,
                           capture_output=True, text=True, timeout=60, check=True)
        espera = json.loads(r.stdout)
        self.assertGreater(espera["segundos"], 0)
        self.assertEqual(espera["tema"], self.todos[1])


class Dias(Base):
    def test_virada_do_dia_grava_os_dois_sem_duplicar(self):
        self.temas = ["fone bluetooth"]
        api, meia_noite = Loja(self.temas), 14 * 60
        self.visitar(api, meia_noite - 1)
        self.visitar(api, meia_noite + 1)
        self.assertEqual(len(self.lista()), 10)
        self.assertEqual({tuple(d) for d in self.ler("minimas.json").values()}, {("2026-12-22", "2026-12-23")})
        self.assertEqual([d for d, _ in self.lista()["1001"]["hist"]], ["2026-12-22", "2026-12-23"])

    def test_sete_dias_de_ciclo_e_queda_real_dao_o_selo(self):
        self.temas = ["fone bluetooth"]
        api = Loja(self.temas)
        for dia in range(7):
            self.visitar(api, dia * 1440)
        self.assertEqual({i["confianca"]["nivel"] for i in self.lista().values()}, {"provavel"})
        api.precos({"1005": "80.00"})
        self.visitar(api, 7 * 1440)
        primeiro = min(self.lista().values(), key=lambda i: i["pos"])
        self.assertEqual((primeiro["id"], primeiro["confianca"]["nivel"], primeiro["triagem"], primeiro["novo_motivo"]),
                         ("1005", "verificada", "Priorizar", "preco"))


class Historico(Base):
    HOJE = date(2026, 12, 22)

    def test_erro_de_leitura_nao_move_e_tenta_tres_vezes(self):
        caminho = self.pasta / "minimas.json"
        caminho.write_text('{"a": {"2026-12-20": 100}}', encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "em uso")) as leitura, \
                self.assertRaises(qt.Parar):
            qt.ler_historico(caminho, self.HOJE)
        self.assertEqual(leitura.call_count, 3)
        self.assertEqual([p.name for p in self.pasta.iterdir()], ["minimas.json"])
        lido = Path.read_text
        falhas = [PermissionError(13, "em uso"), PermissionError(13, "em uso")]

        def instavel(caminho, *a, **k):
            if falhas:
                raise falhas.pop()
            return lido(caminho, *a, **k)
        with mock.patch.object(Path, "read_text", instavel):
            self.assertEqual(qt.ler_historico(caminho, self.HOJE), {"a": {"2026-12-20": 100}})

    def test_snapshot_e_preferencias_resistem_a_leitura_ocupada(self):
        api = Loja()
        self.volta(api)
        qt.gravar_prefs(temas_ml=["tv"])
        antes = (self.pasta / "snapshot_shopee.json").read_bytes()
        with mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "em uso")):
            self.assertIsNone(qt.ler_snapshot(self.pasta / "snapshot_shopee.json"))
            self.assertEqual(self.visitar(api, 10)["erro"]["codigo"], "arquivo")
            qt.gravar_prefs(outra=1)
        self.assertEqual((self.pasta / "snapshot_shopee.json").read_bytes(), antes)
        self.assertEqual(qt.ler_prefs(), {"temas_ml": ["tv"]})

    def test_gravar_insiste_em_permissao_negada(self):
        original, falhas = Path.replace, [1, 1, 1, 1]

        def ocupado(origem, destino):
            if falhas:
                falhas.pop()
                raise PermissionError(13, "em uso")
            return original(origem, destino)
        with mock.patch.object(Path, "replace", ocupado):
            qt.gravar(self.pasta / "x.json", "1")
        self.assertEqual((self.pasta / "x.json").read_text(), "1")

    def test_copia_no_perfil_junta_com_a_da_pasta_pelo_menor_valor(self):
        copia = self.appdata / "QT Radar" / "minimas_shopee.json"
        copia.parent.mkdir(parents=True)
        copia.write_text(json.dumps({"k": {"2026-12-20": 90, "2026-12-19": 70}}), encoding="utf-8")
        (self.pasta / "minimas.json").write_text(json.dumps({"k": {"2026-12-20": 80}, "z": {"2026-12-21": 5}}),
                                                 encoding="utf-8")
        self.visitar(Loja())
        for hist in (self.ler("minimas.json"), json.loads(copia.read_text(encoding="utf-8"))):
            self.assertEqual((hist["k"], hist["z"]),
                             ({"2026-12-20": 80, "2026-12-19": 70}, {"2026-12-21": 5}))
            self.assertEqual(len(hist), 12)

    def test_copia_que_nao_abriu_nao_e_trocada_por_uma_menor(self):
        copia = self.appdata / "QT Radar" / "minimas_shopee.json"
        copia.parent.mkdir(parents=True)
        conteudo = json.dumps({"k": {"2026-12-20": 90}})
        copia.write_text(conteudo, encoding="utf-8")
        lido = Path.read_text

        def ocupada(caminho, *a, **k):
            if caminho == copia:
                raise PermissionError(13, "em uso")
            return lido(caminho, *a, **k)
        with mock.patch.object(Path, "read_text", ocupada):
            self.assertEqual(self.visitar(Loja())["estado"], "ok")
        self.assertEqual(copia.read_text(encoding="utf-8"), conteudo)

    def vizinha(self, conteudo):
        arquivo = self.raiz / "QT_Radar_2.5" / "Resultados_QT" / "Shopee" / "minimas.json"
        arquivo.parent.mkdir(parents=True)
        arquivo.write_text(conteudo, encoding="utf-8")
        return arquivo

    def test_pasta_nova_importa_o_historico_da_vizinha_uma_vez(self):
        arquivo = self.vizinha(json.dumps({"shopee24:701001:1001": {"2026-12-20": 9000, "2026-12-21": 9100}}))
        antes = arquivo.read_bytes()
        api = Loja()
        self.visitar(api)
        esperado = {"2026-12-20": 9000, "2026-12-21": 9100, "2026-12-22": 10000}
        self.assertEqual(self.ler("minimas.json")["shopee24:701001:1001"], esperado)
        self.assertEqual(self.lista()["1001"]["hist"], [list(d) for d in sorted(esperado.items())])
        self.assertEqual(arquivo.read_bytes(), antes)
        arquivo.write_text(json.dumps({"outro": {"2026-12-20": 1}}), encoding="utf-8")
        self.visitar(api, 2)
        self.assertNotIn("outro", self.ler("minimas.json"))

    def test_vizinha_corrompida_nao_e_tocada(self):
        arquivo = self.vizinha("{")
        self.assertEqual(self.visitar(Loja())["estado"], "ok")
        self.assertEqual([p.name for p in arquivo.parent.iterdir()], ["minimas.json"])

    def test_demonstracao_nao_usa_copia_nem_vizinha_nem_radar(self):
        self.vizinha(json.dumps({"k": {"2026-12-20": 90}}))
        args = qt.ler_argumentos(["--demo", "--saida", str(self.saida)])
        with redirect_stdout(io.StringIO()):
            qt.rodada(qt.criar_api(args), args)
        self.assertFalse(self.appdata.exists())
        self.assertFalse(list(self.saida.rglob("minimas.json")) + list(self.saida.rglob("snapshot_shopee.json"))
                         + list(self.saida.rglob("ciclo.json")))


class FormatosAntigos(Base):
    def test_arquivos_da_2_5_abrem_sem_perder_dia(self):
        # Formas gravadas pela 2.5.0 (ofertas_hoje, sem loja aprovada) e pela 2.5.1 (snapshot sem visto).
        dias = {"2026-12-20": 9900, "2026-12-21": 9800}
        (self.pasta / "minimas.json").write_text(json.dumps({"shopee24:701001:1001": dias}), encoding="utf-8")
        item = {"pos": 0, "id": "77", "nome": "Fone bluetooth antigo", "loja": "L", "ref": "shopee24:5:77",
                "loja_id": "5", "afiliado": True, "origem_manual": False, "manual_em": None, "base": None,
                "selo_loja": "", "vendedor_aprovado": True, "vendedor_txt": "Vendedor 4,9 ★",
                "link": "https://s.shopee.com.br/a", "img": "", "preco": 9000, "preco_txt": "R$ 90,00",
                "variantes": False, "base_txt": "", "queda": None, "queda_txt": "", "desconto": None,
                "desconto_txt": "", "ganho": 100, "ganho_txt": "R$ 1,00", "comissao_txt": "3%", "nota_txt": "4,8",
                "vendas": 900, "triagem": "Sem base", "tema": "fone bluetooth", "nova": True, "hist": [],
                "confianca": {"nivel": "provavel", "pontos": 50, "motivos": ["x"]}}
        gerado = INICIO - timedelta(minutes=30)
        (self.pasta / "snapshot_shopee.json").write_text(json.dumps({
            "versao": "2.5.1", "plataforma": "Shopee", "temas": ["fone bluetooth"], "estado": "ok",
            "tentativa": {"quando": gerado.isoformat(), "hora": "09:30:00", "estado": "ok", "erro": None},
            "gerado_em": gerado.isoformat(), "hora": "x", "novas": 1, "descartadas": 0, "total": 1,
            "itens": [item, {"id": "78"}, "lixo"], "motivos": []}), encoding="utf-8")
        antigo = {k: v for k, v in item.items() if not k.startswith("vendedor")}
        (self.pasta / "ofertas_hoje.json").write_text(json.dumps({"data": datetime.now(qt.FUSO).date().isoformat(), "itens": {
            "shopee24:5:77": dict(antigo, atual=True, visto=datetime.now(qt.FUSO).isoformat(timespec="seconds"),
                                  primeira="2026-12-22T09:00-03:00")}}), encoding="utf-8")
        api = Loja()
        self.assertEqual(self.visitar(api)["estado"], "ok")
        velho = self.lista()["77"]
        self.assertEqual((velho["visto"], velho["nova"], velho["novo_em"], velho["novo_motivo"]),
                         (gerado.isoformat(), False, "", ""))
        self.assertEqual(len(self.lista()), 11)
        self.assertEqual(self.ler("minimas.json")["shopee24:701001:1001"], {**dias, "2026-12-22": 10000})
        self.buscar(api, "smartwatch")
        painel = self.ler("ofertas_hoje.json")["itens"]
        self.assertTrue(painel["shopee24:5:77"]["atual"] and painel["shopee24:5:77"]["link"])

    def test_estado_do_ciclo_estragado_recomeca_sem_erro(self):
        for conteudo in ("", "[]", '{"temas": 3, "gastos": [[1], "x"], "limite": {"desde": "a"}, "vistos": {"1": [1]}}'):
            (self.pasta / "ciclo.json").write_text(conteudo, encoding="utf-8")
            self.assertEqual(self.espera()["segundos"], 0)
            self.assertEqual(self.visitar(Loja())["estado"], "ok")

    def test_preferencias_da_2_5(self):
        with mock.patch.object(qt, "temas_do_radar", RADAR_DE_VERDADE):
            qt.gravar_prefs(temas_shopee=["controle ps5", "mouse gamer"], temas_ml=["tv"])
            self.assertEqual(qt.temas_do_radar(), ["controle ps5", "mouse gamer", *qt.SHOPEE_TEMAS])


RADAR_DE_VERDADE = qt.temas_do_radar


class Temas(Base):
    temas = None

    def test_a_ultima_busca_nao_prende_o_radar(self):
        self.assertEqual(qt.temas_do_radar(), list(qt.SHOPEE_TEMAS))
        qt.registrar_busca(["Controle PS5", "mouse gamer", "SSD"])
        self.assertEqual(len(qt.temas_do_radar()), 22)
        self.assertEqual(qt.temas_do_radar()[:3], ["Controle PS5", "mouse gamer", "SSD"])
        qt.registrar_busca(["perfume", "controle ps5", "a", "b", "c"])
        prefs = qt.ler_prefs()
        self.assertEqual(prefs["temas_shopee"], ["perfume", "controle ps5", "a", "b", "c"])
        self.assertEqual(prefs["temas_recentes"], ["perfume", "controle ps5", "a", "b", "c", "mouse gamer"])
        self.assertEqual(len(qt.temas_do_radar()), 26)

    def test_agendada_usa_os_temas_do_radar_e_sai_em_paz_se_a_janela_estiver_ocupada(self):
        qt.registrar_busca(["controle ps5"])
        argv = ["--auto", "--loja", "shopee", "--historico", "--saida", str(self.saida)]
        with mock.patch.object(qt, "rodada_automatica") as rodada, mock.patch.object(qt, "esconder_janela"):
            qt.executar(argv)
        self.assertEqual(rodada.call_args.args[0].tema, ["controle ps5", *qt.SHOPEE_TEMAS])
        ocupada = mock.Mock(side_effect=qt.rotina.JaEmExecucao("ocupado"))
        with mock.patch.object(qt.rotina, "trava", ocupada), mock.patch.object(qt, "esconder_janela"), \
                mock.patch.object(qt, "rodada_automatica", side_effect=AssertionError), \
                mock.patch.object(qt.rotina, "configurar_log"), \
                self.assertLogs("qt_radar", "INFO") as log, redirect_stdout(io.StringIO()):
            self.assertEqual(qt.principal(argv), 0)
        self.assertEqual(ocupada.call_args.kwargs["espera"], 30)
        self.assertIn("dispensada", " ".join(log.output))


class Conferencia(Base):
    def test_igual_mudou_e_saiu(self):
        api = Loja()
        self.volta(api)
        api.consultas.clear()
        r = self.conferir(api, "1001", 20)
        self.assertEqual((r["resultado"], r["preco_antes"], r["preco"], r["motivo"]), ("igual", 10000, 10000, ""))
        self.assertEqual((r["item"]["visto"][11:16], r["item"]["tema"]), ("10:20", "fone bluetooth"))
        self.assertEqual(r["item"], self.lista()["1001"])
        self.assertEqual(len(api.consultas), 2)  # o item e a loja dele
        self.assertIn("itemId:1001,shopId:701001", api.consultas[0])
        api.precos({"1001": "70.00"})
        r = self.conferir(api, "1001", 21)
        self.assertEqual((r["resultado"], r["preco_antes"], r["preco"]), ("mudou", 10000, 7000))
        self.assertEqual((self.lista()["1001"]["preco"], self.lista()["1001"]["novo_motivo"]), (7000, "preco"))
        api.precos({"1001": "20.00"})
        r = self.conferir(api, "1001", 22)
        self.assertEqual((r["resultado"], r["item"], r["motivo"]), ("saiu", None, "Abaixo do piso"))
        self.assertNotIn("1001", self.lista())
        api.produtos["fone bluetooth", 2].pop(1)
        self.assertEqual(self.conferir(api, "1002", 23)["resultado"], "saiu")
        self.assertEqual(len(self.lista()), 28)
        dados = self.ler("snapshot_shopee.json")  # conferir não é visita: a hora da lista não muda
        self.assertEqual((dados["total"], dados["tentativa"]["hora"]), (28, "10:04:00"))

    def test_loja_oficial_gasta_uma_so_e_o_clique_nao_atrasa_o_ciclo(self):
        api = Loja()
        for n in api.produtos["fone bluetooth", 2]:
            n["shopType"] = [1]
        self.volta(api)
        antes = self.espera(5)
        api.consultas.clear()
        self.assertEqual(self.conferir(api, "1001", 5)["resultado"], "igual")
        self.assertEqual(len(api.consultas), 1)
        depois = self.espera(5)
        self.assertEqual((depois["tema"], depois["motivo"]), (antes["tema"], antes["motivo"]))
        self.assertAlmostEqual(depois["segundos"], antes["segundos"], delta=1)

    def test_sem_loja_no_pedido_quando_a_conta_nao_aceita(self):
        api = Loja()
        self.volta(api)
        api.aceita_loja_no_item = False
        api.consultas.clear()
        self.assertEqual(self.conferir(api, "1001", 5)["resultado"], "igual")
        self.assertEqual([("shopId:701001" in q) for q in api.consultas if "itemId:" in q.split("{")[1]], [True, False])

    def test_sem_resposta_nao_muda_o_snapshot(self):
        api = Loja()
        self.volta(api)
        antes = (self.pasta / "snapshot_shopee.json").read_bytes()
        for preparar in ({"erro": "10000"}, {"erro": "10030"}, {"http_erro": (500, {})}, {"http_erro": (401, {})}):
            with self.subTest(preparar=preparar), mock.patch.multiple(api, **preparar):
                r = self.conferir(api, "1001", 5)
                self.assertEqual((r["resultado"], r["item"], r["preco_antes"]), ("sem_resposta", None, 10000))
                self.assertTrue(r["motivo"])
        self.assertEqual((self.pasta / "snapshot_shopee.json").read_bytes(), antes)
        self.assertEqual(self.espera(5)["motivo"], "limite")  # o 10030 do clique vale para o ciclo

    def test_resposta_com_outro_item_nao_tira_o_da_lista(self):
        api = Loja()
        self.volta(api)
        outro = no(9999, "fone bluetooth")
        with mock.patch.object(api, "_ok", lambda d: io.BytesIO(json.dumps(
                {"data": {"productOfferV2": {"nodes": [outro]}}}).encode())):
            self.assertEqual(self.conferir(api, "1001", 5)["resultado"], "sem_resposta")
        self.assertIn("1001", self.lista())

    def test_passa_do_teto_mas_entra_na_conta(self):
        api = Loja()
        self.volta(api)
        estado = self.ler("ciclo.json")
        estado["gastos"] = [[INICIO.timestamp(), 200]]
        (self.pasta / "ciclo.json").write_text(json.dumps(estado), encoding="utf-8")
        self.assertEqual(self.espera(5)["motivo"], "orcamento")
        self.assertEqual(self.visitar(api, 5)["requisicoes"], 0)
        self.assertEqual(self.conferir(api, "1001", 5)["resultado"], "igual")
        self.assertEqual(sum(n for _, n in self.ler("ciclo.json")["gastos"]), 202)

    def test_item_fora_da_lista_responde_sem_entrar_nela(self):
        api = Loja()
        self.visitar(api)
        r = self.conferir(api, "2001", 1)
        self.assertEqual((r["resultado"], r["preco_antes"], r["preco"]), ("mudou", None, 10000))
        self.assertNotIn("2001", self.lista())
        self.assertEqual(self.conferir(api, "abc", 1)["resultado"], "sem_resposta")


class Consumo(Base):
    def test_busca_manual_soma_no_ciclo_ate_quando_e_cancelada(self):
        api = Loja()
        self.buscar(api, "smartwatch")
        self.assertEqual(sum(n for _, n in self.ler("ciclo.json")["gastos"]), len(api.consultas))
        self.assertEqual(api.requisicoes, len(api.consultas))
        antes = (self.pasta / "ciclo.json").read_bytes()

        def cancelar(q):
            if "shopOfferV2" in q:
                raise qt.Cancelada()
        api.ao_consultar = cancelar
        with self.assertRaises(qt.Cancelada):
            self.buscar(api, "smartwatch")
        self.assertEqual((self.pasta / "ciclo.json").read_bytes(), antes)
        estado = qt._ler_ciclo(self.pasta, datetime.now(qt.FUSO).timestamp())
        self.assertEqual(sum(n for _, n in estado["gastos"]), len(api.consultas))

    def test_gasto_sem_registro_e_o_mesmo_com_outro_nome_da_pasta(self):
        atalho = self.raiz / "atalho"
        try:
            atalho.symlink_to(self.pasta, target_is_directory=True)
        except OSError:
            self.skipTest("sem permissão para criar atalho de pasta")
        t = datetime.now(qt.FUSO).timestamp()
        qt._lembrar_gasto(atalho, 7, t)
        self.assertEqual([n for _, n in qt._ler_ciclo(self.pasta, t)["gastos"]], [7])
        qt._gravar_ciclo(self.pasta, qt._ler_ciclo(self.pasta, t))
        self.assertEqual([n for _, n in qt._ler_ciclo(atalho, t)["gastos"]], [7])

    def test_busca_comum_continua_insistindo(self):
        api = Loja()
        api.erro = "10030"
        self.buscar(api, "smartwatch")
        self.assertEqual((len(api.consultas), api.esperas), (4, [15, 30, 45]))
        self.assertTrue(api.insistir)
        self.assertEqual(qt.espera_do_ciclo(self.pasta)["motivo"], "limite")


class Ordem(unittest.TestCase):
    def item(self, i, loja, tema, pontos, **k):
        return {"id": str(i), "loja_id": loja, "tema": tema, "triagem": "Sem base", "queda": None, "desconto": None,
                "nota_txt": "4,8", "vendas": 900, "comissao_txt": "3%", "preco": 100,
                "confianca": {"nivel": "provavel", "pontos": pontos}, **k}

    def test_uma_por_loja_e_duas_por_tema_nos_dois_primeiros_blocos(self):
        itens = [self.item(k, f"L{k % 3}" if k < 9 else f"L{k}", "teclado" if k < 12 else f"t{k}", 90 - k)
                 for k in range(24)]
        saida = ciclo.variar(itens, lambda i: False)
        for bloco in (saida[:6], saida[6:12]):
            lojas, temas = [i["loja_id"] for i in bloco], [i["tema"] for i in bloco]
            self.assertEqual(len(set(lojas)), 6)
            self.assertLessEqual(max(map(temas.count, temas)), 2)
        self.assertEqual(sorted(i["id"] for i in saida), sorted(i["id"] for i in itens))
        self.assertEqual(saida[0]["id"], "0")

    def test_priorizar_e_isento_e_sem_opcao_nao_fica_buraco(self):
        itens = [self.item(k, "L", "t", 90 - k, triagem="Priorizar" if k < 4 else "Sem base") for k in range(9)]
        saida = ciclo.variar(itens, lambda i: i["triagem"] == "Priorizar")
        self.assertEqual([i["id"] for i in saida], [str(k) for k in range(9)])

    def test_novo_so_desempata(self):
        args = qt.ler_argumentos([])
        a, b = self.item(1, "A", "t", 60, vendas=9000), self.item(2, "B", "t", 60, nova=True)
        c = self.item(3, "C", "t", 61)
        self.assertEqual([i["id"] for i in sorted((a, b, c), key=lambda i: qt._chave_do_item(i, args))],
                         ["3", "2", "1"])

    def test_ciclo_nao_depende_do_motor(self):
        fonte = (RAIZ / "ciclo.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"^(?:from|import) (\w+)", fonte, re.M)), {"collections", "datetime", "math"})


class AcumuladoDoDia(unittest.TestCase):
    def test_so_marca_ausente_o_que_foi_procurado(self):
        agora = datetime(2026, 12, 22, 12, 0, tzinfo=qt.FUSO)

        def item(i, tema, ref=None):
            return {"id": i, "ref": ref or f"shopee24:1:{i}", "pos": 0, "preco": 100, "tema": tema, "link": "x",
                    "confianca": {"nivel": "provavel"}}
        with tempfile.TemporaryDirectory() as d:
            arquivo = Path(d) / "hoje.json"
            qt.acumular_do_dia(arquivo, [item("1", "a"), item("2", "b"), item("3", "b"), item("4", "b")], agora,
                               temas=["a", "b"])
            itens, novas = qt.acumular_do_dia(
                arquivo, [item("5", "a"), item("4", "a", "shopee:4")], agora + timedelta(minutes=5),
                temas=["A"], reprovados={"3"})
        por_id = {i["id"]: i for i in itens}
        self.assertEqual(len(itens), 5)
        self.assertEqual({i: (x["atual"], bool(x["link"])) for i, x in por_id.items()},
                         {"1": (False, False), "2": (True, True), "3": (False, False), "4": (True, True),
                          "5": (True, True)})
        self.assertEqual((novas, por_id["5"]["nova"], por_id["4"]["nova"]), (1, True, False))


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        unittest.main()
