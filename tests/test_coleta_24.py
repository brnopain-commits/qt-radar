"""Coleta de produtos da Shopee. Somente respostas simuladas, sem rede e sem acesso ao cofre."""
from collections import Counter
from contextlib import redirect_stdout
import io
import unittest
from unittest import mock
from unittest.mock import Mock

import qt_radar as qt


def item(i, **alteracoes):
    dados = dict(itemId=i, productName=f"Fone {i}", shopName="Loja", shopType=[1],
                 ratingStar="4.9", sales=200, priceMin="190.00", priceMax="190.00",
                 offerLink=f"https://s.shopee.com.br/exemplo{i}")
    return {**dados, **alteracoes}


def pagina(*itens):
    return {"productOfferV2": {"nodes": [item(n) if isinstance(n, int) else n for n in itens]}}


class ColetaShopee(unittest.TestCase):
    def coletar(self, *respostas, temas=("fone",), ids=(), paginas=5, limite=2, comissao=False):
        args = qt.ler_argumentos(["--loja", "shopee", "--limite", str(limite)])
        if paginas is None:
            vars(args).pop("paginas", None)
        else:
            args.paginas = paginas
        args.maior_comissao, args.tema, args.item = comissao, temas, ids
        self.api = Mock(side_effect=respostas)
        self.motivos, self.produtos = Counter(), []
        with redirect_stdout(io.StringIO()):
            qt.coletar_shopee(self.api, args, self.motivos, {}, self.produtos)
        return [p["id"] for p in self.produtos]

    def consultas(self):
        return [chamada.args[0] for chamada in self.api.call_args_list]

    def test_pagina_curta_e_itens_repetidos(self):
        ids = self.coletar(pagina(1, 2), pagina(2, 3), pagina(4))
        self.assertEqual(ids, ["1", "2", "3", "4"])
        self.assertEqual(len(self.consultas()), 3)
        for i, q in enumerate(self.consultas(), 1):
            self.assertIn(f"page:{i},limit:2", q)

    def test_pagina_repetida_em_outra_ordem(self):
        self.assertEqual(self.coletar(pagina(1, 2), pagina(2, 1)), ["1", "2"])
        self.assertEqual(self.api.call_count, 2)

    def test_pagina_vazia_termina_sem_erro(self):
        self.assertEqual(self.coletar(pagina(1, 2), pagina()), ["1", "2"])
        self.assertFalse(self.motivos)

    def test_default_retrocompativel_e_maximo_cinco(self):
        self.assertEqual(self.coletar(pagina(1, 2), paginas=None), ["1", "2"])
        self.assertEqual(self.api.call_count, 1)
        self.coletar(*(pagina(i) for i in range(1, 6)), limite=1, paginas=100)
        self.assertEqual(self.api.call_count, 5)

    def test_tema_e_id_nao_geram_consultas_repetidas(self):
        ids = self.coletar(pagina(1, 2), pagina(3), ids=["1", "1"],
                           temas=[" item azul ", "ITEM  azul", " "])
        self.assertEqual(ids, ["1", "3"])
        self.assertEqual(self.api.call_count, 2)
        self.assertIsNone(self.produtos[0]["tema"])
        self.assertEqual(self.produtos[1]["tema"], "item azul")
        self.assertEqual(self.motivos["produtos / item diferente do solicitado"], 1)

    def test_fallback_inclui_tipo_loja_e_preserva_ordem(self):
        erro = qt.ErroCampos("commission")
        self.coletar(erro, pagina(1, 2), pagina(3), pagina(4), temas=["fone", "outro"])
        self.assertEqual(self.api.call_count, 4)
        for q in self.consultas()[1:]:
            self.assertNotIn("commission", q)
            self.assertIn("shopType", q)
            self.assertIn("sortType:2", q)
        self.assertIn("page:2", self.consultas()[2])

    def test_fallback_sem_pagina_nao_volta_ao_inicio(self):
        erro = qt.ErroCampos("campos")
        self.coletar(erro, erro, erro, pagina(1, 2))
        self.assertEqual(self.api.call_count, 4)
        self.assertNotIn("page:", self.consultas()[-1])

    def test_paginacao_nao_reescreve_o_tema(self):
        self.coletar(pagina(1, 2), pagina(3), temas=['fone "azul",page:1,limit:2'], comissao=True)
        self.assertEqual(self.api.call_count, 2)
        self.assertIn(r'keyword:"fone \"azul\",page:1,limit:2",sortType:5,page:2,limit:2', self.consultas()[1])
        self.assertIn("shopType", self.consultas()[1])

    def test_falha_pagina_dois_preserva_primeira_sem_refazer_busca(self):
        ids = self.coletar(pagina(1, 2), qt.ErroCampos("página recusada"), pagina(3),
                           temas=["fone", "outro"])
        self.assertEqual(ids, ["1", "2", "3"])
        self.assertEqual(self.api.call_count, 3)
        self.assertIn("busca / página recusada", self.motivos)

    def test_falha_de_acesso_nao_gera_retentativas(self):
        with self.assertRaises(qt.Parar):
            self.coletar(qt.Parar("recusado"))
        self.assertEqual(self.api.call_count, 1)

    def test_erro_10000_persistente_encerra_sem_atestar_acesso(self):
        # Dois temas seguidos com 10000 (duas formas cada) param a rodada, com explicação.
        erro = qt.ErroInterno("10000")
        with self.assertRaisesRegex(qt.Interromper, "não confirma"):
            self.coletar(erro, erro, erro, erro, temas=["fone", "outro"], comissao=True)
        self.assertEqual(self.api.call_count, 4)

    def test_10000_no_meio_pula_o_tema_e_segue_sem_janela(self):
        # Sem janela (CLI, --auto e snapshot), um tema com 10000 é pulado; os seguintes continuam.
        erro = qt.ErroInterno("10000")
        ids = self.coletar(erro, erro, pagina(9), pagina(8), temas=["fone", "outro", "mais"], paginas=1)
        self.assertEqual(ids, ["9", "8"])
        self.assertEqual(self.api.call_count, 4)
        self.assertIn("busca / Shopee 10000 em fone", self.motivos)

    def test_10000_no_ultimo_tema_so_interrompe_se_nada_foi_coletado(self):
        erro = qt.ErroInterno("10000")
        self.assertEqual(self.coletar(pagina(9), erro, erro, temas=["fone", "outro"], paginas=1), ["9"])
        self.assertIn("busca / Shopee 10000 em outro", self.motivos)
        with self.assertRaises(qt.TemaIndisponivel):
            self.coletar(pagina(), erro, erro, temas=["fone", "outro"], paginas=1)

    def test_retorno_invalido_distinto_de_busca_vazia(self):
        self.coletar(None, {"productOfferV2": {"nodes": "x"}}, pagina(), temas=["a", "b", "c"])
        self.assertEqual(self.motivos["busca / resposta de produtos inválida"], 2)
        self.assertEqual(self.motivos["busca / busca sem resultados"], 1)

    def test_conflitos_de_preco_ou_vendedor_nao_viram_destaque(self):
        for outro in (item(1, priceMin="159.00"), item(1, shopId=33)):
            with self.subTest(outro=outro):
                ids = self.coletar(pagina(item(1, shopId=22), 2), pagina(outro, 3), pagina(1))
                self.assertEqual(ids, ["2", "3"])
                self.assertEqual(self.motivos["produtos / preço ou vendedor divergente na rodada"], 1)

    def test_item_incompleto_nao_bloqueia_resultado_valido(self):
        ids = self.coletar(pagina(item(1, offerLink=None), 1), paginas=1)
        self.assertEqual(ids, ["1"])
        self.assertEqual(self.motivos["produtos / sem link de afiliado"], 1)

    def test_loja_somente_em_link_da_shopee_do_mesmo_item(self):
        casos = (("https://shopee.com.br/product/23/1?src=a", "23"),
                 ("https://www.shopee.com.br/fone-i.23.1/", "23"),
                 ("https://shopee.com.br/fone-i.23.12", ""),
                 ("https://exemplo.com/product/23/1", ""))
        for link, esperado in casos:
            with self.subTest(link=link):
                self.coletar(pagina(item(1, productLink=link, shopType=None)))
                self.assertEqual(self.produtos[0]["loja_id"], esperado)
                self.assertIsNone(self.produtos[0]["tipo_loja"])

    def test_nota_e_preco_incoerentes_e_comissao_excessiva(self):
        ids = self.coletar(pagina(item(1, ratingStar=6), item(2, priceMax="189.90"),
                                  item(3, commissionRate="1e120")), limite=4)
        self.assertEqual(ids, ["3"])
        self.assertIsNone(self.produtos[0]["ganho"])

    def test_10000_na_pagina_seguinte_mantem_a_primeira_e_segue_os_temas(self):
        ids = self.coletar(pagina(1, 2), qt.ErroInterno("10000"), pagina(9), temas=["fone", "outro"])
        self.assertEqual(ids, ["1", "2", "9"])
        self.assertIn("busca / página seguinte recusada (erro 10000)", self.motivos)

    def test_mesmo_item_em_dois_temas_aparece_uma_vez(self):
        ids = self.coletar(pagina(1, 2), pagina(3), pagina(2, 4), pagina(), temas=["a", "b"])
        self.assertEqual(ids, ["1", "2", "3", "4"])
        self.assertEqual(self.produtos[1]["tema"], "a")
        self.assertEqual(self.produtos[1]["temas"], ["a", "b"])
        self.assertEqual(self.api.call_count, 4)

    def test_prazo_do_tema_para_a_paginacao_e_registra_motivo(self):
        with mock.patch.object(qt, "TEMPO_POR_TEMA", -1):
            ids = self.coletar(pagina(1, 2), pagina(3), temas=["fone"])
        self.assertEqual(ids, ["1", "2"])
        self.assertEqual(self.api.call_count, 1)
        self.assertIn("busca / tempo esgotado neste tema", self.motivos)

    def test_compactacao_nao_prende_os_temas_seguintes(self):
        # O 10000 reduz só o tema em que ocorreu. O tema seguinte volta ao tamanho pedido.
        self.coletar(qt.ErroInterno("10000"), pagina(1), pagina(2), temas=["fone", "outro"],
                     limite=2, paginas=1)
        self.assertEqual(self.api.call_count, 3)
        self.assertIn("limit:2", self.consultas()[1])
        self.assertNotIn("sortType", self.consultas()[2])
        self.assertIn("limit:2", self.consultas()[2])
        self.assertIn("shopType", self.consultas()[2])

    def test_campos_recusados_nao_se_repetem_na_rodada(self):
        self.coletar(qt.ErroCampos("consulta recusada (10010): Cannot query field commissionRate"),
                     pagina(1), pagina(2), temas=["fone", "outro"], limite=5, paginas=1)
        self.assertEqual(self.api.call_count, 3)
        self.assertIn("commission", self.consultas()[0])
        self.assertNotIn("commission", self.consultas()[2])


if __name__ == "__main__":
    unittest.main()
