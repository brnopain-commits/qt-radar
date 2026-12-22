"""Testes de verificacao.py (sem rede). Rodar: python3 -m unittest tests.test_verificacao -v"""
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verificacao as v  # noqa: E402

HOJE = date(2026, 12, 20)


def dias(valores, inicio=1):
    """Histórico com valores[0] em hoje - inicio, valores[1] em hoje - inicio - 1..."""
    return {(HOJE - timedelta(days=inicio + i)).isoformat(): x for i, x in enumerate(valores)}


def avaliar(produto, hist=None, tema=None):
    return v.avaliar(produto, hist or {}, tema, HOJE)


BOM = {"nota": D("4.9"), "vendas": 1200, "tipo_loja": [1], "comissao": D("12")}


class QuedaReal(unittest.TestCase):
    hist = dias([22990] * 15 + [21990] * 5)

    def test_menor_preco_nos_dias_monitorados_e_verificada(self):
        r = avaliar(dict(BOM, preco=18990, desconto=D(20), nome="Fritadeira Air Fryer 4L"),
                    self.hist, "air fryer")
        self.assertEqual(r["nivel"], "verificada")
        self.assertTrue(r["motivos"][0].startswith("Menor preço frente aos 20 dias monitorados. R$ 189,90"))
        self.assertIn("mediana de R$ 229,90", r["motivos"][0])
        self.assertNotIn("30 dias", r["motivos"][0])
        self.assertIn("Loja oficial", r["motivos"])
        self.assertGreaterEqual(r["pontos"], 80)
        self.assertLessEqual(r["pontos"], 100)

    def test_quase_o_menor_preco_tambem_vale(self):
        hist = dias([20000] + [25000] * 10)
        r = avaliar({"preco": 20500}, hist)  # 2,5% acima do mínimo, 18% abaixo da mediana
        self.assertEqual(r["nivel"], "verificada")
        self.assertIn("Quase o menor preço frente aos 11 dias monitorados", r["motivos"][0])

    def test_longe_do_minimo_nao_e_verificada(self):
        hist = dias([15000] + [25000] * 10)
        r = avaliar({"preco": 20000}, hist)  # 20% abaixo da mediana, mas 33% acima do mínimo
        self.assertEqual(r["nivel"], "provavel")
        self.assertIn("já esteve mais barato", r["motivos"][0])

    def test_queda_pequena_nao_e_verificada(self):
        r = avaliar({"preco": 21500}, dias([22990] * 10))  # ~6,5% abaixo
        self.assertEqual(r["nivel"], "provavel")
        self.assertIn("Pouca queda", r["motivos"][0])

    def test_hoje_no_historico_nao_muda_o_resultado(self):
        produto = dict(BOM, preco=18990, nome="Air Fryer")
        sem = avaliar(produto, self.hist, "air fryer")
        com = avaliar(produto, dict(self.hist, **{HOJE.isoformat(): 15000}), "air fryer")
        self.assertEqual(sem, com)

    def test_dias_fora_da_janela_e_lixo_sao_ignorados(self):
        hist = dict(dias([22990] * 5))
        hist.update(dias([22990] * 5, inicio=31))           # mais de 30 dias atrás
        hist[(HOJE + timedelta(days=1)).isoformat()] = 22990  # futuro
        hist.update({"ontem": 100, "2026-12-10x": 100, "2026-02-30": 100,  # datas inválidas
                     "2026-12-09": True, "2026-12-08": -5, "2026-12-07": "100"})  # valores inválidos
        r = avaliar({"preco": 18990}, hist)
        self.assertEqual(r["nivel"], "provavel")
        self.assertIn("Histórico curto: 5 de 7", r["motivos"][0])


