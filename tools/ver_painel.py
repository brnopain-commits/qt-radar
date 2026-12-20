"""Gera painéis de exemplo e confere no Chrome headless (visual + interações).

Uso:  python tools/ver_painel.py [--saida /tmp/qt_painel] [--chrome /usr/bin/google-chrome]

Precisa de `playwright` (pip install playwright) e de um Chrome/Edge instalado. Não faz parte dos
testes do CI: é uma ferramenta de conferência para quem mexe em painel_web.py.
Sai com código 1 se houver erro de JavaScript no console ou se alguma conferência falhar.
"""
import argparse
import asyncio
import base64
from datetime import date, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import painel_web  # noqa: E402

HOJE = date(2026, 12, 20)
MALICIOSO = '</script><script>alert(1)</script> & "aspas" <b>negrito</b>'


def foto(cor, letra):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><rect width="200" height="200" fill="#fff"/>'
           f'<rect x="40" y="40" width="120" height="120" rx="24" fill="{cor}"/>'
           f'<text x="100" y="122" font-size="56" text-anchor="middle" fill="#fff" font-family="sans-serif">{letra}</text></svg>')
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def hist(precos):
    n = len(precos)
    return [[(HOJE - timedelta(days=n - 1 - i)).isoformat(), p] for i, p in enumerate(precos)]


def reais(c):
    return f"R$ {c // 100},{c % 100:02d}"


def item(pos, id_, nome, preco, triagem, tema, base=None, desconto=None, ganho=None, comissao="", nota="4,8",
         vendas=500, img="", h=(), confianca=None, nova=False, variantes=False, loja="Loja Oficial"):
    queda = None if base is None else round(100 * (base - preco) / base, 2)
    pct = lambda n: "" if n is None else (f"{n:.0f}%" if n == int(n) else f"{n:.2f}%".replace(".", ","))
    return {"pos": pos, "id": id_, "nome": nome, "loja": loja, "link": f"https://s.shopee.com.br/ex{id_}",
            "img": img, "preco": preco, "preco_txt": reais(preco), "variantes": variantes,
            "base_txt": "" if base is None else reais(base), "queda": queda, "queda_txt": pct(queda),
            "desconto": desconto, "desconto_txt": pct(desconto), "ganho": ganho,
            "ganho_txt": "" if ganho is None else reais(ganho), "comissao_txt": comissao, "nota_txt": nota,
            "vendas": vendas, "triagem": triagem, "tema": tema, "hist": hist(h), "confianca": confianca,
            "nova": nova}


