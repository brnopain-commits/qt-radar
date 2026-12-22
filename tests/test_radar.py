"""Testes do QT Radar. Rodar com: python -m unittest discover -s tests -v"""
import hashlib
import io
import json
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qt_radar as qt  # noqa: E402


def rodar(argv):
    with redirect_stdout(io.StringIO()) as out:
        args = qt.ler_argumentos(argv)
        painel = qt.rodada(qt.criar_api(args), args)
    return painel, out.getvalue()


class Resposta:
    def __init__(self, corpo):
        self.corpo = corpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.corpo


class Demo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saida = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_demo_shopee(self):
        painel, out = rodar(["--demo", "--loja", "shopee", "--saida", str(self.saida)])
        self.assertIn("3 para revisar. 1 com queda relevante.", out)
        html = painel.read_text(encoding="utf-8")
        self.assertIn("Air fryer fictícia 4 L", html)
        self.assertIn("R$ 21,99", html)          # comissão de 10% sobre R$ 219,90
        self.assertIn("15,39%", html)            # queda sobre a mediana R$ 259,90
        self.assertIn("Conferir desconto", html)
        self.assertNotIn("s.shopee.com.br/demo", html)  # demo sem links
        prior = (painel.parent / "Priorizar.csv").read_text(encoding="utf-8")
        self.assertEqual(len(prior.strip().splitlines()), 2)

    def test_demo_mercado_livre(self):
        painel, out = rodar(["--demo", "--loja", "mercadolivre", "--saida", str(self.saida)])
        self.assertIn("5 anúncios distintos", out)
        self.assertIn("3 para revisar. 1 com queda relevante.", out)
        html = painel.read_text(encoding="utf-8")
        self.assertIn("R$ 339,00", html)
        self.assertIn("26,55%", html)
        self.assertLess(html.index("Fritadeira"), html.index("Cafeteira"))

    def test_csv_formato(self):
        painel, _ = rodar(["--demo", "--saida", str(self.saida)])
        bruto = (painel.parent / "Revisar.csv").read_bytes()
        self.assertTrue(bruto.startswith("\ufeff".encode("utf-8")))
        linhas = bruto.decode("utf-8-sig").split("\r\n")[:-1]
        self.assertEqual(len(linhas), 4)
        self.assertTrue(all(len(linha.split(";")) == 13 for linha in linhas))
        self.assertEqual(list(self.saida.rglob(".tmp_*")), [])


