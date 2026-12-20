"""Painel HTML do QT Radar. Só desenha: recebe um dicionário pronto e devolve a página.

Contrato de `dados` (montado em qt_radar.dados_painel):
  versao, plataforma, demo, hora, parcial, intervalo, queda_min
  itens: [{pos, id, nome, loja, link, img, preco, preco_txt, variantes, base_txt, queda, queda_txt,
           desconto, desconto_txt, ganho, ganho_txt, comissao_txt, nota_txt, vendas, triagem,
           tema, hist: [["AAAA-MM-DD", centavos], ...]}]
  motivos: [[texto, quantidade], ...]   descartados: int
  diagnostico: [[nome, ok, detalhe], ...]
  ganhos: None ou {"periodo", "total_txt", "pedidos", "itens", "top": [{"nome", "ganho_txt", "pedidos"}],
                   "aviso"}  (ver ganhos.py)
"""
from html import escape
import json


def json_html(dados):
    """JSON seguro para ir dentro de <script>."""
    return (json.dumps(dados, ensure_ascii=False).replace("<", "\\u003c")
            .replace(">", "\\u003e").replace("&", "\\u0026"))


PAINEL_CSS = """
:root{--cor:#ee4d2d;--cor2:#ff7337;--tinta:#1d2433;--suave:#667085;--fundo:#f5f6fa;--linha:#e7e9f0;
--verde:#0f9d58;--azul:#3559e0;--ambar:#b7791f}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;font:15px/1.45 "Segoe UI",system-ui,sans-serif;color:var(--tinta);background:var(--fundo)}
header{background:linear-gradient(120deg,var(--cor),var(--cor2));color:#fff;padding:22px 28px 70px}
.topo{max-width:1240px;margin:auto;display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:flex-end}
.marca{font-weight:700;letter-spacing:.04em;opacity:.9;font-size:13px}h1{margin:4px 0 0;font-size:26px}
.quando{opacity:.92;font-size:14px}main{max-width:1240px;margin:-52px auto 40px;padding:0 20px}
.numeros{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.num{background:#fff;border-radius:14px;padding:14px 16px;box-shadow:0 2px 10px #1d243314}
.num b{display:block;font-size:24px}.num span{color:var(--suave);font-size:13px}
.barra{position:sticky;top:0;z-index:5;background:var(--fundo);padding:14px 0;display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.chip{border:1px solid var(--linha);background:#fff;border-radius:99px;padding:7px 14px;cursor:pointer;font:inherit;color:var(--tinta)}
.chip.ativo{background:var(--tinta);color:#fff;border-color:var(--tinta)}
.barra input,.barra select{border:1px solid var(--linha);border-radius:10px;padding:8px 12px;font:inherit;background:#fff}
.barra input{flex:1;min-width:180px}
.grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:16px}
.card{background:#fff;border-radius:16px;overflow:hidden;box-shadow:0 2px 10px #1d243312;display:flex;flex-direction:column}
.foto{position:relative;aspect-ratio:1/1;background:#f0f1f5;display:flex;align-items:center;justify-content:center;font-size:44px;color:#c3c8d4}
.foto img{width:100%;height:100%;object-fit:cover}
.selo{position:absolute;top:10px;left:10px;border-radius:99px;padding:4px 10px;font-size:12px;font-weight:700;color:#fff}
.s-Priorizar{background:var(--verde)}.s-Conferir{background:var(--ambar)}.s-Observar{background:var(--azul)}.s-Sem{background:#8a93a6}
.desc{position:absolute;top:10px;right:10px;background:#fff;color:var(--cor);border-radius:8px;padding:3px 8px;font-weight:700;font-size:13px}
.corpo{padding:14px;display:flex;flex-direction:column;gap:6px;flex:1}
.nome{font-weight:600;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:42px}
.loja{color:var(--suave);font-size:13px}.preco{font-size:22px;font-weight:700}
.preco small{font-size:13px;color:var(--suave);font-weight:400;margin-left:6px}
.linha{display:flex;gap:8px;flex-wrap:wrap;font-size:13px;color:var(--suave)}
.tag{background:#f2f4f8;border-radius:7px;padding:2px 8px}.tag.queda{background:#e6f6ee;color:var(--verde);font-weight:600}
.tag.ganho{background:#fff1ec;color:var(--cor);font-weight:600}
.acoes{display:flex;gap:8px;margin-top:auto;padding-top:8px}
.acoes a,.acoes button{flex:1;text-align:center;border-radius:10px;padding:9px;font:inherit;font-weight:600;cursor:pointer;text-decoration:none}
.acoes a{border:1px solid var(--linha);color:var(--tinta);background:#fff;display:flex;align-items:center;justify-content:center}
.acoes button{border:0;background:var(--cor);color:#fff}.acoes button:disabled{background:#c9ced9;cursor:default}
.aviso{background:#fff;border-left:5px solid var(--ambar);border-radius:12px;padding:16px 18px;margin:16px 0;box-shadow:0 2px 10px #1d243310}
.aviso h2{margin:0 0 6px;font-size:17px}.aviso ul{margin:8px 0 0;padding-left:20px}
.ok{color:var(--verde);font-weight:600}.erro{color:#c0392b;font-weight:600}
.vazio{grid-column:1/-1;text-align:center;color:var(--suave);padding:40px}
details{margin-top:24px;color:var(--suave);font-size:13px}footer{color:var(--suave);font-size:13px;margin-top:18px}
.toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%);background:var(--tinta);color:#fff;padding:10px 18px;border-radius:99px;opacity:0;transition:.25s;pointer-events:none}
.toast.on{opacity:1}
"""

