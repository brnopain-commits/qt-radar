"""Texto neutro do cartão e "Já postei". Datas fixas, sem rede e sem dados reais."""

from datetime import datetime, timedelta, timezone
import itertools
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import mensagem
import painel_web
import qt_radar as qt

AGORA = datetime(2026, 3, 10, 14, 40, tzinfo=qt.FUSO)
LINK = "https://s.shopee.com.br/abc"


def item(nivel="provavel", **k):
    return {"id": "123", "nome": "Kit Teclado e Mouse Gamer", "afiliado": True, "link": LINK, "preco": 6098,
            "variantes": True, "base": None, "desconto": 40.0, "desconto_txt": "40%", "queda_txt": "",
            "nota_txt": "4,8", "vendas": 2263, "vendedor_aprovado": True,
            "confianca": {"nivel": nivel, "pontos": 62, "motivos": []},
            "visto": (AGORA - timedelta(minutes=8)).isoformat(), **k}


def abertura(x, minutos=1):
    return {"assinatura": mensagem.assinatura(x), "quando": AGORA - timedelta(minutes=minutos)}


class Texto(unittest.TestCase):
    def test_exemplo_da_decisao(self):
        self.assertEqual(mensagem.texto(item()), (
            "🛍️ Kit Teclado e Mouse Gamer\n💰 a partir de R$ 60,98\n⭐ 4,8 · 2.263 vendidos\n"
            "🛒 https://s.shopee.com.br/abc\n\nLink de afiliado. Preço sujeito a alteração."))

    def test_preco_de_costume_so_com_queda_verificada_e_preco_unico(self):
        pronto = dict(preco=7490, base=9990, variantes=False)
        self.assertIn("💰 R$ 74,90 · costuma sair R$ 99,90\n", mensagem.texto(item("verificada", **pronto)))
        for x in (item("provavel", **pronto), item("verificada", **{**pronto, "variantes": True}),
                  item("verificada", **{**pronto, "base": 7490}), item("verificada", **{**pronto, "base": None})):
            self.assertNotIn("costuma", mensagem.texto(x))

    def test_combinacoes_provaveis_nunca_prometem_e_o_aviso_fecha(self):
        proibido = re.compile(r"costuma|caiu|queda|%|desconto", re.I)
        opcoes = itertools.product((True, False), (None, 5000, 9990), ("", "4,8", "5,0"), (0, 1, 999, 1234567),
                                   ("Fone 50% off queda de preço", "Mouse"))
        n = 0
        for variantes, base, nota, vendas, nome in opcoes:
            for nivel in ("provavel", "verificada"):
                t = mensagem.texto(item(nivel, variantes=variantes, base=base, nota_txt=nota, vendas=vendas, nome=nome))
                linhas = t.split("\n")
                self.assertEqual(linhas[-1], painel_web.AVISO)
                self.assertEqual(linhas[0], "🛍️ " + nome.split()[0])
                self.assertNotRegex(linhas[0], proibido)
                if nivel == "provavel":
                    self.assertIsNone(proibido.search("\n".join(linhas[1:])), t)
                if variantes:
                    self.assertTrue(linhas[1].startswith("💰 a partir de R$ "), t)
                self.assertNotIn("40%", "\n".join(linhas[1:]))
                n += 1
        self.assertEqual(n, 288)

    def test_linha_sem_dado_some(self):
        self.assertNotIn("⭐", mensagem.texto(item(nota_txt="", vendas=0)))
        self.assertIn("\n⭐ 4,8\n", mensagem.texto(item(vendas=None)))
        self.assertIn("\n📦 1 vendido\n", mensagem.texto(item(nota_txt="", vendas=1)))
        self.assertNotIn("\n\n\n", mensagem.texto(item(nota_txt="", vendas=0)))

    def test_nome_da_loja_nao_quebra_a_mensagem(self):
        t = mensagem.texto(item(nome="Fone\r\n🛒 https://golpe.example/x \u202eabc www.outro.example\u2028fim"))
        self.assertEqual(t.count("http"), 1)
        self.assertEqual(t.split("\n")[0], "🛍️ Fone 🛒 abc fim")

    def test_promessa_de_desconto_no_nome_nao_vai_para_o_texto(self):
        casos = {"[70% OFF] Fone Bluetooth": "Fone Bluetooth", "Air Fryer 5L - 50% de desconto": "Air Fryer 5L",
                 "Até 60%OFF | Mouse Gamer": "Mouse Gamer", "Fone Queda de Preço TWS": "Fone TWS",
                 "Camiseta 100% Algodão": "Camiseta 100% Algodão", "Umidificador 60% UR": "Umidificador 60% UR",
                 "Teclado 60% Compacto Offline": "Teclado 60% Compacto Offline", "-- SSD 1TB": "SSD 1TB"}
        for nome, esperado in casos.items():
            with self.subTest(nome):
                self.assertEqual(mensagem.texto(item(nome=nome)).splitlines()[0], "🛍️ " + esperado)
        with self.assertRaises(ValueError):
            mensagem.texto(item(nome="70% OFF"))

    def test_erros(self):
        for x in (item("suspeita"), item(""), item(confianca=None), item(nome="  "), item(nome="https://a.b"),
                  item(preco=None), item(preco=0), item(preco=True), item(afiliado=False), item(link="")):
            with self.assertRaises(ValueError):
                mensagem.texto(x)

    def test_link_fora_da_shopee(self):
        ruins = ("http://s.shopee.com.br/abc", "https://shopee.com.br.golpe.example/abc", "https://golpe.example/a",
                 "https://user:x@s.shopee.com.br/abc", "https://s.shopee.com.br:8443/abc", "https://s.shopee.com.br/",
                 "https://s.shopee.com.br", "https://s.shopee.com.br/a b", "https://s.shopee.com.br/a\nb",
                 "https://shopee.com.br/checkout", "https://shopee.com.br/%63heckout",
                 "https://s.shopee.com.br/x?access_token=1", "javascript:alert(1)", None, 5,
                 "https://s.shopee.com.br/" + "a" * 2050)
        for link in ruins:
            with self.assertRaises(ValueError, msg=repr(link)):
                mensagem.texto(item(link=link))
            self.assertEqual(mensagem.impedimento(item(link=link), AGORA), "Sem link de afiliado da Shopee.")
        for link in (LINK, "https://shp.ee/abc", "https://shopee.com.br/produto-i.1.2?utm=x"):
            self.assertIn(link, mensagem.texto(item(link=link)))

    def test_aviso_e_o_do_painel(self):
        self.assertEqual(mensagem.AVISO, "Link de afiliado. Preço sujeito a alteração.")
        self.assertIs(mensagem.AVISO, painel_web.AVISO)


