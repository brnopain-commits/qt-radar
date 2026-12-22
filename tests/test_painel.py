"""Testes do painel HTML (painel_web.py). Não precisam de navegador.

Rodar com: python -m unittest tests.test_painel -v
A conferência visual com Chrome headless fica em tools/ver_painel.py.
"""
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import painel_web as pw  # noqa: E402

MALICIOSO = "</script><script>alert(1)</script>"


def item(pos=0, **extra):
    base = {"pos": pos, "id": f"10{pos}", "nome": f"Produto {pos}", "loja": "Loja X",
            "link": f"https://s.shopee.com.br/x{pos}", "img": "", "preco": 21990, "preco_txt": "R$ 219,90",
            "variantes": False, "base_txt": "R$ 259,90", "queda": 15.39, "queda_txt": "15,39%",
            "desconto": 30.0, "desconto_txt": "30%", "ganho": 2199, "ganho_txt": "R$ 21,99",
            "comissao_txt": "10%", "nota_txt": "4,8", "vendas": 1200, "triagem": "Priorizar",
            "tema": "air fryer", "hist": [["2026-12-19", 25990], ["2026-12-20", 21990]]}
    base.update(extra)
    return base


def dados(itens=None, **extra):
    d = {"versao": "2.2", "plataforma": "Shopee", "demo": False, "hora": "20/12/2026 às 13:05",
         "parcial": False, "intervalo": 0, "queda_min": 10, "itens": [item()] if itens is None else itens,
         "motivos": [], "descartados": 3, "diagnostico": [], "ganhos": None}
    d.update(extra)
    return d


def json_embutido(html):
    m = re.search(r'<script type="application/json" id="dados">(.*?)</script>', html, re.S)
    return json.loads(m.group(1))


class Geracao(unittest.TestCase):
    def test_com_itens(self):
        itens = [item(0), item(1, tema="smartwatch", triagem="Observar", queda=-2.0, queda_txt="-2%")]
        html = pw.pagina(dados(itens))
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("Shopee · 2 ofertas", html)
        js = json_embutido(html)
        self.assertEqual(js["itens"], itens)
        self.assertEqual(js["aviso"], pw.AVISO)
        self.assertEqual(js["recarregar"], 0)
        self.assertNotIn('class="barra" hidden', html)
        self.assertIn('<b id="n-postados">0</b><span id="n-postados-rot">postados hoje</span>', html)

    def test_sem_itens(self):
        html = pw.pagina(dados([], motivos=[["nenhum produto acima de R$ 50", 2]]))
        self.assertIn("Nenhuma oferta encontrada", html)
        self.assertIn("nenhum produto acima de R$ 50 (2x)", html)
        self.assertIn('<div class="barra" hidden>', html)
        self.assertEqual(json_embutido(html)["itens"], [])
        self.assertIn("<b>—</b><span>maior comissão estimada</span>", html)

    def test_busca_incompleta(self):
        html = pw.pagina(dados(parcial=True, motivos=[["interrompido", 1]]))
        self.assertIn("Busca incompleta", html)

    def test_com_diagnostico(self):
        diag = [["Busca simples", False, "erro <10000>"], ["Busca com ordem", True, "ok"]]
        html = pw.pagina(dados([], motivos=[["erro", 1]], diagnostico=diag))
        self.assertIn("Teste da conexão com a Shopee", html)
        self.assertEqual(html.count('class="erro">ERRO'), 1)
        self.assertEqual(html.count('class="ok">OK'), 1)
        self.assertIn("erro &lt;10000&gt;", html)

    def test_com_ganhos(self):
        g = {"periodo": "Dezembro de 2026", "total_txt": "R$ 412,37", "pedidos": 58, "itens": 71,
             "top": [{"nome": "Air fryer", "ganho_txt": "R$ 98,40", "pedidos": 9},
                     {"nome": MALICIOSO, "ganho_txt": "R$ 1,00", "pedidos": 1}],
             "aviso": "Valores estimados <ainda>."}
        html = pw.pagina(dados(ganhos=g))
        bloco = html[html.index('<section id="ganhos"'):html.index("</section>", html.index('id="ganhos"'))]
        for trecho in ("Seus ganhos", "Dezembro de 2026", "R$ 412,37", "<b>58</b>", "<b>71</b>",
                       "Air fryer", "R$ 98,40", "9 pedidos", "1 pedido<", "Valores estimados &lt;ainda&gt;."):
            self.assertIn(trecho, bloco)
        self.assertNotIn(MALICIOSO, bloco)
        self.assertIn("&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;", bloco)

    def test_ganhos_none_ou_incompleto(self):
        self.assertNotIn('id="ganhos"', pw.pagina(dados(ganhos=None)))
        d = dados()
        del d["ganhos"]
        self.assertNotIn('id="ganhos"', pw.pagina(d))
        html = pw.pagina(dados(ganhos={"total_txt": "R$ 0,00"}))
        self.assertIn('id="ganhos"', html)
        self.assertNotIn('class="g-aviso"', html)
        self.assertNotIn('class="g-top"', html)

    def test_mercado_livre(self):
        html = pw.pagina(dados(plataforma="Mercado Livre"))
        self.assertIn(":root{--cor:#2d3277;--cor2:#3483fa}", html)
        self.assertIn("não são de afiliado", html)

    def test_recarga_automatica(self):
        html = pw.pagina(dados(intervalo=60))
        self.assertEqual(json_embutido(html)["recarregar"], 60)
        self.assertNotIn('http-equiv="refresh"', html)  # a recarga é pelo JS, que guarda filtros e seleção

    def test_titulo_e_atualizado(self):
        html = pw.pagina(dados(titulo="Ofertas de hoje", atualizado="Atualizado às 13:05 · próxima às 19:00"))
        self.assertIn("<title>QT Radar | Ofertas de hoje</title>", html)
        self.assertIn("<h1>Ofertas de hoje</h1>", html)
        self.assertIn("Atualizado às 13:05 · próxima às 19:00", html)
        self.assertIn("QT RADAR 2.2 · SHOPEE", html)
        html = pw.pagina(dados(titulo="<i>x</i>"))
        self.assertIn("<h1>&lt;i&gt;x&lt;/i&gt;</h1>", html)
        padrao = pw.pagina(dados())
        self.assertIn("<h1>Shopee · 1 ofertas</h1>", padrao)
        self.assertIn("Consulta de 20/12/2026 às 13:05 (Brasília)", padrao)

    def test_confianca_e_novas(self):
        itens = [item(0, confianca={"nivel": "verificada", "motivos": ["queda real"]}, nova=True),
                 item(1, confianca={"nivel": "suspeita", "motivos": ["preço 'de' inflado"]}),
                 item(2, confianca=None), item(3)]
        html = pw.pagina(dados(itens))
        self.assertIn('<b id="n-suspeitas">1</b><span id="n-suspeitas-rot">ocultas por suspeita</span>', html)
        self.assertEqual(json_embutido(html)["itens"][1]["confianca"]["nivel"], "suspeita")
        self.assertIn('id="so-reais" type="checkbox" checked', html)
        self.assertIn('<option value="novas">Novas primeiro</option>', html)
        for js in ("'Queda verificada'", "Para conferir", "Em quarentena", "Só novas", "x.nova === true"):
            self.assertIn(js, pw.PAINEL_JS)