PAINEL_JS = r"""
const D = JSON.parse(document.getElementById('dados').textContent);
const $ = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
let filtro = 'Todos', busca = '', ordem = 'padrao';
function mensagem(x) {
  const l = ['🔥 ' + x.nome, '💰 ' + x.preco_txt + (x.base_txt ? '  (costuma sair ' + x.base_txt + ')' : '')];
  const extra = [x.nota_txt ? '⭐ ' + x.nota_txt : '', x.vendas ? x.vendas + ' vendidos' : ''].filter(Boolean).join(' · ');
  if (extra) l.push(extra);
  l.push('🛒 ' + x.link, '', 'Link de afiliado. Preço sujeito a alteração.');
  return l.join('\n');
}
function avisar(t) { const e = document.getElementById('toast'); e.textContent = t; e.classList.add('on'); setTimeout(() => e.classList.remove('on'), 1800); }
async function copiar(txt) {
  try { await navigator.clipboard.writeText(txt); }
  catch (e) { const a = $('textarea'); a.value = txt; document.body.append(a); a.select(); document.execCommand('copy'); a.remove(); }
  avisar('Mensagem copiada. Cole no WhatsApp.');
}
function card(x) {
  const c = $('article', 'card'), f = $('div', 'foto');
  if (x.img) { const i = $('img'); i.src = x.img; i.alt = ''; i.loading = 'lazy'; i.referrerPolicy = 'no-referrer'; i.onerror = () => i.remove(); f.append(i); }
  else f.append('🛍️');
  f.append($('span', 'selo s-' + x.triagem.split(' ')[0], x.triagem));
  if (x.desconto_txt) f.append($('span', 'desc', '-' + x.desconto_txt));
  const b = $('div', 'corpo');
  b.append($('div', 'nome', x.nome), $('div', 'loja', x.loja));
  const p = $('div', 'preco', x.preco_txt); if (x.variantes) p.append($('small', null, 'a partir de')); b.append(p);
  const l = $('div', 'linha');
  if (x.queda_txt) l.append($('span', 'tag queda', '▼ ' + x.queda_txt + ' vs ' + x.base_txt));
  if (x.ganho_txt) l.append($('span', 'tag ganho', 'Você ganha ' + x.ganho_txt + (x.comissao_txt ? ' (' + x.comissao_txt + ')' : '')));
  if (x.nota_txt) l.append($('span', 'tag', '⭐ ' + x.nota_txt));
  if (x.vendas) l.append($('span', 'tag', x.vendas + ' vendidos'));
  b.append(l);
  const a = $('div', 'acoes');
  if (x.link) { const k = $('a', null, 'Abrir'); k.href = x.link; k.target = '_blank'; k.rel = 'noopener noreferrer'; a.append(k); }
  const btn = $('button', null, 'Copiar mensagem'); btn.disabled = !x.link;
  btn.title = x.link ? 'Texto pronto para WhatsApp, com aviso de link de afiliado' : 'Sem link nesta demonstração';
  btn.onclick = () => copiar(mensagem(x)); a.append(btn); b.append(a);
  c.append(f, b); return c;
}
const ORD = {
  padrao: (a, b) => a.pos - b.pos,
  queda: (a, b) => (b.queda ?? -1e9) - (a.queda ?? -1e9),
  ganho: (a, b) => (b.ganho ?? -1) - (a.ganho ?? -1),
  desconto: (a, b) => (b.desconto ?? -1) - (a.desconto ?? -1),
  preco: (a, b) => a.preco - b.preco,
  vendas: (a, b) => (b.vendas ?? 0) - (a.vendas ?? 0)
};
function desenhar() {
  const g = document.getElementById('grade'); g.replaceChildren();
  const lista = D.itens.filter(x => (filtro === 'Todos' || x.triagem === filtro) &&
    (!busca || (x.nome + ' ' + x.loja).toLowerCase().includes(busca))).sort(ORD[ordem]);
  lista.forEach(x => g.append(card(x)));
  if (!lista.length) g.append($('div', 'vazio', D.itens.length ? 'Nada com esse filtro.' : 'Nenhuma oferta nesta rodada.'));
}
function iniciar() {
  const ch = document.getElementById('chips');
  ['Todos', 'Priorizar', 'Conferir desconto', 'Observar', 'Sem base'].forEach(n => {
    const q = n === 'Todos' ? D.itens.length : D.itens.filter(x => x.triagem === n).length;
    if (n !== 'Todos' && !q) return;
    const b = $('button', 'chip' + (n === filtro ? ' ativo' : ''), n + ' · ' + q);
    b.onclick = () => { filtro = n; ch.querySelectorAll('.chip').forEach(e => e.classList.remove('ativo')); b.classList.add('ativo'); desenhar(); };
    ch.append(b);
  });
  document.getElementById('busca').oninput = e => { busca = e.target.value.trim().toLowerCase(); desenhar(); };
  document.getElementById('ordem').onchange = e => { ordem = e.target.value; desenhar(); };
  desenhar();
}
iniciar();
"""