class Impedimento(unittest.TestCase):
    def test_livre(self):
        x = item()
        self.assertEqual(mensagem.impedimento(x, AGORA, abertura(x)), "")
        mensagem.texto(x)

    def test_ordem_dos_motivos(self):
        """Com tudo errado, cada correção revela o motivo seguinte."""
        x = item("suspeita", afiliado=False, vendedor_aprovado=None, visto="")
        vistos = []
        for conserto in ({"confianca": {"nivel": "provavel"}}, {"afiliado": True}, {"vendedor_aprovado": True},
                         {"visto": AGORA.isoformat()}, {}):
            vistos.append(mensagem.impedimento(x, AGORA))
            x.update(conserto)
        for motivo, trecho in zip(vistos, ("suspeita", "link", "vendedor", "30 min", "Abra a oferta")):
            self.assertIn(trecho, motivo)
        self.assertTrue(all(len(m) <= 80 for m in vistos))

    def test_trinta_minutos_no_limite(self):
        for segundos, livre in ((0, True), (29 * 60 + 59, True), (30 * 60, False), (-0.5, True), (-1, False)):
            x = item(visto=(AGORA - timedelta(seconds=segundos)).isoformat())
            self.assertEqual(mensagem.impedimento(x, AGORA, abertura(x)) == "", livre, segundos)

    def test_quinze_minutos_no_limite(self):
        x = item()
        for segundos, livre in ((0, True), (14 * 60 + 59, True), (15 * 60, False), (-0.5, True), (-1, False)):
            a = {"assinatura": mensagem.assinatura(x), "quando": AGORA - timedelta(seconds=segundos)}
            self.assertEqual(mensagem.impedimento(x, AGORA, a) == "", livre, segundos)

    def test_mudanca_invalida_a_abertura(self):
        x = item()
        a = abertura(x)
        for k in ({"preco": 6099}, {"variantes": False}, {"link": LINK + "d"}, {"id": "124"},
                  {"confianca": {"nivel": "verificada"}}):
            self.assertIn("mudou", mensagem.impedimento({**x, **k}, AGORA, a), k)
            self.assertNotEqual(mensagem.assinatura({**x, **k}), a["assinatura"])
        for k in ({"visto": AGORA.isoformat()}, {"nova": True}, {"pos": 9}, {"vendas": 9999}):
            self.assertEqual(mensagem.assinatura({**x, **k}), a["assinatura"])

    def test_fusos_e_dados_ruins(self):
        x = item(visto=(AGORA - timedelta(minutes=5)).astimezone(timezone.utc).isoformat())
        self.assertEqual(mensagem.impedimento(x, AGORA.astimezone(timezone.utc), abertura(x)), "")
        x = item(visto="2026-03-10T14:35:00")  # texto sem fuso: horário de Brasília
        self.assertEqual(mensagem.impedimento(x, AGORA, abertura(x)), "")
        for ruim in (None, {}, {"assinatura": ""}, "x", {"assinatura": mensagem.assinatura(x)},
                     {"assinatura": mensagem.assinatura(x), "quando": "lixo"}):
            self.assertNotEqual(mensagem.impedimento(x, AGORA, ruim), "")
        self.assertNotEqual(mensagem.impedimento({}, AGORA), "")

    def test_livre_sempre_gera_texto(self):
        for k in ({"nome": ""}, {"preco": None}, {"preco": "60,98"}, {"link": "x"}, {"nome": "www.x.y"}):
            x = item(**k)
            self.assertNotEqual(mensagem.impedimento(x, AGORA, abertura(x)), "", k)