def exemplo():
    v = {"nivel": "verificada", "motivos": ["Preço 18% abaixo da mediana de 14 dias", "Loja oficial"]}
    s = {"nivel": "suspeita", "motivos": ["Preço 'de' subiu 60% dois dias antes do desconto",
                                          "Desconto anunciado não aparece no histórico"]}
    itens = [
        item(0, 101, "Air fryer 5 L digital com cesto antiaderente e timer", 21990, "Priorizar", "air fryer",
             base=26990, desconto=31, ganho=2199, comissao="10%", vendas=12873, img=foto("#ee4d2d", "A"),
             h=[26990, 27490, 26990, 26490, 26990, 27990, 26990, 26990, 25990, 26990, 26990, 27490, 26990, 21990],
             confianca=v, nova=True),
        item(1, 102, "Smartwatch com GPS, monitor cardíaco e tela AMOLED 1,4 polegada", 18990, "Priorizar",
             "smartwatch", base=22990, ganho=1519, comissao="8%", nota="4,6", vendas=3410, img=foto("#3559e0", "S"),
             h=[22990, 22990, 23990, 22990, 22490, 22990, 22990, 18990], confianca=v),
        item(2, 103, "Fone bluetooth TWS com cancelamento de ruído", 8990, "Conferir desconto", "fone bluetooth",
             desconto=55, ganho=899, comissao="10%", vendas=890, img=foto("#0f9d58", "F"), h=[9490, 9290, 8990],
             confianca={"nivel": "provavel", "motivos": ["Pouco histórico (3 dias)"]}, nova=True),
        item(3, 104, MALICIOSO, 15990, "Sem base", "fone bluetooth", ganho=1199, comissao="7,5%",
             vendas=120, h=[15990]),
        item(4, 105, "Cafeteira elétrica programável 30 xícaras inox", 24990, "Observar", "air fryer",
             base=24490, ganho=1749, comissao="7%", nota="", vendas=0, img=foto("#b7791f", "C"),
             h=[24490, 24990, 23990, 24490, 24490, 24990, 24490, 24990, 24990], variantes=True),
        item(5, 106, "Relógio esportivo à prova d'água 50 m", 9990, "Conferir desconto", "smartwatch",
             desconto=70, ganho=599, comissao="6%", vendas=45, h=[16990, 17990, 9990], confianca=s),
        item(6, 107, "Kit 3 potes herméticos de vidro com tampa", 5990, "Sem base", "air fryer", ganho=479,
             comissao="8%", vendas=2300, img=foto("#8a5cf6", "K"), confianca=None),
        item(7, 108, "Fritadeira sem óleo 3,5 L compacta", 17990, "Observar", "air fryer", base=18490,
             ganho=1439, comissao="8%", vendas=7800, img=foto("#d97706", "F"),
             h=[18490, 18990, 18490, 18290, 18490, 18490, 18990, 17990], nova=True),
        item(8, 109, "Pulseira inteligente com oxímetro", 7990, "Sem base", "smartwatch", ganho=639,
             comissao="8%", vendas=980, img=foto("#14b8a6", "P"), h=[8490, 7990]),
    ]
    return {"versao": "2.2", "plataforma": "Shopee", "demo": False, "hora": "20/12/2026 às 13:05",
            "parcial": False, "intervalo": 0, "queda_min": 10, "itens": itens,
            "motivos": [["nota abaixo de 4,5", 7]], "descartados": 19, "diagnostico": [],
            "titulo": "Ofertas de hoje", "atualizado": "Atualizado às 13:05 · próxima às 19:00",
            "ganhos": {"periodo": "Dezembro de 2026 (até 19/12)", "total_txt": "R$ 412,37", "pedidos": 58,
                       "itens": 71, "aviso": "Valores estimados. A Shopee confirma depois da validação dos pedidos.",
                       "top": [{"nome": "Air fryer 5 L digital", "ganho_txt": "R$ 98,40", "pedidos": 9},
                               {"nome": "Smartwatch com GPS", "ganho_txt": "R$ 61,20", "pedidos": 7},
                               {"nome": MALICIOSO, "ganho_txt": "R$ 12,00", "pedidos": 1}]}}


def vazio():
    return {"versao": "2.2", "plataforma": "Mercado Livre", "demo": False, "hora": "20/12/2026 às 13:05",
            "parcial": False, "intervalo": 30, "queda_min": 10, "itens": [],
            "motivos": [["erro interno da Shopee (10000)", 3], ["nenhum produto acima de R$ 50", 1]],
            "descartados": 0, "ganhos": None,
            "diagnostico": [["Busca simples", False, "erro 10000"], ["Busca com ordem", True, "<ok>"]]}


INIT = """
window.__copias = [];
Object.defineProperty(navigator, 'clipboard', { configurable: true,
  value: { writeText: t => { window.__copias.push(t); return Promise.resolve(); } } });
"""
SEM_STORAGE = """
for (const n of ['localStorage', 'sessionStorage'])
  Object.defineProperty(window, n, { configurable: true, get() { throw new DOMException('bloqueado', 'SecurityError'); } });
"""


class Conferencia:
    def __init__(self):
        self.falhas = []

    def ok(self, cond, msg):
        print(("  ok   " if cond else "  FALHA ") + msg)
        if not cond:
            self.falhas.append(msg)