def pagina(dados):
    itens = dados["itens"]
    ganhos_validos = [i["ganho"] for i in itens if i["ganho"]]
    prior = sum(1 for i in itens if i["triagem"] == "Priorizar")
    numeros = [(str(len(itens)), "ofertas para revisar"), (str(prior), "com queda real de preço"),
               (max(i["ganho_txt"] for i in itens if i["ganho"] == max(ganhos_validos))
                if ganhos_validos else "—", "maior comissão estimada"),
               (str(dados["descartados"]), "descartadas pelos filtros")]
    num_html = "".join(f'<div class="num"><b>{escape(a)}</b><span>{escape(b)}</span></div>'
                       for a, b in numeros)
    avisos = ""
    if dados["parcial"] or (not itens and dados["motivos"]):
        motivo_txt = "".join(f"<li>{escape(k)}{f' ({n}x)' if n > 1 else ''}</li>" for k, n in dados["motivos"])
        avisos += ('<div class="aviso"><h2>' + ("Busca incompleta" if itens else "Nenhuma oferta encontrada")
                   + "</h2>O que aconteceu:<ul>" + motivo_txt + "</ul></div>")
    if dados["diagnostico"]:
        linhas = "".join(f'<li><span class="{"ok" if ok else "erro"}">{"OK" if ok else "ERRO"}</span> '
                         f"{escape(n)}: {escape(d)}</li>" for n, ok, d in dados["diagnostico"])
        avisos += ('<div class="aviso"><h2>Teste da conexão com a Shopee</h2>'
                   "Se tudo deu ERRO com código 10000, a Shopee está instável ou a sua liberação da API "
                   "ainda não terminou. Tente em alguns minutos e confira no painel de afiliados > Open API "
                   "se o app está ativo.<ul>" + linhas + "</ul></div>")
    plataforma = dados["plataforma"]
    if plataforma == "Shopee":
        nota_link = ("Os links da Shopee já são o seu link de afiliado. O desconto é o anunciado pela loja e "
                     "pode partir de um preço inflado.")
        cores = ""
    else:
        nota_link = "Os links do Mercado Livre não são de afiliado: gere o seu antes de divulgar."
        cores = ":root{--cor:#2d3277;--cor2:#3483fa}"
    titulo = ("Demonstração" if dados["demo"] else plataforma) + f" · {len(itens)} ofertas"
    refresh = '<meta http-equiv="refresh" content="60">' if dados["intervalo"] else ""
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{refresh}
<title>QT Radar | {escape(titulo)}</title><style>{PAINEL_CSS}{cores}</style></head><body>
<header><div class="topo"><div><div class="marca">QT RADAR {escape(dados["versao"])}{' · DADOS FICTÍCIOS' if dados["demo"] else ''}</div>
<h1>{escape(titulo)}</h1></div><div class="quando">Consulta de {escape(dados["hora"])} (Brasília)</div></div></header>
<main><section class="numeros">{num_html}</section>{avisos}
<div class="barra"{' hidden' if not itens else ''}><div id="chips" style="display:flex;gap:8px;flex-wrap:wrap"></div>
<input id="busca" type="search" placeholder="Buscar produto ou loja">
<select id="ordem"><option value="padrao">Ordem sugerida</option><option value="queda">Maior queda</option>
<option value="ganho">Maior comissão</option><option value="desconto">Maior desconto</option>
<option value="preco">Menor preço</option><option value="vendas">Mais vendidos</option></select></div>
<section id="grade" class="grade"></section>
<footer>{escape(nota_link)} Antes de divulgar, confira o preço final com frete e cupom no carrinho.
A mensagem copiada já traz o aviso de link de afiliado. "Priorizar" exige 7 dias de histórico
(queda de {dados["queda_min"]}% ou mais sobre a mediana).</footer></main>
<div id="toast" class="toast"></div>
<script type="application/json" id="dados">{json_html({"itens": itens})}</script>
<script>{PAINEL_JS}</script></body></html>"""