class DescontoInflado(unittest.TestCase):
    def test_preco_sempre_igual_com_desconto_anunciado(self):
        r = avaliar({"preco": 9990, "desconto": D(50)}, dias([9990] * 10))
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("Desconto inflado", r["motivos"][0])
        self.assertIn("R$ 99,90", r["motivos"][0])

    def test_tres_dias_ja_bastam(self):
        r = avaliar({"preco": 9990, "desconto": D(35)}, dias([10200] * 3))
        self.assertEqual(r["nivel"], "suspeita")

    def test_desconto_pequeno_nao_e_inflado(self):
        r = avaliar({"preco": 9990, "desconto": D(15)}, dias([9990] * 10))
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("Sem economia", r["motivos"][0])
        self.assertNotIn("inflado", r["motivos"][0])

    def test_queda_real_menor_que_a_anunciada_vira_aviso(self):
        produto = {"preco": 18990, "desconto": D(50)}
        r = avaliar(produto, dias([22990] * 10))  # queda real ~17%
        # Diferença de 33 pontos: o selo "verificada" fica de fora (no máximo "provável").
        self.assertEqual(r["nivel"], "provavel")
        self.assertIn("A loja anuncia 50%, mas a queda real foi de 17%", r["motivos"])
        honesto = avaliar(dict(produto, desconto=D(17)), dias([22990] * 10))
        self.assertEqual(honesto["nivel"], "verificada")
        self.assertGreater(honesto["pontos"], r["pontos"])

    def test_desconto_de_80_ou_mais(self):
        r = avaliar({"preco": 5000, "desconto": D(85)})
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("bom demais", r["motivos"][0])


class PicoArtificial(unittest.TestCase):
    def test_subiu_e_caiu_de_volta_ao_normal(self):
        hist = {**dias([15990] * 5), **dias([9990] * 15, inicio=8)}
        r = avaliar({"preco": 9990, "desconto": D(37)}, hist)
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("subiu nos últimos dias", r["motivos"][0])
        self.assertIn("R$ 159,90", r["motivos"][0])
        self.assertEqual(len(r["motivos"]), 1)  # não repete como desconto inflado

    def test_pico_que_engana_a_mediana_do_mes(self):
        # 10 dias a R$ 150 (recentes) e 10 a R$ 100: a mediana do mês (R$ 125) faria
        # R$ 100 parecer 20% de queda e "menor preço do mês". Não é oferta.
        hist = dias([15000] * 10 + [10000] * 10)
        r = avaliar({"preco": 10000}, hist)
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("falsa queda", r["motivos"][0])

    def test_queda_de_verdade_depois_do_pico_passa(self):
        hist = {**dias([15990] * 3), **dias([9990] * 15, inicio=8)}
        r = avaliar({"preco": 8490}, hist)  # 15% abaixo do normal antigo
        self.assertNotEqual(r["nivel"], "suspeita")

    def test_preco_acima_do_normal(self):
        r = avaliar({"preco": 12990}, dias([9990] * 10))
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("acima do normal", r["motivos"][0])


class IscaDeVariacao(unittest.TestCase):
    def test_teto_tres_vezes_o_preco(self):
        r = avaliar({"preco": 1990, "teto": 19990})
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("Preço isca", r["motivos"][0])
        self.assertIn("R$ 19,90 a R$ 199,90", r["motivos"][0])

    def test_variacao_moderada_so_avisa(self):
        normal = avaliar({"preco": 10000, "teto": 11000})
        variado = avaliar({"preco": 10000, "teto": 20000})
        self.assertEqual(variado["nivel"], "provavel")
        self.assertIn("Preço muda conforme a opção: R$ 100,00 a R$ 200,00", variado["motivos"])
        self.assertLess(variado["pontos"], normal["pontos"] + 1)


