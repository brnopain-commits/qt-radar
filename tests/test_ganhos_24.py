"""Cenários de integridade do relatório com páginas locais."""
import unittest
from datetime import datetime
from decimal import Decimal

import ganhos as g


AGORA = datetime(2026, 12, 20, 10, tzinfo=g.FUSO)
TS = int(AGORA.timestamp())


def venda(*, valor="3.25", situacao="COMPLETED", pedido="A", ordem="COMPLETED", conversao=7,
          produto=321, modelo=5, qtd=2, hora=TS):
    item = dict(itemId=produto, modelId=modelo, itemName="Caixa", qty=qtd,
                itemTotalCommission=valor, displayItemStatus=situacao)
    return dict(conversionId=conversao, purchaseTime=hora,
                orders=[dict(orderId=pedido, orderStatus=ordem, items=[item])])


def pagina(*nodes, cursor=None):
    return dict(conversionReport=dict(nodes=list(nodes), pageInfo=dict(hasNextPage=bool(cursor), scrollId=cursor)))


def ler(*paginas):
    prox = iter(paginas)
    return g.ganhos_do_periodo(lambda query: next(prox), agora=AGORA, dormir=lambda _: None)


class Integridade(unittest.TestCase):
    def test_pagina_malformada_difere_de_relatorio_vazio(self):
        for erro in (None, {"conversionReport": None}, {"conversionReport": {"nodes": "erro"}}, pagina(None)):
            with self.subTest(erro=erro):
                resumo = ler(erro)
                self.assertFalse(resumo["disponivel"])
                self.assertEqual(resumo["total_txt"], "—")
                self.assertNotIn("Nenhuma venda", resumo["aviso"])
        self.assertEqual(ler(pagina())["total_txt"], "R$ 0,00")

    def test_cursor_repetido_preserva_so_primeira_ocorrencia(self):
        resumo = ler(pagina(venda(), cursor="x"), pagina(venda(), cursor="x"), pagina(venda(pedido="B")))
        self.assertEqual(resumo["total_centavos"], 325)
        self.assertTrue(resumo["parcial"])
        self.assertIn("paginação", resumo["aviso"])

    def test_incompleto_se_segunda_pagina_invalida_ou_sem_confirmacao(self):
        for p in (None, {"conversionReport": {"nodes": []}}):
            r = ler(pagina(venda(), cursor="x"), p)
            self.assertEqual(r["total_centavos"], 325)
            self.assertTrue(r["parcial"])
            self.assertIn("parcial", r["aviso"])

    def test_repeticao_em_conversoes_distintas_sem_multiplicar_quantidade(self):
        r = ler(pagina(venda(), cursor="x"), pagina(venda(conversao=8), venda(produto=654)))
        self.assertEqual((r["pedidos"], r["itens"], r["total_centavos"]), (1, 4, 650))
        self.assertEqual(len(r["top"]), 2)

    def test_cancelamento_em_outra_pagina_em_qualquer_ordem(self):
        for situacoes in (("PENDING", "CANCELLED"), ("CANCELLED", "COMPLETED")):
            a, b = [venda(situacao=s) for s in situacoes]
            r = ler(pagina(a, cursor="x"), pagina(b))
            self.assertEqual((r["pedidos"], r["cancelados"], r["total_centavos"]), (0, 1, 0))

    def test_pedido_cancelado_ou_nao_pago_prevalece_sobre_conclusao_de_item(self):
        for ordem in ("UNPAID", "CANCELLED", "REFUNDED", "INVALID"):
            r = ler(pagina(venda(ordem=ordem)))
            self.assertEqual((r["pedidos"], r["total_centavos"], r["top"]), (0, 0, []))

    def test_pedido_com_status_de_item_pendente_ou_duplicata_pendente(self):
        r = ler(pagina(venda(), venda(situacao="PENDING")))
        self.assertEqual((r["confirmado_centavos"], r["pendente_centavos"]), (0, 325))

    def test_total_ambiguo_nao_e_contado_duas_vezes(self):
        r = ler(pagina(venda(), venda(valor="4.25"), venda(pedido="B")))
        self.assertEqual(r["total_centavos"], 325)
        self.assertTrue(r["parcial"])
        self.assertIn("divergentes", r["aviso"])

    def test_ausencia_de_modelo_sobreposta_a_variante(self):
        r = ler(pagina(venda(), venda(modelo=None)))
        self.assertTrue(r["parcial"])
        self.assertEqual(r["total_centavos"], 325)

    def test_total_de_conversao_nao_e_adicionado_a_detalhes(self):
        agregado = venda() | {"totalCommission": "6.50"}
        agregado["orders"][0]["items"] = []
        r = ler(pagina(agregado, cursor="x"), pagina(venda()))
        self.assertEqual((r["itens"], r["total_centavos"]), (2, 325))
        so_agregado = ler(pagina(agregado))
        self.assertEqual((so_agregado["itens"], so_agregado["total_centavos"]), (0, 650))
        self.assertEqual(so_agregado["top"], [])

    def test_mistura_de_pedidos_sem_itens_nao_inventa_ganho(self):
        registro = venda() | {"totalCommission": "99.90"}
        registro["orders"] = [dict(orderId="A", orderStatus="COMPLETED", items=[]),
                              dict(orderId="B", orderStatus="CANCELLED", items=[])]
        r = ler(pagina(registro))
        self.assertTrue(r["parcial"])
        self.assertFalse(r["disponivel"])
        self.assertEqual(r["total_txt"], "—")

    def test_vendas_sem_informacao_confiavel_nao_viram_ganhos(self):
        for ruim in (venda(valor=None), venda(valor="R$ 1.23,45"), venda(valor=False), venda(pedido=None),
                     venda(hora=TS + 30), venda(hora=None), venda(situacao="INCOMPLETE"),
                     venda(ordem=None, situacao=None)):
            with self.subTest(ruim=ruim):
                r = ler(pagina(ruim))
                self.assertTrue(r["parcial"])
                self.assertFalse(r["disponivel"])
        r = ler(pagina(venda(valor="0")))
        self.assertTrue(r["disponivel"])
        self.assertFalse(r["parcial"])
        self.assertEqual(r["pedidos"], 1)

    def test_preserva_valor_com_quantidade_desconhecida(self):
        r = ler(pagina(venda(qtd=None), venda(pedido="B", qtd=-2)))
        self.assertEqual((r["itens"], r["total_centavos"]), (0, 650))
        self.assertTrue(r["parcial"])

    def test_nao_compoe_numeros_corrompidos(self):
        for entrada in ("1 2", "1..123,99", "1.23,99", "1R$2", Decimal("1E+9999999")):
            self.assertIsNone(g.centavos(entrada))

    def test_resumo_direto_tambem_remove_duplicatas(self):
        linhas = g.normalizar([venda(), venda(), venda(pedido="B")])
        r = g.resumo(linhas, "Hoje")
        self.assertEqual(r["total_centavos"], 650)
        self.assertEqual(r["pedidos"], 2)


if __name__ == "__main__":
    unittest.main()
