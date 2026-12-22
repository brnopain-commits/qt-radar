"""Testes isolados de integração. Sem dados de conta, agendamento real ou acesso à rede."""
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import entrada_manual as entrada
import qt_radar as qt
import revisao_web


class Fluxo(unittest.TestCase):
    def test_instalacao_sem_conta_nem_conexao(self):
        out = io.StringIO()
        with patch.object(qt, "criar_api", side_effect=AssertionError), \
                patch.object(qt, "cofre_ler", side_effect=AssertionError), \
                patch("urllib.request.OpenerDirector.open", side_effect=AssertionError), redirect_stdout(out):
            qt.executar(["--teste-local"])
        self.assertIn("HTTPS local OK", out.getvalue())

    def test_falta_arquivo_https_tem_orientacao_sem_segredos(self):
        with patch.object(qt, "build_opener", side_effect=FileNotFoundError(2, "ausente")), \
                self.assertRaisesRegex(qt.Parar, "HTTPS") as erro:
            qt.Shopee("1234", "teste-interno")
        self.assertNotIn("teste-interno", str(erro.exception))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pasta = Path(temp.name)
        # O histórico da Shopee tem uma cópia no perfil do Windows: o teste não toca na de verdade.
        perfil = patch.dict(os.environ, {"APPDATA": str(self.pasta / "perfil")})
        perfil.start()
        self.addCleanup(perfil.stop)
        self.agora = datetime(2026, 12, 20, 12, 0, tzinfo=qt.FUSO)
        self.linha = "MLB1234567890;220V;789;Loja teste;Teste;249,99;sim;sim;https://produto.mercadolivre.com.br/MLB-1234567890;20/12/2026 11:55"
        self.csv = self.pasta / "produtos.csv"
        self.gravar(self.linha)

    def gravar(self, linhas):
        self.csv.write_text(";".join(entrada.COLUNAS) + "\n" + linhas + "\n", encoding="utf-8-sig")

    def test_ml_importado_sem_token_ou_rede(self):
        self.gravar(self.linha.replace("20/12/2026 11:55", datetime.now(qt.FUSO).strftime("%d/%m/%Y %H:%M")))
        a = qt.ler_argumentos(["--lista-ml", str(self.csv), "--saida", str(self.pasta)])
        with patch.object(qt, "credencial", side_effect=AssertionError), redirect_stdout(io.StringIO()):
            painel = qt.rodada(qt.criar_api(a), a)
        html = painel.read_text(encoding="utf-8")
        self.assertEqual(painel.parent.name, "MercadoLivreManual")
        self.assertIn("Teste · 220V", html)
        self.assertIn('"afiliado": false', html)
        self.assertIn('"recarregar": 60', html)
        self.assertEqual(a.resumo["priorizar"], 0)

    def test_csv_valido(self):
        d, = entrada.ler_ml(self.csv, self.agora)
        self.assertEqual(d['preco'], 24999)
        self.assertEqual(d['chave'], "manual:MLB1234567890:789:220v")

    def test_csv_recusa_divergencias(self):
        for antes, depois in [("11:55", "11:00"), ("11:55", "13:00"), ("11:55", "11:55?session_id=1"),
                              ("br/MLB-1", "br/MLB-2"), (";sim;sim;", ";sim;nao;"), (";sim;sim;", ";nao;sim;"),
                              ("https://", "http://"), ("br/MLB", "br.evil/MLB"), ("249,99", "1e99")]:
            with self.subTest(antes=antes, depois=depois):
                self.gravar(self.linha.replace(antes, depois))
                with self.assertRaises(ValueError):
                    entrada.ler_ml(self.csv, self.agora)
        self.gravar(self.linha + "\n" + self.linha)
        with self.assertRaises(ValueError):
            entrada.ler_ml(self.csv, self.agora)

    def test_quarentena_quando_desaparece(self):
        p = self.pasta / "hoje.json"
        a = {"id": "1", "ref": "x", "pos": 0, "preco": 35500, "link": "https://meli.la/teste",
             "afiliado": True, "confianca": {"nivel": "verificada"}}
        qt.acumular_do_dia(p, [a], self.agora)
        (i,), n = qt.acumular_do_dia(p, [], self.agora + timedelta(minutes=2))
        self.assertEqual(n, 0)
        self.assertFalse(i["atual"])
        self.assertFalse(i["afiliado"])
        self.assertEqual(i["link"], "")
        self.assertEqual(i["confianca"]["nivel"], "suspeita")

    def test_ignora_minimas_de_outras_variantes(self):
        hist = {"shopee:123": {"2026-12-19": 500}}
        x = {"id": "123", "loja_id": "456", "preco": 120, "teto": 250, "variantes": True}
        qt.preparar_historico(x, hist, self.agora.date(), True)
        self.assertEqual(len(hist), 1)
        self.assertEqual(x["hist"], {})
        x.update(variantes=False, teto=120)
        qt.preparar_historico(x, hist, self.agora.date(), True)
        self.assertEqual(x["hist"], {"2026-12-20": 120})
        self.assertIn("shopee24:456:123", hist)

    def test_paginacao_padrao_do_menu(self):
        with patch("builtins.input", return_value=""), patch.object(qt, "ler_prefs", return_value={}), \
                redirect_stdout(io.StringIO()):
            a = qt.ler_argumentos(qt.menu())
        self.assertEqual((len(a.tema), a.paginas, a.limite), (20, 2, 20))

    def test_consulta_nao_retorna_dados_validos(self):
        api = qt.Shopee("123456", "fake")
        api.salvar = True
        with patch.object(api, "_abrir", return_value=b'{"data":null}'), patch.object(api, "guardar") as g:
            with self.assertRaises(qt.SemDados):
                api("{x}")
            g.assert_not_called()

    def test_ganhos_isolados_por_conta(self):
        a = qt.ler_argumentos([])
        with patch.object(qt.ganhos, "ganhos_do_periodo", return_value={"disponivel": True}) as consultar, \
                redirect_stdout(io.StringIO()):
            for appid in ["1234", "1234", "2345"]:
                qt.relatorio_ganhos(qt.Shopee(appid, "fake"), a, self.pasta)
            self.assertEqual(consultar.call_count, 2)
            self.assertNotIn("2345", json.dumps(list(json.loads((self.pasta / "ganhos.json").read_text()))))

    def test_ganhos_parciais_nao_guardados(self):
        with patch.object(qt.ganhos, "ganhos_do_periodo", return_value={"disponivel": True, "parcial": True}), \
                redirect_stdout(io.StringIO()):
            qt.relatorio_ganhos(None, qt.ler_argumentos([]), self.pasta)
        self.assertFalse((self.pasta / "ganhos.json").exists())

    def test_rodada_sintetica_com_e_sem_selo(self):
        for selo in ([1], []):
            with self.subTest(selo=selo):
                args = qt.ler_argumentos(["--tema","air fryer","--historico","--sem-ganhos","--saida",str(self.pasta)])
                def api(_query, loja=selo):
                    n = qt.shopee_simular("")["productOfferV2"]["nodes"][0]
                    n.update(shopType=loja, productName="Air fryer 4 L", priceDiscountRate=20)
                    return {"productOfferV2": {"nodes": [n]}}
                pasta = self.pasta / "Shopee"
                pasta.mkdir(exist_ok=True)
                datas = {(datetime.now(qt.FUSO).date() - timedelta(days=i)).isoformat(): 27900 for i in range(1,8)}
                (pasta / "minimas.json").write_text(json.dumps({"shopee24:555:9001": datas}))
                with redirect_stdout(io.StringIO()):
                    painel = qt.rodada(api, args)
                data = json.loads(re.search('id="dados">(.*?)</script>', painel.read_text(encoding='utf8'), re.S)[1])
                self.assertEqual(data['itens'][0]['confianca']['nivel'], 'verificada' if selo else 'provavel')
                self.assertEqual(args.resumo["priorizar"], int(bool(selo)))

    def test_modo_automatico_limpa_log(self):
        qt.rotina.registrar_segredo("teste-segredo-local")
        try:
            for texto in ["senha=teste-segredo-local", "Authorization: Bearer teste-segredo-local",
                          "app_secret=teste-segredo-local", "token=teste-segredo-local"]:
                self.assertNotIn("teste-segredo-local", qt.rotina.limpar(texto))
        finally:
            qt.rotina.esquecer_segredos()

    @unittest.skipUnless(shutil.which("node"), "Node necessário apenas para os testes da interface")
    def test_javascript_painel(self):
        # Usa o mesmo JavaScript do executável. Avalia funções puras sem abrir navegador.
        codigo = qt.painel_web.PAINEL_JS
        arquivo = self.pasta / "painel.js"
        arquivo.write_text(codigo, encoding="utf-8")
        subprocess.run(["node", "--check", str(arquivo)], check=True, timeout=15)
        partes = [revisao_web.LOGICA, "const reaisTxt = c => String(c);",
                  Path(__file__).with_name("regras24.cjs").read_text(encoding="utf-8")]
        arquivo.write_text("\n".join(partes), encoding="utf-8")
        r = subprocess.run(["node", str(arquivo)], capture_output=True, timeout=15, env=os.environ.copy())
        self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace"))