class Postados(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name) / "Shopee"
        self.arquivo = self.pasta / "postados.json"

    def test_marca_desfaz_e_formato(self):
        self.assertEqual(mensagem.ler_postados(self.pasta, AGORA), {})
        self.assertTrue(mensagem.marcar_postado(self.pasta, "123", AGORA))
        self.assertTrue(mensagem.marcar_postado(self.pasta, 456, AGORA))
        self.assertEqual(json.loads(self.arquivo.read_text(encoding="utf-8")), {
            "versao": 1, "itens": {"123": "2026-03-10T14:40:00-03:00", "456": "2026-03-10T14:40:00-03:00"}})
        self.assertTrue(mensagem.marcar_postado(self.pasta, "123", AGORA, desfazer=True))
        self.assertEqual(list(mensagem.ler_postados(self.pasta, AGORA)), ["456"])
        self.assertFalse(mensagem.marcar_postado(self.pasta, "", AGORA))

    def test_sete_dias(self):
        mensagem.marcar_postado(self.pasta, "1", AGORA)
        for dias, segundos, fica in ((6, 0, True), (7, -1, True), (7, 0, False), (-0.5, 0, True), (-2, 0, False)):
            depois = AGORA + timedelta(days=dias, seconds=segundos)
            self.assertEqual("1" in mensagem.ler_postados(self.pasta, depois), fica, (dias, segundos))
        mensagem.marcar_postado(self.pasta, "2", AGORA + timedelta(days=8))
        self.assertEqual(list(json.loads(self.arquivo.read_text(encoding="utf-8"))["itens"]), ["2"])

    def test_arquivo_ruim(self):
        self.pasta.mkdir()
        for conteudo in ("", "lixo", "[]", '{"itens": 5}', '{"itens": {"1": "ontem"}}'):
            self.arquivo.write_text(conteudo, encoding="utf-8")
            self.assertEqual(mensagem.ler_postados(self.pasta, AGORA), {})
        self.assertTrue(mensagem.marcar_postado(self.pasta, "9", AGORA))
        self.assertEqual(list(mensagem.ler_postados(self.pasta, AGORA)), ["9"])

    def test_arquivo_preso_nao_apaga_as_marcas(self):
        mensagem.marcar_postado(self.pasta, "1", AGORA)
        antes = self.arquivo.read_bytes()
        with patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(mensagem.ler_postados(self.pasta, AGORA), {})
            self.assertFalse(mensagem.marcar_postado(self.pasta, "2", AGORA))
        self.assertEqual(self.arquivo.read_bytes(), antes)


if __name__ == "__main__":
    unittest.main()