class Tema(unittest.TestCase):
    def nivel(self, nome, tema):
        return avaliar({"preco": 50000, "nome": nome}, tema=tema)

    def test_acentos_e_plural(self):
        r = self.nivel("Aspiradores Robo Inteligente Wi-Fi", "aspirador robô")
        self.assertEqual(r["nivel"], "provavel")
        self.assertEqual(self.nivel("ROBÔ ASPIRADOR 3 em 1", "Aspirador Robô")["nivel"], "provavel")
        r = self.nivel("Lâmpadas Inteligentes Wi-Fi", "lampada inteligente")
        self.assertEqual(r["nivel"], "provavel")
        self.assertEqual(self.nivel("Kit 2 Fones Bluetooth", "fone bluetooth")["nivel"], "provavel")

    def test_fora_do_tema(self):
        r = self.nivel("Fone Bluetooth TWS", "aspirador robô")
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("Fora do tema", r["motivos"][0])
        self.assertIn("aspirador robô", r["motivos"][0])

    def test_palavra_composta(self):
        self.assertEqual(self.nivel("Airfryer Mondial 4L", "air fryer")["nivel"], "provavel")

    def test_tema_sem_palavra_significativa_nao_filtra(self):
        self.assertEqual(self.nivel("Qualquer coisa", "TV 50")["nivel"], "provavel")
        self.assertEqual(self.nivel("Qualquer coisa", None)["nivel"], "provavel")
        self.assertEqual(self.nivel("Qualquer coisa", "  ")["nivel"], "provavel")

    def test_sem_nome_com_tema(self):
        r = avaliar({"preco": 50000}, tema="air fryer")
        self.assertEqual(r["nivel"], "suspeita")

    def test_acessorio_no_lugar_do_produto(self):
        for nome, tema in [("Escova Lateral Para Aspirador Robô", "aspirador robô"),
                           ("Kit 3 Filtros Hepa Aspirador Robo", "aspirador robô"),
                           ("Forma de Silicone para Air Fryer", "air fryer"),
                           ("Pulseira compatível com Smartwatch", "smartwatch"),
                           ("Carregador Magnético para Smartwatch D20", "smartwatch")]:
            with self.subTest(nome=nome):
                r = self.nivel(nome, tema)
                self.assertEqual(r["nivel"], "suspeita")
                self.assertIn("acessório", r["motivos"][0])

    def test_compativel_depois_do_produto_e_normal(self):
        for nome, tema in [("Fone Bluetooth compatível com iPhone", "fone bluetooth"),
                           ("Lâmpada Inteligente compatível com Alexa", "lâmpada inteligente"),
                           ("Aspirador Robô para pelos de pet", "aspirador robô"),
                           ("Pulseira Inteligente Smartwatch M8", "smartwatch")]:
            with self.subTest(nome=nome):
                self.assertEqual(self.nivel(nome, tema)["nivel"], "provavel")

    def test_tema_que_e_acessorio(self):
        self.assertEqual(self.nivel("Capa para Celular Galaxy", "capa celular")["nivel"], "provavel")
        self.assertEqual(self.nivel("Película compatível com iPhone 15", "película iphone")["nivel"],
                         "provavel")

    def test_termos_de_isca(self):
        for nome, termo in [("Air Fryer 4L + Brinde", "brinde"),
                            ("Relógio Réplica 1ª Linha", "réplica"),
                            ("Tênis Primeira Linha", "primeira linha"),
                            ("Tênis 1a linha", "1ª linha"),
                            ("Fone com sorteio", "sorteio")]:
            with self.subTest(nome=nome):
                r = self.nivel(nome, None)
                self.assertEqual(r["nivel"], "suspeita")
                self.assertIn(termo, r["motivos"][0])


class Reputacao(unittest.TestCase):
    def test_nota_e_vendas_baixas(self):
        r = avaliar({"preco": 9990, "nota": D("4.2"), "vendas": 10})
        self.assertEqual(r["nivel"], "suspeita")
        self.assertEqual(r["motivos"], ["Nota baixa: 4,2 (mínimo 4,5)", "Poucas vendas: 10 (mínimo 50)"])
        self.assertLess(r["pontos"], avaliar({"preco": 9990, "nota": D("4.2")})["pontos"])

    def test_nota_zero_e_nao_informada(self):
        self.assertEqual(avaliar({"preco": 9990, "nota": D(0)})["nivel"], "provavel")

    def test_limites_aceitos(self):
        self.assertEqual(avaliar({"preco": 9990, "nota": D("4.5"), "vendas": 50})["nivel"], "provavel")


class PoucosDados(unittest.TestCase):
    def test_historico_curto_nao_confirma(self):
        r = avaliar(dict(BOM, preco=15000), dias([25000] * 4))
        self.assertEqual(r["nivel"], "provavel")
        self.assertEqual(r["motivos"][0], "Histórico curto: 4 de 7 dias para confirmar o preço")

    def test_dois_dias_nao_acusam_desconto_inflado(self):
        r = avaliar({"preco": 9990, "desconto": D(50)}, dias([9990] * 2))
        self.assertEqual(r["nivel"], "provavel")

    def test_sem_historico(self):
        r = avaliar({"preco": 9990})
        self.assertIn("Sem histórico de preço ainda", r["motivos"][0])