class Shopee(unittest.TestCase):
    def test_assinatura_e_requisicao(self):
        api = qt.Shopee("18000000001", "SEGREDO-FALSO-123")
        api.pausa = 0
        enviado = {}

        def abrir(req, timeout):
            enviado["req"] = req
            return Resposta(json.dumps({"data": qt.shopee_simular("")}).encode())

        api.http = mock.Mock(open=abrir)
        with mock.patch.object(qt.time, "time", return_value=1766232000):
            dados = api(qt.shopee_query('keyword:"air fryer"', qt.SHOPEE_CAMPOS))
        self.assertEqual(len(dados["productOfferV2"]["nodes"]), 6)
        req = enviado["req"]
        self.assertEqual(req.full_url, "https://open-api.affiliate.shopee.com.br/graphql")
        self.assertEqual(req.get_method(), "POST")
        corpo = req.data.decode()
        esperado = hashlib.sha256(("18000000001" + "1766232000" + corpo + "SEGREDO-FALSO-123")
                                  .encode()).hexdigest()
        self.assertEqual(req.get_header("Authorization"),
                         f"SHA256 Credential=18000000001, Timestamp=1766232000, Signature={esperado}")
        self.assertNotIn("SEGREDO", corpo)
        self.assertNotIn("SEGREDO", req.full_url)
        self.assertIn("commissionRate", json.loads(corpo)["query"])

    def respostas(self, *bodies):
        api = qt.Shopee("18000000001", "x")
        api.pausa = 0
        fila = [json.dumps(b).encode() for b in bodies]
        api.http = mock.Mock(open=lambda req, timeout: Resposta(fila.pop(0)))
        return api

    def test_acesso_recusado_interrompe_com_parcial(self):
        # 10020/10035 param a rodada, mas como Interromper: o que já foi coletado é salvo.
        for codigo in (10020, 10035):
            with self.subTest(codigo=codigo):
                api = self.respostas({"errors": [{"message": "x", "extensions": {"code": codigo}}]})
                with self.assertRaises(qt.AcessoRecusado) as ctx:
                    api("{x}")
                self.assertIsInstance(ctx.exception, qt.Interromper)
                self.assertNotIsInstance(ctx.exception, qt.Parar)
                self.assertIn(str(codigo), str(ctx.exception))

    def test_limite_espera_e_repete(self):
        api = self.respostas({"errors": [{"message": "rate limit", "extensions": {"code": 10030}}]},
                             {"data": {"ok": 1}})
        with mock.patch.object(qt.time, "sleep"), redirect_stdout(io.StringIO()):
            self.assertEqual(api("{x}"), {"ok": 1})

    def test_erro_10000_tenta_forma_mais_simples(self):
        erro = {"errors": [{"message": "error [10000]: System Error", "extensions": {"code": 10000}}]}
        api = self.respostas(erro, erro, erro, {"data": {"productOfferV2": {"nodes": [{"itemId": 1}]}}})
        enviados = []
        original = api.__call__
        estado = {}
        args = qt.ler_argumentos(["--loja", "shopee"])
        with mock.patch.object(qt.time, "sleep"), redirect_stdout(io.StringIO()), \
             mock.patch.object(qt.Shopee, "__call__", lambda self, q: enviados.append(q) or original(q)):
            nodes = qt.shopee_nodes(api, qt.variantes_busca("air fryer", args), estado)
        self.assertEqual(nodes, [{"itemId": 1}])
        # A forma com ordenação que deu 10000 não se repete: a seguinte com ordenação é pulada.
        self.assertTrue(estado["sem_ordem"])
        self.assertEqual(estado["variante"], 2)
        self.assertIn("commission", enviados[0])
        self.assertNotIn("sortType", enviados[1])
        self.assertIn("shopType", enviados[1])

    def test_erro_10000_em_tudo_interrompe_com_explicacao(self):
        erro = {"errors": [{"message": "System Error", "extensions": {"code": 10000}}]}
        api = self.respostas(*([erro] * 12))
        args = qt.ler_argumentos(["--loja", "shopee", "--tema", "x"])
        with mock.patch.object(qt.time, "sleep"), redirect_stdout(io.StringIO()), \
             self.assertRaises(qt.Interromper) as ctx:
            qt.coletar_shopee(api, args, qt.Counter(), {}, [])
        self.assertIn("não confirma", str(ctx.exception))

    def test_painel_mostra_teste_da_conexao(self):
        class Falha:
            def __call__(self, q):
                raise qt.ErroInterno("erro interno da Shopee (10000)")
        with tempfile.TemporaryDirectory() as d:
            args = qt.ler_argumentos(["--loja", "shopee", "--tema", "x", "--saida", d])
            with redirect_stdout(io.StringIO()):
                painel = qt.rodada(Falha(), args)
            html = painel.read_text(encoding="utf-8")
        self.assertIn("Nenhuma oferta encontrada", html)
        self.assertIn("Teste da conexão com a Shopee", html)
        self.assertEqual(html.count('class="erro">ERRO'), len(qt.SONDAS))

    def test_diagnostico(self):
        erro = {"errors": [{"message": "System Error", "extensions": {"code": 10000}}]}
        ok = {"data": {"productOfferV2": {"nodes": [{"itemId": 1}]}}}
        api = self.respostas(ok, ok, erro, erro, erro, ok, ok)
        with mock.patch.object(qt.time, "sleep"), redirect_stdout(io.StringIO()) as out:
            qt.diagnostico(api)
        texto = out.getvalue()
        self.assertEqual(texto.count("OK  "), 4)
        self.assertIn("ERRO  Busca com ordem", texto)

    def test_credenciais_invalidas(self):
        for app, seg in (("abc", "x"), ("18000000001", ""), ("18000000001", "com espaco")):
            with self.assertRaises(qt.Parar):
                qt.Shopee(app, seg)

    def test_link_shopee(self):
        self.assertTrue(qt.link_shopee("https://s.shopee.com.br/AbC123"))
        self.assertTrue(qt.link_shopee("https://shopee.com.br/produto-i.1.2?af=1"))
        for ruim in ("http://s.shopee.com.br/a", "https://shopee.com.br.evil.com/a",
                     "https://evil.com/shopee.com.br", 'https://s.shopee.com.br/a"onload=1', ""):
            self.assertEqual(qt.link_shopee(ruim), "", ruim)

    def test_comissao(self):
        self.assertEqual(qt.comissao_pct("0.08"), Decimal("8.00"))
        self.assertEqual(qt.comissao_pct("8"), Decimal("8"))
        self.assertIsNone(qt.comissao_pct("abc"))


