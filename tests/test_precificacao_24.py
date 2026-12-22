import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from precificacao import Cupom, conferir, main


class Conferencia(unittest.TestCase):
    def cotar(self, **ajustes):
        dados = dict(preco=24900, frete=0, mediana=33900, concorrente=29900,
                     comparavel=True, total=24900)
        return conferir(**(dados | ajustes))

    def test_frete_inverte_resultado(self):
        self.assertEqual(self.cotar().estado, "PREÇO COMPETITIVO")
        r = self.cotar(frete=2500, concorrente=26900, total=27400)
        self.assertEqual((r.estado, r.referencia, r.economia), ("NÃO COMPENSA", 26900, -500))

    def test_pior_cenario_e_limite_de_dez_por_cento(self):
        for valor, esperado in [(9000, "PREÇO COMPETITIVO"), (9001, "NÃO COMPENSA")]:
            r = self.cotar(mediana=10000, preco=valor, total=valor)
            self.assertEqual((r.estado, r.referencia), (esperado, 10000))

    def test_sem_comparacao_ou_sem_frete_nao_aprova(self):
        for chave in ("mediana", "concorrente", "total", "frete", "comparavel"):
            with self.subTest(chave=chave):
                r = self.cotar(**{chave: False if chave == "comparavel" else None})
                self.assertEqual(r.estado, "REVISAR")
                self.assertIsNone(r.economia)

    def test_fantasma_percentual_e_teto(self):
        cupom = Cupom("PROMO", percentual_bp=1000, minimo=19900, teto=2500)
        r = self.cotar(preco=24000, fantasma=1000, cupom=cupom, validado=True, total=22500)
        self.assertEqual((r.estimado, r.economia), (22500, 7400))
        self.assertEqual(cupom.desconto(50000), 2500)

    def test_centavo_arredonda_para_cima(self):
        cupom = Cupom("PROMO", percentual_bp=1000)
        self.assertEqual(cupom.desconto(10005), 1001)
        self.assertEqual(cupom.desconto(10004), 1000)

    def test_minimo_inclusivo_ou_estrito_e_frete_nao_e_parte_do_minimo(self):
        c = Cupom("FIXO", fixo=4000, minimo=19900)
        self.assertEqual(c.desconto(19900), 4000)
        self.assertEqual(Cupom("FIXO", fixo=4000, minimo=19900, acima=True).desconto(19900), 0)
        r = self.cotar(preco=19899, frete=500, total=20399, cupom=c, validado=True)
        self.assertEqual((r.estado, r.desconto_extra), ("REVISAR", 0))

    def test_cupom_exige_confirmacao_e_total_exato(self):
        c = Cupom("TESTE", fixo=1000)
        self.assertEqual(self.cotar(cupom=c, total=23900).estado, "REVISAR")
        self.assertEqual(self.cotar(cupom=c, validado=True, total=23899).estado, "REVISAR")
        self.assertEqual(self.cotar(cupom=c, validado=True, total=23900).estado, "PREÇO COMPETITIVO")

    def test_preco_liquido_nao_desconta_de_novo(self):
        c = Cupom("TESTE", ja_aplicado=True)
        r = self.cotar(cupom=c, validado=True, frete=500, total=25400)
        self.assertEqual((r.desconto_extra, r.estimado, r.economia), (0, 25400, 4500))
        self.assertEqual(self.cotar(cupom=c).estado, "REVISAR")

    def test_desconto_total_nao_vira_oferta_gratis(self):
        r = self.cotar(cupom=Cupom("TESTE", fixo=24900), frete=1000, total=1000, validado=True)
        self.assertEqual(r.estado, "REVISAR")
        self.assertIsNone(r.estimado)

    def test_rejeita_dados_inconsistentes(self):
        for opcoes in ({"fixo": 0}, {"percentual_bp": 10001}, {"fixo": 500, "percentual_bp": 500},
                        {"fixo": 500, "ja_aplicado": True}, {"ja_aplicado": True, "teto": 100}):
            with self.subTest(opcoes=opcoes), self.assertRaises(ValueError):
                Cupom("TESTE", **opcoes)
        for dados in ({"preco": True}, {"frete": -1}, {"fantasma": -1}, {"total": 1.2},
                      {"mediana": 0}, {"comparavel": "não"}, {"validado": True}):
            with self.subTest(dados=dados), self.assertRaises(ValueError):
                self.cotar(**dados)

    def test_linha_de_comando_aceita_reais(self):
        saida = StringIO()
        with redirect_stdout(saida):
            codigo = main(["--preco", "1.500,00", "--frete", "10.5", "--total", "1360,50", "--mediana", "1900", "--concorrente", "1800", "--comparavel", "--cupom", "TESTE", "--percentual", "10", "--validado"])
        self.assertEqual(codigo, 0)
        self.assertIn("PREÇO COMPETITIVO", saida.getvalue())
        self.assertIn("Economia R$ 439,50", saida.getvalue())

    def test_linha_de_comando_rejeita_entrada_ambigua(self):
        for opcoes in ("--preco 12.345", "--preco NaN", "--preco 0", "--preco 100 --fixo 10",
                        "--preco 50 --cupom EX --ja-aplicado --fixo 10"):
            with self.subTest(opcoes=opcoes), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as e:
                main(opcoes.split())
            self.assertEqual(e.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