class CamposOpcionais(unittest.TestCase):
    def test_so_preco(self):
        r = avaliar({"preco": 5000})
        self.assertEqual(r, {"nivel": "provavel", "pontos": 30,
                             "motivos": ["Sem histórico de preço ainda (precisa de 7 dias para confirmar)"]})

    def test_campos_vazios_ou_estranhos(self):
        produto = {"preco": 5000, "teto": None, "desconto": "abc", "nota": None, "vendas": "x",
                   "nome": None, "loja": None, "tipo_loja": None, "comissao": True}
        self.assertEqual(avaliar(produto, None)["nivel"], "provavel")

    def test_sem_preco(self):
        r = avaliar({})
        self.assertEqual(r["nivel"], "suspeita")
        self.assertEqual(r["pontos"], 0)
        self.assertEqual(avaliar(None)["nivel"], "suspeita")
        self.assertEqual(avaliar({"preco": 0})["nivel"], "suspeita")

    def test_minima_de_hoje_nao_substitui_preco_atual(self):
        r = avaliar({}, {HOJE.isoformat(): 18990, **dias([22990] * 10)})
        self.assertEqual(r["nivel"], "suspeita")
        self.assertIn("preço da consulta atual", r["motivos"][0])

    def test_hoje_padrao(self):
        r = v.avaliar({"preco": 5000}, {})
        self.assertIn(r["nivel"], v.NIVEIS)


class Pontuacao(unittest.TestCase):
    def test_bonus_de_provavel(self):
        simples = avaliar({"preco": 9990})
        completo = avaliar({"preco": 9990, "tipo_loja": [1], "nota": D("4.9"), "vendas": 800,
                            "desconto": D(25), "comissao": D(12)})
        self.assertEqual(completo["nivel"], "provavel")
        self.assertEqual(simples["pontos"], 30)
        # Sem histórico, o desconto anunciado não soma bônus (ele não foi comprovado).
        self.assertEqual(completo["pontos"], 30 + 12 + 10 + 10)
        for texto in ("Loja oficial", "Nota 4,9", "800 vendas"):
            self.assertIn(texto, completo["motivos"])
        self.assertNotIn("Desconto anunciado de 25%", completo["motivos"])
        self.assertNotIn("comissão", " ".join(completo["motivos"]).lower())

    def test_cada_bonus_conta(self):
        base = avaliar({"preco": 9990})["pontos"]
        # Desconto anunciado não entra aqui: sem histórico ele não soma (ver BonusSemHistorico).
        for extra in ({"tipo_loja": 1}, {"tipo_loja": ["4"]}, {"tipo_loja": [2]}, {"nota": D("4.8")},
                      {"vendas": 500}):
            with self.subTest(extra=extra):
                self.assertGreater(avaliar(dict(extra, preco=9990))["pontos"], base)

    def test_loja_oficial_vale_mais(self):
        def pontos(t):
            return avaliar({"preco": 9990, "tipo_loja": t})["pontos"]
        self.assertGreater(pontos([1]), pontos([4]))
        self.assertGreater(pontos([4]), pontos([2]))
        self.assertGreater(pontos([2]), pontos([]))
        self.assertEqual(pontos([2, 1]), pontos(1))

    def test_desconto_fora_da_faixa_nao_ganha_bonus(self):
        base = avaliar({"preco": 9990})["pontos"]
        self.assertEqual(avaliar({"preco": 9990, "desconto": D(5)})["pontos"], base)
        self.assertEqual(avaliar({"preco": 9990, "desconto": D(70)})["pontos"], base)

    def test_teto_de_provavel_e_ordem_dos_niveis(self):
        rico = dict(BOM, desconto=D(25), tipo_loja=[1])
        provavel = avaliar(dict(rico, preco=9990), dias([10500] * 10))
        verificada = avaliar({"preco": 8000}, dias([10000] * 10))
        suspeita = avaliar(dict(rico, preco=9990, nome="brinde"))
        self.assertLessEqual(provavel["pontos"], 79)
        self.assertGreaterEqual(verificada["pontos"], 80)
        self.assertLessEqual(suspeita["pontos"], 29)
        self.assertGreater(verificada["pontos"], provavel["pontos"])
        self.assertGreater(provavel["pontos"], suspeita["pontos"])


