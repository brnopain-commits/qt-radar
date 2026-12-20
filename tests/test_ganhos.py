"""Testes do módulo ganhos (relatório de vendas da Shopee). Sem rede.

Rodar: python3 -m unittest tests.test_ganhos -v
"""
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from decimal import Decimal
import io
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ganhos as g  # noqa: E402

AGORA = datetime(2026, 12, 20, 10, 0, 0, tzinfo=g.FUSO)
AGORA_TS = int(AGORA.timestamp())


# Classes com os mesmos nomes do cliente do radar (o módulo reconhece pelo nome).
class SemDados(Exception):
    pass


class ErroCampos(SemDados):
    pass


class ErroInterno(ErroCampos):
    pass


class Parar(Exception):
    pass


class Interromper(Exception):
    pass


def node(conv, ts, pedido, itens, status="PENDING", utm="whatsapp----"):
    return {"purchaseTime": ts, "conversionId": conv, "utmContent": utm, "totalCommission": "0",
            "orders": [{"orderId": pedido, "orderStatus": status, "items": itens}]}


def item(item_id, nome, preco, comissao, qtd=1, status=None, modelo=None):
    x = {"itemId": item_id, "itemName": nome, "itemPrice": preco, "qty": qtd,
         "itemTotalCommission": comissao, "modelId": modelo or item_id * 10}
    if status:
        x["displayItemStatus"] = status
    return x