async def abrir(browser, url, largura, altura, erros, extra_init=""):
    ctx = await browser.new_context(viewport={"width": largura, "height": altura}, device_scale_factor=1)
    page = await ctx.new_page()
    page.on("console", lambda m: erros.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: erros.append(f"pageerror: {e}"))
    page.on("dialog", lambda d: (erros.append(f"dialog inesperado: {d.message}"), asyncio.ensure_future(d.dismiss())))
    await page.add_init_script(INIT + extra_init)
    await page.goto(url)
    await page.wait_for_timeout(300)
    return ctx, page


async def principal(saida, chrome):
    from playwright.async_api import async_playwright
    saida.mkdir(parents=True, exist_ok=True)
    arq, arq_vazio = saida / "Radar.html", saida / "Vazio.html"
    arq.write_text(painel_web.pagina(exemplo()), encoding="utf-8")
    arq_vazio.write_text(painel_web.pagina(vazio()), encoding="utf-8")
    c, erros, fotos = Conferencia(), [], []
    aviso = painel_web.AVISO

    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=chrome, args=["--no-sandbox"])

        # ---------------- computador (1280)
        ctx, page = await abrir(browser, arq.as_uri(), 1280, 900, erros)
        n = lambda: page.locator(".card").count()
        c.ok(await n() == 8, f"8 cartões visíveis com 'Só ofertas reais' (1 suspeita oculta): {await n()}")
        c.ok(await page.locator("#n-suspeitas").inner_text() == "1", "contador de suspeitas = 1")
        c.ok(await page.title() == "QT Radar | Ofertas de hoje", "título personalizado")
        c.ok("próxima às 19:00" in await page.locator(".quando").inner_text(), "texto 'atualizado' no topo")
        c.ok(await page.locator("#ganhos").count() == 1, "bloco de ganhos presente")
        c.ok(MALICIOSO in await page.locator("#ganhos").inner_text(), "nome malicioso aparece como texto nos ganhos")
        c.ok(await page.locator(".card", has_text="</script>").count() == 1, "nome malicioso aparece como texto no cartão")
        c.ok(await page.locator(".card[data-id='101'] svg.spark").count() == 1, "gráfico no item com 14 dias")
        c.ok(await page.locator(".card[data-id='101'] .mediana").count() == 1, "mediana tracejada com 7+ pontos")
        c.ok(await page.locator(".card[data-id='103'] .mediana").count() == 0, "sem mediana com 3 pontos")
        c.ok(await page.locator(".card[data-id='104'] svg").count() == 0, "sem gráfico com 1 ponto")
        c.ok(await page.locator(".card[data-id='101'] .tag.menor").count() == 1, "selo 'Menor preço em N dias'")
        c.ok(await page.locator(".card[data-id='101'] .s-nova").count() == 1, "selo 'Nova'")
        titulo_pt = await page.locator(".card[data-id='101'] .pt title").last.text_content()
        c.ok(titulo_pt == "20/12/2026: R$ 219,90", f"tooltip do último ponto: {titulo_pt!r}")
        await page.screenshot(path=str(saida / "painel_1280.png"), full_page=True)
        fotos.append(saida / "painel_1280.png")

        # Só ofertas reais: desligar mostra a suspeita
        await page.locator("label:has(#so-reais)").click()
        c.ok(await n() == 9 and await page.locator(".card.suspeita").count() == 1, "desligar 'Só ofertas reais' mostra a suspeita")
        await page.locator("label:has(#so-reais)").click()

        # Já postei + desfazer
        await page.locator(".card[data-id='101'] .postei").click()
        post = await page.evaluate("JSON.parse(localStorage.getItem('qtradar.postados'))")
        c.ok(list(post) == ["101"], f"localStorage qtradar.postados = {post}")
        c.ok(await n() == 7, "cartão postado sai da lista (ocultar ligado)")
        c.ok(await page.locator("#n-postados").inner_text() == "1", "postados hoje = 1")
        await page.locator("#toast-acao").click()
        post = await page.evaluate("JSON.parse(localStorage.getItem('qtradar.postados'))")
        c.ok(post == {} and await n() == 8, "Desfazer (toast) devolve o cartão e limpa a marcação")
        await page.locator(".card[data-id='102'] .postei").click()
        await page.locator("label:has(#ocultar-postados)").click()
        c.ok(await page.locator(".card.postado").count() == 1, "com ocultar desligado, o postado aparece esmaecido")
        await page.locator(".card[data-id='102'] .postei").click()
        c.ok(await page.evaluate("JSON.parse(localStorage.getItem('qtradar.postados'))") == {},
             "clicar em '✓ Já postei' desfaz")
        prefs = await page.evaluate("JSON.parse(localStorage.getItem('qtradar.prefs'))")
        c.ok(prefs.get("ocultar") is False, f"preferência 'ocultar' salva: {prefs}")
        await page.locator("label:has(#ocultar-postados)").click()

        # Filtro por tema e "Só novas"
        await page.locator("#temas .chip", has_text="smartwatch").click()
        c.ok(await n() == 2, f"tema smartwatch: 2 cartões (1 suspeita oculta): {await n()}")
        await page.locator("#temas .chip", has_text="Todos os temas").click()
        await page.locator(".nova-chip").click()
        c.ok(await n() == 3, f"Só novas: 3 cartões: {await n()}")
        await page.locator(".nova-chip").click()

        # Modelo da mensagem
        await page.locator("#btn-mensagem").click()
        c.ok(await page.locator("#modal-mensagem").evaluate("d => d.open"), "modal de mensagem abre")
        prev = await page.locator("#previa").inner_text()
        c.ok(prev.rstrip().endswith(aviso), "prévia termina com o aviso")
        await page.screenshot(path=str(saida / "modal_1280.png"))
        fotos.append(saida / "modal_1280.png")
        await page.locator("#modelo").fill("🔥 {nome}\n💰 {preco} · antes {preco_antes}\n🎟️ Cupom: {cupom}\n🛒 {link}")
        await page.locator("#cupom").fill("QUERO10")
        c.ok(await page.locator("#m-faltou").is_visible(), "modal avisa que o aviso vai voltar")
        await page.locator("#m-salvar").click()
        mod = await page.evaluate("JSON.parse(localStorage.getItem('qtradar.modelo'))")
        c.ok(mod.endswith("\n\n" + aviso), "modelo salvo recebe o aviso de volta no final")
        c.ok(await page.evaluate("JSON.parse(localStorage.getItem('qtradar.cupom'))") == "QUERO10", "cupom salvo")

        # Copiar uma
        await page.locator(".card[data-id='101'] .copiar").click()
        await page.wait_for_timeout(100)
        txt = (await page.evaluate("window.__copias"))[-1]
        c.ok(txt.startswith("🔥 Air fryer") and "🎟️ Cupom: QUERO10" in txt and txt.endswith(aviso),
             "mensagem copiada usa o modelo, o cupom e termina com o aviso")
        c.ok("antes R$ 269,90" in txt, "marcador {preco_antes} preenchido quando o preço caiu")
        await page.locator(".card[data-id='107'] .copiar").click()
        await page.wait_for_timeout(100)
        txt = (await page.evaluate("window.__copias"))[-1]
        c.ok("antes" not in txt and txt.splitlines()[1] == "💰 R$ 59,90",
             "sem preço de costume, só a parte vazia da linha some")
        c.ok(await page.locator("#toast-acao").inner_text() == "Marcar como já postada", "toast oferece marcar como já postada")

        # Seleção múltipla
        await page.locator(".card[data-id='102'] .sel-item").check()
        await page.locator(".card[data-id='103'] .sel-item").check()
        c.ok(await page.locator("#selbar").is_visible(), "barra de selecionadas aparece")
        await page.screenshot(path=str(saida / "selecao_1280.png"))
        fotos.append(saida / "selecao_1280.png")
        await page.locator("#copiar-sel").click()
        await page.wait_for_timeout(100)
        txt = (await page.evaluate("window.__copias"))[-1]
        partes = txt.split("\n\n")
        c.ok(partes[0].startswith("🔥 Smartwatch") and partes[1].startswith("🔥 Fone") and partes[-1] == aviso
             and txt.count(aviso) == 1, "Copiar selecionadas: 2 mensagens separadas por linha em branco + aviso")
        await page.locator("#toast-acao").click()
        post = await page.evaluate("JSON.parse(localStorage.getItem('qtradar.postados'))")
        c.ok(sorted(post) == ["102", "103"], f"marcar selecionadas como postadas: {sorted(post)}")
        c.ok(not await page.locator("#selbar").is_visible(), "seleção limpa depois de marcar")

        # Top 5 (ignora postados e suspeitas)
        await page.locator("#copiar-top5").click()
        await page.wait_for_timeout(100)
        txt = (await page.evaluate("window.__copias"))[-1]
        c.ok(txt.count("🛒 ") == 5 and "Smartwatch" not in txt and "Relógio esportivo" not in txt,
             "Copiar top 5: 5 mensagens, sem postadas e sem suspeitas")

        # Recarga preserva o estado de sessão
        await page.locator("#busca").fill("fritadeira")
        await page.reload()
        await page.wait_for_timeout(300)
        c.ok(await n() == 1 and await page.locator("#busca").input_value() == "fritadeira",
             "recarregar a página mantém a busca")
        await ctx.close()

        # ---------------- celular (400)
        ctx, page = await abrir(browser, arq.as_uri(), 400, 860, erros)
        largura = await page.evaluate("document.documentElement.scrollWidth")
        c.ok(largura <= 400, f"sem rolagem horizontal no celular (scrollWidth={largura})")
        await page.screenshot(path=str(saida / "painel_400.png"), full_page=True)
        fotos.append(saida / "painel_400.png")
        await page.locator(".card[data-id='101'] .sel-item").check()
        await page.locator(".card[data-id='105'] .copiar").click()
        await page.wait_for_timeout(200)
        await page.screenshot(path=str(saida / "selecao_400.png"))
        fotos.append(saida / "selecao_400.png")
        await page.locator("#btn-mensagem").click()
        await page.screenshot(path=str(saida / "modal_400.png"))
        fotos.append(saida / "modal_400.png")
        await ctx.close()

        # ---------------- sem ofertas + diagnóstico (Mercado Livre)
        ctx, page = await abrir(browser, arq_vazio.as_uri(), 1280, 900, erros)
        c.ok(await page.locator(".card").count() == 0, "painel vazio sem cartões")
        c.ok(await page.locator("#ganhos").count() == 0, "sem bloco de ganhos quando ganhos=None")
        await page.screenshot(path=str(saida / "vazio_1280.png"), full_page=True)
        fotos.append(saida / "vazio_1280.png")
        await ctx.close()

        # ---------------- navegador que recusa localStorage
        ctx, page = await abrir(browser, arq.as_uri(), 1280, 900, erros, SEM_STORAGE)
        c.ok(await page.locator(".card").count() == 8, "sem localStorage: painel desenha normalmente")
        await page.locator(".card[data-id='101'] .postei").click()
        c.ok(await page.locator(".card").count() == 7 and "não deixou salvar" in await page.locator("#toast-txt").inner_text(),
             "sem localStorage: 'Já postei' funciona na memória e avisa")
        await ctx.close()
        await browser.close()

    c.ok(not erros, "nenhum erro de JavaScript no console" + ("".join("\n      " + e for e in erros)))
    print("\nImagens:")
    for f in fotos:
        print("  " + str(f))
    if c.falhas:
        print(f"\n{len(c.falhas)} conferência(s) falharam.")
        return 1
    print("\nTudo certo.")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--saida", type=Path, default=Path("/tmp/qt_painel"))
    ap.add_argument("--chrome", default="/usr/bin/google-chrome")
    a = ap.parse_args()
    sys.exit(asyncio.run(principal(a.saida, a.chrome)))