class Regras24(unittest.TestCase):
    """Invariantes comerciais. A qualidade depende da oferta observada."""
    hist = dias([10000] * 7)

    def test_comissao_nao_muda_nivel_pontuacao_ou_motivos(self):
        for preco, nivel in [(8000, "verificada"), (9700, "provavel"), (10000, "suspeita")]:
            sem = avaliar({"preco": preco}, self.hist)
            self.assertEqual(sem["nivel"], nivel)
            for comissao in [D(0), D(7), D(10), D("99.9"), "NaN", None]:
                with self.subTest(nivel=nivel, comissao=comissao):
                    self.assertEqual(avaliar({"preco": preco, "comissao": comissao}, self.hist), sem)

    def test_exatamente_dez_por_cento_de_queda_com_ou_sem_desconto_anunciado(self):
        # Desconto anunciado compatível com a queda (ou ausente) mantém o selo. Um desconto
        # anunciado 15 pontos acima da queda real tira o selo (ver DescontoDescolado).
        for desconto in (None, 10):
            with self.subTest(desconto=desconto):
                r = avaliar({"preco": 9000, "desconto": desconto}, self.hist)
                self.assertEqual(r["nivel"], "verificada")
                self.assertIn("10% abaixo", r["motivos"][0])
        for desconto in (30, 60):
            with self.subTest(desconto=desconto):
                r = avaliar({"preco": 9000, "desconto": desconto}, self.hist)
                self.assertEqual(r["nivel"], "provavel")
                self.assertTrue(any("mas a queda real foi de 10%" in m for m in r["motivos"]))

    def test_um_centavo_muda_a_elegibilidade(self):
        r = avaliar({"preco": 9001}, self.hist)
        self.assertEqual(r["nivel"], "provavel")
        self.assertIn("9,99%", r["motivos"][0])
        self.assertEqual(avaliar({"preco": 9001, "desconto": 30}, self.hist)["nivel"], "suspeita")
        self.assertEqual(avaliar({"preco": 8999}, self.hist)["nivel"], "verificada")
        self.assertEqual(avaliar({"preco": 8999, "desconto": 30}, self.hist)["nivel"], "provavel")

    def test_sem_economia_com_historico_suficiente(self):
        for preco in (10000, 10001, 11000):
            with self.subTest(preco=preco):
                r = avaliar(dict(BOM, preco=preco), self.hist)
                self.assertEqual(r["nivel"], "suspeita")
                self.assertIn("Sem economia", r["motivos"][0])

    def test_cobertura_esparsa_e_dias_repetidos(self):
        amostras = {**dias([10000] * 4), **dias([10000] * 3, inicio=28)}
        amostras[HOJE - timedelta(days=1)] = 13000  # outra chave para o mesmo dia
        r = avaliar({"preco": 8000}, amostras)
        self.assertEqual(r["nivel"], "verificada")
        self.assertIn("7 dias monitorados", r["motivos"][0])
        self.assertNotIn("30 dias", r["motivos"][0])

    def test_cobertura_completa(self):
        r = avaliar({"preco": 8000}, dias([10000] * 35))
        self.assertIn("30 dias monitorados", r["motivos"][0])

    def test_variantes_sem_preco_unico_nao_confirmam_queda(self):
        for dados in ({"teto": 8001}, {"teto": 14000}, {"variantes": True}):
            with self.subTest(dados=dados):
                r = avaliar(dict(BOM, preco=8000, **dados), self.hist)
                self.assertEqual(r["nivel"], "provavel")
                self.assertIn("opção exata", r["motivos"][0])
                self.assertNotIn("já esteve mais barato", r["motivos"][0])
                self.assertLess(r["pontos"], 80)

    def test_teto_invertido_e_preco_isca_ficam_ocultos(self):
        for teto in (7999, 24000):
            with self.subTest(teto=teto):
                self.assertEqual(avaliar({"preco": 8000, "teto": teto}, self.hist)["nivel"], "suspeita")

    def test_preco_unico_pode_confirmar(self):
        self.assertEqual(avaliar({"preco": 8000, "teto": 8000}, self.hist)["nivel"], "verificada")

    def test_so_preco_minimo_da_shopee_exige_conferencia(self):
        for teto in (None, "inválido", "0.00"):
            with self.subTest(teto=teto):
                item = v.produto_shopee({"priceMin": "80.00", "priceMax": teto, "sales": 900})
                r = avaliar(item, self.hist)
                self.assertEqual(r["nivel"], "provavel")
                self.assertIn("preço máximo", r["motivos"][0])

    def test_data_invalida_bloqueia(self):
        r = v.avaliar({"preco": 8000}, self.hist, hoje="2026-02-30")
        self.assertEqual(r["nivel"], "suspeita")
        self.assertEqual(r["pontos"], 0)