class ApiFalsa:
    """Responde em sequência; cada resposta pode ser dict (data) ou exceção."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.consultas = []

    def __call__(self, query):
        self.consultas.append(query)
        r = self.respostas.pop(0) if self.respostas else {"conversionReport": {"nodes": [], "pageInfo": {}}}
        if isinstance(r, Exception):
            raise r
        return r


def pagina(nodes, proximo=None):
    return {"conversionReport": {"nodes": nodes, "pageInfo": {"hasNextPage": bool(proximo),
                                                               "scrollId": proximo or ""}}}


def argumento(query, nome):
    m = re.search(nome + r':("[^"]*"|\d+)', query)
    return json.loads(m.group(1)) if m else None


class Paginacao(unittest.TestCase):
    def consultar(self, api, **k):
        self.esperas = []
        return g.consultar_conversoes(api, AGORA - timedelta(days=7), AGORA, agora=AGORA,
                                      dormir=self.esperas.append, **k)

    def test_segue_scrollid_ate_o_fim(self):
        api = ApiFalsa(pagina([node(1, AGORA_TS - 100, "P1", [item(11, "A", "10", "1")])], "abc"),
                       pagina([node(2, AGORA_TS - 90, "P2", [item(12, "B", "10", "2")])], "def"),
                       pagina([node(3, AGORA_TS - 80, "P3", [item(13, "C", "10", "3")])]))
        conv = self.consultar(api, limite=1)
        self.assertEqual([x["pedido"] for x in conv], ["P1", "P2", "P3"])
        self.assertIsNone(argumento(api.consultas[0], "scrollId"))
        self.assertEqual(argumento(api.consultas[1], "scrollId"), "abc")
        self.assertEqual(argumento(api.consultas[2], "scrollId"), "def")
        self.assertEqual(argumento(api.consultas[0], "limit"), 1)
        self.assertEqual(self.esperas, [])           # páginas seguidas: o scrollId vale 30 s
        self.assertFalse(conv.parcial)
        self.assertIsNone(conv.falha)
        self.assertEqual(conv.paginas, 3)

    def test_para_em_max_paginas_e_avisa(self):
        api = ApiFalsa(*[pagina([node(i, AGORA_TS - i, f"P{i}", [item(i, "X", "10", "1")])], f"s{i}")
                         for i in range(1, 10)])
        conv = self.consultar(api, max_paginas=3)
        self.assertEqual(len(api.consultas), 3)
        self.assertEqual(len(conv), 3)
        self.assertTrue(conv.parcial)
        self.assertTrue(any("3 páginas" in a for a in conv.avisos))

    def test_proxima_pagina_sem_cursor(self):
        api = ApiFalsa({"conversionReport": {"nodes": [], "pageInfo": {"hasNextPage": True}}})
        conv = self.consultar(api)
        self.assertEqual(len(api.consultas), 1)
        self.assertTrue(conv.parcial)
        self.assertTrue(conv.avisos)

    def test_limite_por_pagina_respeita_500(self):
        api = ApiFalsa(pagina([]))
        self.consultar(api, limite=5000)
        self.assertEqual(argumento(api.consultas[0], "limit"), 500)

    def test_sem_duplicar_itens_repetidos(self):
        n = node(1, AGORA_TS - 100, "P1", [item(11, "A", "10", "1")])
        api = ApiFalsa(pagina([n], "x"), pagina([n]))
        self.assertEqual(len(self.consultar(api)), 1)

    def test_variacoes_do_mesmo_produto_nao_sao_duplicatas(self):
        n = node(1, AGORA_TS - 100, "P1", [item(11, "A", "10", "1", modelo=1),
                                           item(11, "A", "10", "1", modelo=2)])
        self.assertEqual(len(self.consultar(ApiFalsa(pagina([n])))), 2)


class Janelas(unittest.TestCase):
    def test_trinta_dias_numa_janela_so(self):
        api, esperas = ApiFalsa(pagina([])), []
        g.consultar_conversoes(api, AGORA - timedelta(days=30), AGORA, agora=AGORA, dormir=esperas.append)
        self.assertEqual(len(api.consultas), 1)
        self.assertEqual(esperas, [])

    def test_divide_em_janelas_sem_sobrepor_e_espera_31s(self):
        api, esperas = ApiFalsa(pagina([]), pagina([]), pagina([])), []
        inicio = AGORA - timedelta(days=80)
        conv = g.consultar_conversoes(api, inicio, AGORA, agora=AGORA, dormir=esperas.append)
        faixas = [(argumento(q, "purchaseTimeStart"), argumento(q, "purchaseTimeEnd")) for q in api.consultas]
        self.assertEqual(len(faixas), 3)
        self.assertEqual(faixas[0][0], int(inicio.timestamp()))
        self.assertEqual(faixas[-1][1], AGORA_TS)
        for (a1, b1), (a2, _) in zip(faixas, faixas[1:]):
            self.assertEqual(a2, b1 + 1)           # contíguas e sem sobreposição
        for a, b in faixas:
            self.assertLessEqual(b - a, g.JANELA_DIAS * 86400)
        self.assertEqual(esperas, [31, 31])        # consulta nova sem scrollId: > 30 s
        self.assertIsNone(conv.falha)

    def test_recua_no_maximo_3_meses_e_avisa(self):
        api = ApiFalsa()
        conv = g.consultar_conversoes(api, AGORA - timedelta(days=200), AGORA + timedelta(days=5),
                                      agora=AGORA, dormir=lambda s: None)
        inicio = min(argumento(q, "purchaseTimeStart") for q in api.consultas)
        fim = max(argumento(q, "purchaseTimeEnd") for q in api.consultas)
        self.assertEqual(inicio, AGORA_TS - g.HISTORICO_DIAS * 86400)
        self.assertEqual(fim, AGORA_TS)            # não pede o futuro
        self.assertTrue(any("3 meses" in a for a in conv.avisos))

    def test_datas_simples_viram_dia_inteiro(self):
        api = ApiFalsa(pagina([]))
        g.consultar_conversoes(api, date(2026, 12, 1), date(2026, 12, 1), agora=AGORA, dormir=lambda s: None)
        a, b = argumento(api.consultas[0], "purchaseTimeStart"), argumento(api.consultas[0], "purchaseTimeEnd")
        self.assertEqual(datetime.fromtimestamp(a, g.FUSO).isoformat(), "2026-12-01T00:00:00-03:00")
        self.assertEqual(datetime.fromtimestamp(b, g.FUSO).isoformat(), "2026-12-01T23:59:59-03:00")

    def test_periodo_invalido_ou_futuro(self):
        api = ApiFalsa()
        self.assertTrue(g.consultar_conversoes(api, "ontem", AGORA, agora=AGORA).falha)
        self.assertTrue(g.consultar_conversoes(api, AGORA + timedelta(days=1), AGORA + timedelta(days=2),
                                               agora=AGORA).falha)
        self.assertEqual(api.consultas, [])

    def test_funcao_janelas(self):
        self.assertEqual(g.janelas(0, 10, 1), [(0, 10)])
        self.assertEqual(g.janelas(0, 86400 * 2 + 5, 1), [(0, 86400), (86401, 172801), (172802, 172805)])


class Normalizacao(unittest.TestCase):
    def test_campos_e_numeros_em_texto(self):
        ts = 1795574682
        nodes = [node("249273882809381", str(ts), "2611257Y2AYUJP",
                      [item("58203926630", "  Kit\nCasa  ", "95.9", "16.3989", qtd="2", status="PENDING")],
                      utm="vestidozara-trafego---")]
        x = g.normalizar(nodes)[0]
        self.assertEqual(x["pedido"], "2611257Y2AYUJP")
        self.assertEqual(x["data"], datetime.fromtimestamp(ts, g.FUSO).isoformat())
        self.assertTrue(x["data"].endswith("-03:00"))
        self.assertEqual(x["status"], g.PENDENTE)
        self.assertEqual(x["item_id"], "58203926630")
        self.assertEqual(x["nome"], "Kit Casa")
        self.assertEqual(x["preco_centavos"], 9590)
        self.assertEqual(x["comissao_centavos"], 1640)
        self.assertEqual(x["qtd"], 2)
        self.assertEqual(x["sub_id"], "vestidozara-trafego")
        self.assertEqual(x["conversao"], "249273882809381")
        for chave in ("pedido", "data", "status", "item_id", "nome", "preco_centavos",
                      "comissao_centavos", "sub_id"):
            self.assertIn(chave, x)

    def test_centavos(self):
        casos = {"16.3989": 1640, "0.005": 1, "0.004": 0, "95.9": 9590, "12,5": 1250,
                 "1.234,56": 123456, "1,234.56": 123456, "R$ 9,90": 990, 7: 700,
                 Decimal("3.105"): 311, "-2.50": -250, "": None, "abc": None, None: None,
                 True: None, "NaN": None, "1e3": None}
        for entrada, esperado in casos.items():
            self.assertEqual(g.centavos(entrada), esperado, entrada)

    def test_nulos_nao_quebram(self):
        nodes = [{"purchaseTime": None, "conversionId": None, "utmContent": None,
                  "orders": [{"orderId": None, "orderStatus": None,
                              "items": [{"itemId": None, "itemName": None, "itemPrice": None,
                                         "qty": None, "itemTotalCommission": None}]}]},
                 None, "lixo", {"orders": None}]
        linhas = g.normalizar(nodes)
        self.assertEqual(len(linhas), 1)
        x = linhas[0]
        self.assertEqual((x["pedido"], x["data"], x["item_id"], x["sub_id"]), ("", "", "", ""))
        self.assertEqual(x["nome"], "Produto sem nome")
        self.assertIsNone(x["preco_centavos"])
        self.assertEqual(x["comissao_centavos"], 0)
        self.assertEqual(x["qtd"], 1)
        self.assertEqual(x["status"], g.PENDENTE)
        self.assertEqual(x["status_original"], "")
        self.assertEqual(g.normalizar(None), [])

    def test_situacao_do_item_tem_prioridade(self):
        casos = [((None, "COMPLETED"), g.CONCLUIDO), (("CANCELLED", "COMPLETED"), g.CANCELADO),
                 (("PENDING", "COMPLETED"), g.PENDENTE), ((None, "UNPAID"), g.NAO_PAGO),
                 (("FRAUD", "PENDING"), g.CANCELADO), (("invalid", None), g.CANCELADO),
                 (("completed", None), g.CONCLUIDO), ((None, None), g.PENDENTE),
                 (("", "CANCELLED"), g.CANCELADO)]
        for (item_st, pedido_st), esperado in casos:
            self.assertEqual(g.status_normalizado(item_st, pedido_st)[0], esperado, (item_st, pedido_st))

    def test_subid(self):
        casos = {"whatsapp----": "whatsapp", "----": "", "": "", None: "", "a--b--": "a--b",
                 "oferta-inteligente-segmento-achadinhos-": "oferta-inteligente-segmento-achadinhos"}
        for entrada, esperado in casos.items():
            self.assertEqual(g._sub_id(entrada), esperado, entrada)

    def test_conversao_sem_itens_guarda_o_total(self):
        n = {"purchaseTime": AGORA_TS, "conversionId": 5, "totalCommission": "4.20",
             "orders": [{"orderId": "P9", "orderStatus": "COMPLETED", "items": []}]}
        x = g.normalizar([n])[0]
        self.assertEqual((x["comissao_centavos"], x["status"], x["pedido"]), (420, g.CONCLUIDO, "P9"))


def linha(pedido, nome, comissao, status=g.PENDENTE, item_id=None, qtd=1, sub="", original="PENDING"):
    return {"pedido": pedido, "data": "", "status": status, "status_original": original,
            "item_id": item_id or str(abs(hash(nome)) % 10 ** 9 + 1), "nome": nome,
            "preco_centavos": None, "comissao_centavos": comissao, "qtd": qtd, "sub_id": sub,
            "conversao": ""}


class Resumo(unittest.TestCase):
    def test_soma_top5_e_milhar(self):
        conv = [linha("P1", "Notebook", 123456, g.CONCLUIDO, "1", original="COMPLETED"),
                linha("P2", "Notebook", 100000, g.PENDENTE, "1"),
                linha("P3", "Fone", 500, g.PENDENTE, "2", qtd=3),
                linha("P3", "Capa", 250, g.PENDENTE, "3"),
                linha("P4", "TV", 99999, g.CONCLUIDO, "4", original="COMPLETED"),
                linha("P5", "Mouse", 300, g.PENDENTE, "5"),
                linha("P6", "Teclado", 200, g.PENDENTE, "6"),
                linha("P7", "Cabo", 100, g.PENDENTE, "7"),
                linha("P8", "Cancelado caro", 999999, g.CANCELADO, "8", original="CANCELLED"),
                linha("P9", "Não pago", 5000, g.NAO_PAGO, "9", original="UNPAID")]
        r = g.resumo(conv, "últimos 30 dias")
        total = 123456 + 100000 + 500 + 250 + 99999 + 300 + 200 + 100
        self.assertEqual(r["total_centavos"], total)
        self.assertEqual(r["total_txt"], "R$ 3.248,05")
        self.assertEqual(r["confirmado_txt"], "R$ 2.234,55")
        self.assertEqual(r["pendente_txt"], "R$ 1.013,50")
        self.assertEqual(r["pedidos"], 7)          # P1..P7; cancelado e não pago fora
        self.assertEqual(r["itens"], 10)           # 7 linhas de 1 unidade + Fone com 3
        self.assertEqual(r["periodo"], "últimos 30 dias")
        self.assertEqual([t["nome"] for t in r["top"]], ["Notebook", "TV", "Fone", "Mouse", "Capa"])
        self.assertEqual(r["top"][0], {"nome": "Notebook", "ganho_txt": "R$ 2.234,56",
                                       "ganho_centavos": 223456, "pedidos": 2})
        self.assertEqual(r["nao_pagos"], 1)
        self.assertEqual(r["cancelados"], 1)
        self.assertIn("pendentes", r["aviso"])
        self.assertIn("cancelado", r["aviso"])
        self.assertIn("aguardando o pagamento", r["aviso"])
        self.assertTrue(r["disponivel"])
        json.dumps(r)                              # pronto para o painel

    def test_formatacao_brasileira(self):
        self.assertEqual(g.brl(0), "R$ 0,00")
        self.assertEqual(g.brl(5), "R$ 0,05")
        self.assertEqual(g.brl(123456789), "R$ 1.234.567,89")
        self.assertEqual(g.brl(-150), "-R$ 1,50")

    def test_tudo_concluido_sem_aviso(self):
        r = g.resumo([linha("P1", "A", 1000, g.CONCLUIDO, original="COMPLETED")], "x")
        self.assertIsNone(r["aviso"])
        self.assertEqual(r["total_txt"], "R$ 10,00")

    def test_sem_vendas(self):
        r = g.resumo(g.Conversoes(), "x")
        self.assertEqual((r["total_txt"], r["pedidos"], r["itens"], r["top"]), ("R$ 0,00", 0, 0, []))
        self.assertIn("Nenhuma venda", r["aviso"])

    def test_situacao_desconhecida_conta_como_pendente_e_avisa(self):
        r = g.resumo([linha("P1", "A", 1000, g.PENDENTE, original="")], "x")
        self.assertEqual(r["total_centavos"], 1000)
        self.assertIn("sem situação informada", r["aviso"])

    def test_pedido_com_item_cancelado_e_item_valido(self):
        conv = [linha("P1", "A", 1000, g.PENDENTE, "1"), linha("P1", "B", 800, g.CANCELADO, "2", original="CANCELLED")]
        r = g.resumo(conv, "x")
        self.assertEqual((r["pedidos"], r["cancelados"], r["total_centavos"]), (1, 0, 1000))

    def test_canais_por_subid(self):
        conv = [linha("P1", "A", 1000, sub="whatsapp"), linha("P2", "B", 500, sub="whatsapp"),
                linha("P3", "C", 700, sub="")]
        r = g.resumo(conv, "x")
        self.assertEqual([(c["sub_id"], c["pedidos"]) for c in r["canais"]],
                         [("whatsapp", 2), ("sem sub_id", 1)])
        self.assertEqual(r["canais"][0]["ganho_txt"], "R$ 15,00")


class Degradacao(unittest.TestCase):
    def consultar(self, api):
        self.esperas = []
        return g.consultar_conversoes(api, AGORA - timedelta(days=7), AGORA, agora=AGORA,
                                      dormir=self.esperas.append)

    def test_campo_recusado_tenta_formas_mais_simples(self):
        ok = pagina([{"purchaseTime": AGORA_TS, "conversionId": 1, "totalCommission": "2",
                      "orders": [{"orderId": "P1", "orderStatus": "COMPLETED",
                                  "items": [{"itemId": 1, "itemName": "A", "itemTotalCommission": "2"}]}]}])
        api = ApiFalsa(ErroCampos("consulta recusada (10010): Cannot query field displayItemStatus"),
                       ErroInterno("erro interno da Shopee (10000)"), ok)
        conv = self.consultar(api)
        self.assertEqual(len(conv), 1)
        self.assertIsNone(conv.falha)
        self.assertIn("displayItemStatus", api.consultas[0])
        self.assertNotIn("displayItemStatus", api.consultas[1])
        self.assertNotIn("utmContent", api.consultas[2])
        self.assertEqual(self.esperas, [31, 31])   # cada consulta nova respeita os 30 s

    def test_tudo_recusado_vira_aviso(self):
        api = ApiFalsa(*[ErroCampos("consulta recusada (11001): Params Error")] * len(g.FORMAS_RELATORIO))
        conv = self.consultar(api)
        self.assertEqual(len(api.consultas), len(g.FORMAS_RELATORIO))
        self.assertIn("recusou a consulta", conv.falha)
        r = g.resumo(conv, "últimos 7 dias")
        self.assertEqual(r["total_txt"], "—")
        self.assertFalse(r["disponivel"])
        self.assertIn("Não foi possível ler suas vendas", r["aviso"])
        self.assertEqual(r["top"], [])

    def test_acesso_recusado_para_na_hora(self):
        api = ApiFalsa(Parar("A Shopee recusou o acesso (código 10031)."))
        conv = g.consultar_conversoes(api, AGORA - timedelta(days=80), AGORA, agora=AGORA,
                                      dormir=lambda s: None)
        self.assertEqual(len(api.consultas), 1)    # nem tenta outras formas nem outras janelas
        self.assertIn("recusou o acesso", conv.falha)

    def test_janela_que_falha_vira_parcial(self):
        api = ApiFalsa(pagina([node(1, AGORA_TS - 70 * 86400, "P1", [item(1, "A", "10", "1")])]),
                       SemDados("falha de conexão"), pagina([]))
        conv = g.consultar_conversoes(api, AGORA - timedelta(days=80), AGORA, agora=AGORA,
                                      dormir=lambda s: None)
        self.assertEqual(len(conv), 1)
        self.assertIsNone(conv.falha)
        self.assertTrue(conv.parcial)
        self.assertTrue(any("falha de conexão" in a for a in conv.avisos))
        self.assertEqual(len(api.consultas), 3)    # segue para a janela seguinte

    def test_limite_interrompe_e_guarda_o_que_leu(self):
        api = ApiFalsa(pagina([node(1, AGORA_TS - 70 * 86400, "P1", [item(1, "A", "10", "1")])]),
                       Interromper("Limite de consultas da Shopee. Tente mais tarde."))
        conv = g.consultar_conversoes(api, AGORA - timedelta(days=80), AGORA, agora=AGORA,
                                      dormir=lambda s: None)
        self.assertEqual(len(api.consultas), 2)
        self.assertEqual(len(conv), 1)
        r = g.resumo(conv, "x")
        self.assertIn("Limite de consultas", r["aviso"])
        self.assertTrue(r["parcial"])

    def test_scroll_expirado_no_meio(self):
        api = ApiFalsa(pagina([node(1, AGORA_TS - 9, "P1", [item(1, "A", "10", "1")])], "abc"),
                       SemDados("Shopee 11000: scrollId expired"))
        conv = self.consultar(api)
        self.assertEqual(len(conv), 1)
        self.assertTrue(conv.parcial)

    def test_resposta_estranha_nao_quebra(self):
        for lixo in (None, [], "texto", {"conversionReport": "x"}, {"conversionReport": {"nodes": "x"}}):
            conv = self.consultar(ApiFalsa(lixo))
            self.assertEqual(list(conv), [])
            g.resumo(conv, "x")

    def test_atalho_nunca_levanta(self):
        def quebrada(query):
            raise RuntimeError("bug")
        r = g.ganhos_do_periodo(quebrada, 30, agora=AGORA, dormir=lambda s: None)
        self.assertIn("erro inesperado", r["aviso"])
        self.assertEqual(r["total_txt"], "—")
        r = g.ganhos_do_periodo(None, "abc", agora=AGORA, dormir=lambda s: None)
        self.assertFalse(r["disponivel"])

    def test_classes_reais_do_radar(self):
        try:
            import qt_radar as qt
        except Exception as e:  # outro arquivo em edição não deve esconder o resto
            self.skipTest(f"qt_radar indisponível: {e}")
        api = ApiFalsa(qt.ErroCampos("consulta recusada (10010): x"), qt.ErroInterno("10000"),
                       qt.ErroCampos("y"))
        conv = self.consultar(api)
        self.assertEqual(len(api.consultas), 3)
        self.assertIn("recusou a consulta", conv.falha)
        conv = self.consultar(ApiFalsa(qt.Parar("A Shopee recusou o acesso (código 10031).")))
        self.assertIn("recusou o acesso", conv.falha)


class Simulacao(unittest.TestCase):
    def test_coerente(self):
        conv = g.simular_conversoes(AGORA)
        self.assertTrue(conv.demo)
        self.assertGreater(conv.paginas, 1)        # passou pela paginação com scrollId
        self.assertIsNone(conv.falha)
        self.assertGreaterEqual(len(conv), 10)
        status = {x["status"] for x in conv}
        self.assertEqual(status, {g.CONCLUIDO, g.PENDENTE, g.NAO_PAGO, g.CANCELADO})
        inicio = AGORA - timedelta(days=30)
        for x in conv:
            quando = datetime.fromisoformat(x["data"])
            self.assertTrue(inicio <= quando <= AGORA, x)
            self.assertTrue(x["data"].endswith("-03:00"))
            self.assertGreater(x["preco_centavos"], 0)
            self.assertLessEqual(x["comissao_centavos"], x["preco_centavos"] * x["qtd"])
            if x["status"] == g.CANCELADO:
                self.assertEqual(x["comissao_centavos"], 0)
        r = g.resumo(conv, "últimos 30 dias")
        validas = [x for x in conv if x["status"] in g.CONTA_NO_TOTAL]
        self.assertEqual(r["total_centavos"], sum(x["comissao_centavos"] for x in validas))
        self.assertEqual(r["total_centavos"], r["confirmado_centavos"] + r["pendente_centavos"])
        self.assertEqual(r["pedidos"], len({x["pedido"] for x in validas}))
        self.assertEqual(len(r["top"]), 5)
        self.assertTrue(r["demo"])
        self.assertIn("fictícias", r["aviso"])
        self.assertEqual(r["top"][0]["nome"], "Aspirador robô fictício")

    def test_atalho_em_demonstracao(self):
        r = g.ganhos_do_periodo(None, demo=True, agora=AGORA)
        self.assertTrue(r["disponivel"])
        self.assertTrue(r["total_txt"].startswith("R$ "))

    def test_periodo_texto(self):
        inicio, fim, txt = g.periodo_ultimos_dias(30, AGORA)
        self.assertEqual(fim - inicio, timedelta(days=30))
        self.assertEqual(txt, "últimos 30 dias (20/11 a 20/12/2026)")
        self.assertEqual(g.periodo_ultimos_dias(365, AGORA)[0], AGORA - timedelta(days=g.HISTORICO_DIAS))


class MaiorComissao(unittest.TestCase):
    CONFIRMADOS = set((g.CAMPOS_PRODUTO_BASE + " " + g.CAMPOS_COMISSAO + " "
                       + g.CAMPOS_COMISSAO_DETALHE).split())

    def test_prioriza_ordem_por_comissao(self):
        v = g.variantes_maior_comissao('air "fryer"', 20)
        self.assertIn("sortType:5", v[0][0])
        self.assertIn('keyword:"air \\"fryer\\""', v[0][0])
        self.assertIn("limit:20", v[0][0])
        self.assertNotIn("listType", " ".join(f for f, _ in v))   # listType não combina com keyword
        self.assertIn("sellerCommissionRate", v[0][1])
        for filtro, campos in v:
            self.assertTrue(set(campos.split()) <= self.CONFIRMADOS, campos)
            self.assertTrue(set(g.CAMPOS_PRODUTO_BASE.split()) <= set(campos.split()))
        self.assertIn("limit:50", g.variantes_maior_comissao("x", 500)[0][0])

    def test_comissao_extra(self):
        v = g.variantes_comissao_extra("fone", 10)
        self.assertTrue(all("isAMSOffer:true" in f for f, _ in v))
        self.assertIn("sortType:5", v[0][0])

    def test_ordenar_por_comissao(self):
        nodes = [{"itemId": 1, "commission": "5.00"}, {"itemId": 2, "priceMin": "100", "commissionRate": "0.2"},
                 {"itemId": 3}, {"itemId": 4, "commission": "12.5"}, "lixo"]
        self.assertEqual([n["itemId"] for n in g.ordenar_por_comissao(nodes)], [2, 4, 1, 3])
        self.assertEqual(g.comissao_estimada({"priceMin": "219.90", "commissionRate": "10"}), 2199)

    def test_compativel_com_o_radar(self):
        try:
            import qt_radar as qt
        except Exception as e:
            self.skipTest(f"qt_radar indisponível: {e}")
        self.assertEqual(g.CAMPOS_PRODUTO_BASE, qt.SHOPEE_CAMPOS_BASE)
        self.assertEqual(g.ORDEM_MAIOR_COMISSAO, qt.ORDENS["comissao"])
        # A forma recusada cai para a seguinte, como no fluxo normal do radar.
        api = ApiFalsa(qt.ErroCampos("consulta recusada (10010): Cannot query field sellerCommissionRate"),
                       {"productOfferV2": {"nodes": [{"itemId": 1}]}})
        estado = {}
        with redirect_stdout(io.StringIO()):
            nodes = qt.shopee_nodes(api, g.variantes_maior_comissao("fone", 10), estado)
        self.assertEqual(nodes, [{"itemId": 1}])
        self.assertEqual(estado["variante"], 1)
        self.assertTrue(api.consultas[0].startswith("{productOfferV2(keyword:"))


if __name__ == "__main__":
    unittest.main()