class Seguranca(unittest.TestCase):
    def test_escape_nome_malicioso(self):
        html = pw.pagina(dados([item(0, nome=MALICIOSO, loja="<img src=x onerror=alert(1)>")]))
        self.assertNotIn(MALICIOSO, html)
        self.assertNotIn("<img src=x", html)
        self.assertEqual(html.count("</script>"), 2)  # só o fim do JSON e o fim do código
        self.assertEqual(json_embutido(html)["itens"][0]["nome"], MALICIOSO)

    def test_json_html(self):
        bruto = {"a": "</script>&<!--", "b": "ação"}
        txt = pw.json_html(bruto)
        for c in "<>&":
            self.assertNotIn(c, txt)
        self.assertEqual(json.loads(txt), bruto)

    def test_regras_do_codigo(self):
        js = pw.PAINEL_JS
        for proibido in ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", "new Function", "document.write"):
            self.assertNotIn(proibido, js)
        self.assertIn("rel = 'noopener noreferrer'", js)
        # localStorage e sessionStorage só dentro do objeto `guardar` (com try/catch).
        fora = js.replace("window.sessionStorage : window.localStorage", "")
        self.assertNotIn("localStorage.", fora)
        self.assertNotIn("sessionStorage.", fora)
        self.assertNotRegex(js, r"https?://(?!\[)(?!exemplo\.com)(?!www\.w3\.org/2000/svg)")
        html = pw.pagina(dados())
        self.assertNotRegex(html, r'<(link|script)[^>]+(src|href)=')  # nada externo


class ElementosNovos(unittest.TestCase):
    def setUp(self):
        self.html = pw.pagina(dados([item(0), item(1, tema="smartwatch")]))

    def test_ids(self):
        for i in ("btn-mensagem", "modal-mensagem", "modelo", "cupom", "previa", "m-salvar", "m-padrao",
                  "ocultar-postados", "so-reais", "n-postados", "n-suspeitas", "copiar-top5", "copiar-sel",
                  "postar-sel", "limpar-sel", "selbar", "temas", "chips", "busca", "ordem", "toast-acao", "resumo"):
            self.assertIn(f'id="{i}"', self.html, i)

    def test_ocultar_postados_ligado(self):
        self.assertIn('id="ocultar-postados" type="checkbox" checked', self.html)
        self.assertIn("Ocultar já postados (7 dias)", self.html)

    def test_chaves_de_armazenamento(self):
        self.assertNotIn("qtradar.cupom", pw.PAINEL_JS)
        for k in ("qtradar.postados", "qtradar.modelo24", "qtradar.revisoes24", "qtradar.prefs"):
            self.assertIn(k, pw.PAINEL_JS)

    def test_modelo_e_aviso(self):
        js = pw.PAINEL_JS
        for m in ("nome", "preco", "preco_antes", "queda", "desconto", "nota", "vendas", "loja", "link", "cupom"):
            self.assertIn(m + ":", js)
        self.assertIn("'🔥 {nome}', '💰 {preco} · costuma sair {preco_antes}', '⭐ {nota} · {vendas} vendidos'", js)
        self.assertIn(pw.AVISO, self.html)            # texto fixo do modal
        self.assertIn("function normalizarModelo", js)

    def test_textos_nunca_sugerem_postagem_automatica(self):
        baixo = self.html.lower()
        for frase in ("postar agora", "postagem automática", "postar automaticamente", "enviar para o grupo"):
            self.assertNotIn(frase, baixo)
        self.assertIn("nada é postado sozinho", baixo)
        self.assertIn("Copiar mensagem", pw.PAINEL_JS)

    def test_grafico_sem_biblioteca(self):
        js = pw.PAINEL_JS
        self.assertIn("createElementNS", js)
        self.assertIn("'mediana'", js)
        self.assertIn("pts.length < 2", js)
        self.assertIn("pts.length >= 7", js)


if __name__ == "__main__":
    unittest.main()