class DescontoDescolado(unittest.TestCase):
    def test_desconto_anunciado_bem_maior_que_a_queda_nao_vira_verificada(self):
        # Sete dias a R$ 100; hoje R$ 88 (queda de 12%) com 40% anunciado: a diferença de 28 pontos
        # impede o selo. Sem o desconto anunciado, o mesmo preço seria verificada.
        hist = dias([10000] * 7)
        sem = avaliar(dict(BOM, preco=8800, nome="Fone Bluetooth"), hist, "fone")
        self.assertEqual(sem["nivel"], "verificada")
        com = avaliar(dict(BOM, preco=8800, desconto=D(40), nome="Fone Bluetooth"), hist, "fone")
        self.assertEqual(com["nivel"], "provavel")
        self.assertLessEqual(com["pontos"], 79)
        self.assertTrue(any("anuncia 40%" in m for m in com["motivos"]))

    def test_desconto_compativel_com_a_queda_ainda_pode_ser_verificada(self):
        hist = dias([10000] * 7)
        r = avaliar(dict(BOM, preco=8800, desconto=D(14), nome="Fone Bluetooth"), hist, "fone")
        self.assertEqual(r["nivel"], "verificada")


class BonusSemHistorico(unittest.TestCase):
    def test_desconto_sem_historico_nao_soma_bonus(self):
        para_comparar = avaliar(dict(BOM, preco=8000, nome="Fone Bluetooth"), {}, "fone")
        com_desconto = avaliar(dict(BOM, preco=8000, desconto=D(40), nome="Fone Bluetooth"), {}, "fone")
        self.assertEqual(com_desconto["nivel"], "provavel")
        self.assertEqual(com_desconto["pontos"], para_comparar["pontos"])
        self.assertFalse(any("Desconto anunciado" in m for m in com_desconto["motivos"]))


class Resumo(unittest.TestCase):
    def test_contagem(self):
        itens = [{"nivel": "verificada"}, {"nivel": "suspeita"}, {"verificacao": {"nivel": "suspeita"}},
                 {"confianca": {"nivel": "provavel"}}, {"nivel": "outro"}, "lixo", {}]
        self.assertEqual(v.resumo_niveis(itens), {"verificada": 1, "provavel": 1, "suspeita": 2})
        self.assertEqual(v.resumo_niveis([]), {"verificada": 0, "provavel": 0, "suspeita": 0})


class ProdutoShopee(unittest.TestCase):
    def test_conversao_do_no(self):
        node = {"itemId": 1, "productName": "Air Fryer 4L", "priceMin": "189.90", "priceMax": "199.90",
                "priceDiscountRate": 20, "ratingStar": "4.9", "sales": 1200, "shopName": "Loja",
                "shopType": [1], "commissionRate": "0.12", "sellerCommissionRate": "0.03",
                "productCatIds": [100636, 100717, 0], "periodEndTime": 1798772399}
        p = v.produto_shopee(node)
        self.assertEqual((p["preco"], p["teto"]), (18990, 19990))
        self.assertEqual(p["desconto"], D(20))
        self.assertEqual(p["comissao"], D("12.00"))
        self.assertEqual(p["comissao_vendedor"], D("3.00"))
        self.assertEqual(p["categorias"], [100636, 100717])
        self.assertEqual(p["fim_comissao"], date(2026, 12, 31))
        r = v.avaliar(p, dias([22990] * 10), "air fryer", HOJE)
        self.assertEqual(r["nivel"], "provavel")
        self.assertIn("opção exata", r["motivos"][0])

    def test_no_vazio(self):
        p = v.produto_shopee({})
        self.assertIsNone(p["preco"])
        self.assertEqual(v.avaliar(p, {}, None, HOJE)["nivel"], "suspeita")


if __name__ == "__main__":
    unittest.main()