class Robustez(unittest.TestCase):
    def test_historico_corrompido_vai_para_reserva(self):
        with tempfile.TemporaryDirectory() as d:
            caminho = Path(d) / "minimas.json"
            caminho.write_text("", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(qt.ler_historico(caminho, date(2026, 12, 20)), {})
            self.assertFalse(caminho.exists())
            self.assertEqual(len(list(Path(d).glob("minimas.corrompido-*.json"))), 1)

    def test_historico_v1_convertido(self):
        hoje = date(2026, 12, 20)
        ontem = (hoje - timedelta(days=1)).isoformat()
        with tempfile.TemporaryDirectory() as d:
            caminho = Path(d) / "minimas.json"
            caminho.write_text(json.dumps({"MLB1:9:MLB77:-": {ontem: 500},
                                           "MLB1:9:-:-": {ontem: 450}}), encoding="utf-8")
            self.assertEqual(qt.ler_historico(caminho, hoje), {"MLB1:9:-": {ontem: 450}})

    def test_falha_de_rede_pula_item_e_depois_interrompe(self):
        api = qt.MercadoLivre("TOKEN")
        api.pausa = 0
        api.http = mock.Mock(open=mock.Mock(side_effect=qt.err.URLError("off")))
        with mock.patch.object(qt.time, "sleep"):
            for _ in range(2):
                with self.assertRaises(qt.SemDados):
                    api("/items/MLB1")
            with self.assertRaises(qt.Interromper):
                api("/items/MLB1")

    def test_piso_aceita_zeros(self):
        for zero in ("0", "0.0", "00", "0,00"):
            self.assertEqual(qt.piso_centavos(zero), 0)
        self.assertEqual(qt.piso_centavos("49,90"), 4990)
        self.assertIsNone(qt.piso_centavos("-1"))

    def test_campo_protege_formula(self):
        self.assertEqual(qt.campo("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(qt.campo('a;b"c\x07'), "a,b'c")

    def test_pasta_do_exe(self):
        with mock.patch.object(qt.sys, "frozen", True, create=True), \
             mock.patch.object(qt.sys, "executable", str(Path(tempfile.gettempdir()) / "QT_Radar.exe")):
            self.assertEqual(qt.pasta_base(), Path(tempfile.gettempdir()).resolve())

    def test_argumentos(self):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            for ruim in (["--limite", "0"], ["--loja", "mercadolivre", "--limite", "30"],
                         ["--intervalo", "2"], ["--categoria", "MLB1"], ["--item", "abc"],
                         ["--loja", "mercadolivre", "--categoria", "123"]):
                with self.assertRaises(SystemExit, msg=ruim):
                    qt.ler_argumentos(ruim)
        args = qt.ler_argumentos(["--loja", "mercadolivre", "--item", "mlb123"])
        self.assertEqual(args.item, ["MLB123"])


class Credenciais(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(qt.os.environ, {"APPDATA": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_asteriscos_apagar_e_colar(self):
        teclas = iter(list("ab") + ["\x08", "\xe0", "K"] + list("XYZ") + ["\r"])
        tela = []
        lido = qt.ler_com_asteriscos("Senha: ", lambda: next(teclas), tela.append)
        self.assertEqual(lido, "aXYZ")
        self.assertNotIn("X", "".join(tela[1:]))
        self.assertEqual("".join(tela).count("*"), 5)

    def test_ctrl_c(self):
        with self.assertRaises(KeyboardInterrupt):
            qt.ler_com_asteriscos("", lambda: "\x03", lambda t: None)

    def test_cofre_ida_e_volta(self):
        def inverter(b):
            return b[::-1]
        caminho = qt.cofre_gravar("18000000001", "SEGREDO", proteger=inverter)
        self.assertNotIn(b"SEGREDO", caminho.read_bytes())
        self.assertEqual(qt.cofre_ler(desproteger=inverter), ("18000000001", "SEGREDO"))
        self.assertTrue(qt.cofre_apagar())
        self.assertIsNone(qt.cofre_ler(desproteger=inverter))

    def test_salva_so_depois_de_funcionar(self):
        api = qt.Shopee("18000000001", "x")
        api.pausa, api.salvar = 0, True
        fila = [json.dumps({"errors": [{"message": "x", "extensions": {"code": 10020}}]}).encode(),
                json.dumps({"data": {"ok": 1}}).encode()]
        api.http = mock.Mock(open=lambda req, timeout: Resposta(fila.pop(0)))
        with mock.patch.object(qt, "cofre_gravar") as gravar, redirect_stdout(io.StringIO()):
            with self.assertRaises(qt.AcessoRecusado):
                api("{x}")
            gravar.assert_not_called()
            api("{x}")
            gravar.assert_called_once_with("18000000001", "x")

    def test_nao_salva_credencial_com_erro_interno(self):
        api = qt.Shopee("18000000001", "x")
        api.pausa, api.salvar = 0, True
        corpo = json.dumps({"errors": [{"message": "System Error", "extensions": {"code": 10000}}]}).encode()
        api.http = mock.Mock(open=lambda req, timeout: Resposta(corpo))
        with mock.patch.object(qt, "cofre_gravar") as gravar, mock.patch.object(qt.time, "sleep"), \
             redirect_stdout(io.StringIO()), self.assertRaises(qt.ErroInterno):
            api("{x}")
        gravar.assert_not_called()

    def test_menu_enter_busca_com_temas_salvos(self):
        with mock.patch("builtins.input", side_effect=["1", "air fryer, cafeteira"]), \
             redirect_stdout(io.StringIO()):
            argv = qt.menu()
        self.assertEqual(argv[:4], ["--loja", "shopee", "--abrir", "--historico"])
        with mock.patch("builtins.input", side_effect=[""]), redirect_stdout(io.StringIO()):
            argv2 = qt.menu()
        self.assertEqual(argv2, argv)
        self.assertIn("cafeteira", argv2)

    def test_dica_quando_senha_salva_foi_trocada(self):
        api = qt.Shopee("18000000001", "x")
        api.pausa, api.origem = 0, "salvo"
        corpo = json.dumps({"errors": [{"message": "x", "extensions": {"code": 10020}}]}).encode()
        api.http = mock.Mock(open=lambda req, timeout: Resposta(corpo))
        with self.assertRaises(qt.AcessoRecusado) as ctx:
            api("{x}")
        self.assertIn("opção 5", str(ctx.exception))

    @unittest.skipUnless(qt.os.name == "nt", "proteção do Windows")
    def test_dpapi_real(self):
        caminho = qt.cofre_gravar("18000000001", "SEGREDO-WINDOWS")
        self.assertNotIn(b"SEGREDO-WINDOWS", caminho.read_bytes())
        self.assertEqual(qt.cofre_ler(), ("18000000001", "SEGREDO-WINDOWS"))


if __name__ == "__main__":
    unittest.main()


class Integracao(unittest.TestCase):
    """Painel do dia, modo automático e selo de oferta real dentro da rodada."""

    def test_acumula_ofertas_do_dia_e_marca_novas(self):
        from datetime import datetime
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "ofertas_hoje.json"
            manha = datetime(2026, 12, 20, 9, 0, tzinfo=qt.FUSO)
            itens, novas = qt.acumular_do_dia(arq, [{"id": "1", "pos": 0}, {"id": "2", "pos": 1}], manha)
            self.assertEqual(novas, 2)
            tarde = datetime(2026, 12, 20, 13, 0, tzinfo=qt.FUSO)
            itens, novas = qt.acumular_do_dia(arq, [{"id": "2", "pos": 0}, {"id": "3", "pos": 1}], tarde)
            self.assertEqual(novas, 1)
            self.assertEqual([i["id"] for i in itens], ["2", "3", "1"])  # vistos agora primeiro
            self.assertTrue(next(i for i in itens if i["id"] == "3")["nova"])
            self.assertEqual(next(i for i in itens if i["id"] == "2")["primeira"], "2026-12-20T09:00-03:00")
            noite = datetime(2026, 12, 20, 23, 30, tzinfo=qt.FUSO)  # o item 1 sumiu há mais de 10 h
            itens, _ = qt.acumular_do_dia(arq, [{"id": "2", "pos": 0}], noite)
            self.assertNotIn("1", [i["id"] for i in itens])
            amanha = datetime(2026, 12, 21, 9, 0, tzinfo=qt.FUSO)  # novo dia recomeça
            itens, novas = qt.acumular_do_dia(arq, [{"id": "2", "pos": 0}], amanha)
            self.assertEqual((len(itens), novas), (1, 1))

    def test_verificacao_com_erro_nao_derruba(self):
        with mock.patch.object(qt.verificacao, "avaliar", side_effect=RuntimeError("x")):
            self.assertEqual(qt.verificar({"id": "1"}, {}, date(2026, 12, 20), "x")["nivel"], "suspeita")

    def test_demo_tem_selo_e_suspeita_fica_fora_do_csv(self):
        with tempfile.TemporaryDirectory() as d:
            args = qt.ler_argumentos(["--demo", "--saida", d])
            with redirect_stdout(io.StringIO()):
                painel = qt.rodada(qt.criar_api(args), args)
            html = painel.read_text(encoding="utf-8")
            self.assertIn('"nivel": "verificada"', html)
            self.assertEqual(args.resumo["suspeitas"], 0)
            self.assertIsNotNone(args.resumo["painel"])

    def test_auto_avisa_so_com_verificada_nova(self):
        args = qt.ler_argumentos(["--loja", "shopee", "--auto"])
        resumos = [{"total": 3, "priorizar": 1, "novas_verificadas": 2, "novas": 2, "plataforma": "Shopee"},
                   {"total": 3, "priorizar": 0, "novas_verificadas": 0, "novas": 3, "plataforma": "Shopee"}]
        for resumo, avisos in zip(resumos, (1, 0)):
            def falsa_rodada(api, a, resumo=resumo):
                a.resumo = dict(resumo, diagnostico=[])
                return Path("Radar.html")
            with mock.patch.object(qt, "criar_api"), mock.patch.object(qt, "rodada", falsa_rodada), \
                 mock.patch.object(qt.rotina, "notificar") as notificar:
                qt.rodada_automatica(args, qt.rotina.log())
            self.assertEqual(notificar.call_count, avisos)

    def test_auto_sem_credenciais_nao_pergunta(self):
        args = qt.ler_argumentos(["--loja", "shopee", "--auto"])
        with mock.patch.dict(qt.os.environ, {"SHOPEE_APP_ID": "", "SHOPEE_APP_SECRET": ""}), \
             mock.patch.object(qt, "cofre_disponivel", return_value=False), \
             mock.patch("builtins.input", side_effect=AssertionError("não pode perguntar")), \
             self.assertRaises(qt.Parar):
            qt.criar_api(args)

    def test_relatorio_de_ganhos_em_cache(self):
        args = qt.ler_argumentos(["--loja", "shopee"])
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()), \
             mock.patch.object(qt.ganhos, "ganhos_do_periodo",
                               return_value={"disponivel": True, "total_txt": "R$ 1,00"}) as consulta:
            qt.relatorio_ganhos(None, args, Path(d))
            qt.relatorio_ganhos(None, args, Path(d))
        self.assertEqual(consulta.call_count, 1)


class Motor(unittest.TestCase):
    """Ranking, snapshot do modo contínuo e códigos de erro. Só respostas simuladas."""
    AGORA = datetime(2026, 12, 20, 21, 0, tzinfo=qt.FUSO)

    def setUp(self):
        perfil = tempfile.TemporaryDirectory()
        self.addCleanup(perfil.cleanup)
        ambiente = mock.patch.dict(qt.os.environ, {"APPDATA": perfil.name})
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def prod(self, nome, nivel="provavel", pontos=50, queda=None, nota=None, vendas=None,
             comissao=None, preco=10000):
        return {"nome": nome, "id": nome, "preco": preco,
                "queda": None if queda is None else Decimal(queda), "desconto": None,
                "nota": None if nota is None else Decimal(nota), "vendas": vendas,
                "comissao": None if comissao is None else Decimal(comissao),
                "confianca": {"nivel": nivel, "pontos": pontos, "motivos": []}, "tema": "x"}

    def test_ranking_queda_verificada_no_topo_depois_confianca_nota_vendas_comissao(self):
        args = qt.ler_argumentos(["--loja", "shopee"])
        itens = [
            self.prod("E", "suspeita", 20, nota="4.9", vendas=9000),
            self.prod("F", "provavel", 60, nota="4.9", vendas=500, comissao="5"),
            self.prod("D", "provavel", 60, nota="4.5", vendas=2000, comissao="9"),
            self.prod("C", "provavel", 60, nota="4.9", vendas=1000, comissao="3"),
            self.prod("G", "provavel", 60, nota="4.9", vendas=1000, comissao="7"),
            self.prod("H", "provavel", 70, nota="4.0", vendas=10, comissao="0"),
            self.prod("B", "verificada", 95, queda="5"),
            self.prod("A", "verificada", 85, queda="25"),
            # Dentro do topo (Priorizar), a queda vem antes da pontuação.
            self.prod("P1", "verificada", 92, queda="12"),
            self.prod("P2", "verificada", 91, queda="45"),
        ]
        ordem = [x["nome"] for x in sorted(itens, key=lambda x: qt.chave_ranking(x, args))]
        self.assertEqual(ordem, ["P2", "A", "P1", "B", "H", "G", "C", "F", "D", "E"])

    def test_snapshot_ok_novas_e_falha_mantem_a_ultima_lista(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()):
            pasta = Path(d)
            args = qt.ler_argumentos(["--loja", "shopee", "--saida", d])
            temas = ["fone", "air fryer", "smartwatch"]
            primeiro = qt.snapshot_shopee(qt.shopee_simular, args, pasta, temas, self.AGORA)
            self.assertEqual(primeiro["estado"], "ok")
            self.assertEqual([i["id"] for i in primeiro["itens"]], ["9001", "9002", "9003"])
            # A primeira leitura de um tema é a base: não há com o que comparar para dizer NOVO.
            # Até a 2.5 toda a primeira lista saía marcada como nova.
            self.assertEqual(primeiro["novas"], 0)
            self.assertNotIn("9004", [i["id"] for i in primeiro["itens"]])
            self.assertEqual(qt.snapshot_shopee(qt.shopee_simular, args, pasta, temas,
                                                self.AGORA)["novas"], 0)

            def falha(query):
                raise qt.ErroInterno("erro interno da Shopee (10000)")
            depois = qt.snapshot_shopee(falha, args, pasta, temas, self.AGORA)
            gravado = qt.ler_snapshot(pasta / qt.SNAPSHOT_ARQUIVO)
        self.assertEqual(depois["estado"], "falhou")
        self.assertEqual(depois["tentativa"]["erro"]["codigo"], "10000")
        self.assertTrue(depois["tentativa"]["hora"])
        self.assertEqual([i["id"] for i in depois["itens"]], ["9001", "9002", "9003"])
        self.assertEqual(depois["gerado_em"], primeiro["gerado_em"])
        self.assertEqual(gravado["estado"], "falhou")
        self.assertEqual(len(gravado["itens"]), 3)
        self.assertFalse(any(i["nova"] for i in gravado["itens"]))

    def test_snapshot_sem_api_nao_inventa_oferta(self):
        with tempfile.TemporaryDirectory() as d, redirect_stdout(io.StringIO()):
            args = qt.ler_argumentos(["--loja", "shopee", "--saida", d])

            def falha(query):
                raise qt.ErroCampos("consulta recusada (10010): revise os campos")
            dados = qt.snapshot_shopee(falha, args, Path(d), ["fone"], self.AGORA)
        self.assertEqual(dados["estado"], "falhou")
        self.assertEqual(dados["itens"], [])
        self.assertEqual(dados["tentativa"]["erro"]["codigo"], "10010")

    def test_item_de_dois_temas_vale_pelo_tema_que_o_nome_confirma(self):
        achado = {"nome": "Fone Bluetooth fictício", "tema": "air fryer", "temas": ["air fryer", "fone"]}
        self.assertEqual(qt._tema_da_oferta(achado), "fone")
        sem_par = {"nome": "Fone Bluetooth", "tema": "air fryer", "temas": ["air fryer"]}
        self.assertEqual(qt._tema_da_oferta(sem_par), "air fryer")

    def test_codigo_de_erro_e_temas_salvos(self):
        self.assertEqual(qt._codigo("A Shopee recusou o acesso (código 10020)."), "10020")
        self.assertEqual(qt._codigo("Limite de consultas da Shopee. Tente mais tarde."), "10030")
        self.assertEqual(qt._codigo("A Shopee recusou o acesso (HTTP 401). Confira."), "HTTP 401")
        self.assertEqual(qt._codigo("Sem conexão estável."), "conexão")
        self.assertEqual(qt.temas_shopee_salvos({"temas_shopee": ["air fryer", "", " "]}), ["air fryer"])
        self.assertEqual(qt.temas_shopee_salvos({}), list(qt.SHOPEE_TEMAS))
