"""Painel HTML do QT Radar. Só desenha: recebe um dicionário pronto e devolve a página.

O painel só MOSTRA ofertas. Ele nunca posta nada sozinho: o afiliado copia a mensagem e cola
onde quiser. "Já postei" é só uma marcação que o próprio afiliado faz, guardada no navegador.

Contrato de `dados` (montado em qt_radar.dados_painel):
  versao, plataforma, demo, hora, parcial, intervalo, queda_min
  itens: [{pos, id, nome, loja, link, img, preco, preco_txt, variantes, base_txt, queda, queda_txt,
           desconto, desconto_txt, ganho, ganho_txt, comissao_txt, nota_txt, vendas, triagem,
           tema, hist: [["AAAA-MM-DD", centavos], ...],
           confianca (opcional): None ou {"nivel": "verificada" | "provavel" | "suspeita",
                                         "motivos": [str, ...]}   (ausente/None = "provavel"),
           nova (opcional): bool  (apareceu desde a última atualização; ausente = False)}]
  motivos: [[texto, quantidade], ...]   descartados: int
  diagnostico: [[nome, ok, detalhe], ...]
  ganhos: None ou {"periodo", "total_txt", "pedidos", "itens", "top": [{"nome", "ganho_txt", "pedidos"}],
                   "aviso"}  (ver ganhos.py)
  titulo (opcional): texto do título, ex. "Ofertas de hoje". Ausente: "<plataforma> · N ofertas".
  atualizado (opcional): texto livre, ex. "Atualizado às 13:05 · próxima às 19:00".

Preferências guardadas no navegador (localStorage, sempre dentro de try/catch):
  qtradar.postados  {id: data ISO}   qtradar.modelo24  texto    qtradar.revisoes24  sessão por item
  qtradar.prefs     {ocultar, reais, ordem}
  qtradar.sessao    (sessionStorage) filtros e seleção, para a recarga automática não perder nada.
"""
from html import escape
import json

import revisao_web

AVISO = "Link de afiliado. Preço sujeito a alteração."


def json_html(dados):
    """JSON seguro para ir dentro de <script>."""
    return (json.dumps(dados, ensure_ascii=False).replace("<", "\\u003c")
            .replace(">", "\\u003e").replace("&", "\\u0026"))


PAINEL_CSS = """
/* QT Radar · cores de interface e cores da plataforma */
:root{
  color-scheme:light;
  --cor:#ad3914;--cor2:#ff8655;
  --tinta:#13353c;--suave:#4d6269;--fundo:#eff4f4;--linha:#d9e4e5;--borda:#839b9e;
  --petroleo:#0d414b;--verde:#07664e;--menta:#def6ec;--azul:#2159a6;--ambar:#88520a;--vermelho:#9f3026;
  --sombra:0 2px 5px #0d363b08,0 6px 18px #0d363b04;
  --largura:1344px;--lateral:clamp(16px,3.2vw,48px);
}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;font:15px/1.5 "Segoe UI",system-ui,sans-serif;font-variant-numeric:tabular-nums;
  color:var(--tinta);background:var(--fundo);overflow-wrap:anywhere}
button,input,select,textarea{font:inherit;color:inherit;accent-color:var(--verde);max-width:100%}
button,select,summary{cursor:pointer}
button,a,input,select,textarea{touch-action:manipulation}
button,a,summary{transition:background-color .14s,border-color .14s,color .14s}
:focus-visible{outline:3px solid #185cb9;outline-offset:3px}
header :focus-visible,.toast :focus-visible{outline-color:#95f0df}
::selection{background:#a9e8d9;color:#10373e}

/* Cabeçalho e indicadores */
header{
  background:repeating-radial-gradient(circle at 76% 240%,transparent 0 72px,#b9efe913 73px 74px),
    linear-gradient(106deg,#082e38,#0c4850);
  color:#fff;padding:27px var(--lateral) 68px;
}
.topo,.numeros,.ganhos,.barra,.grade,.ferramentas,.chips,.m-grade,.m-grade>*,.g-nums>*,.ganhos>*{min-width:0}
.topo{max-width:var(--largura);margin:auto;display:flex;justify-content:space-between;gap:14px;flex-wrap:wrap;align-items:center}
.marca{display:flex;align-items:center;gap:10px;font-weight:700;letter-spacing:.1em;color:#c5f3e7;font-size:12px}
.marca::before{content:"";flex:none;width:22px;height:22px;border-radius:50%;border:1px solid #93ecdb;
  background:radial-gradient(circle,#fff 0 2px,transparent 2.5px 5px,#93ecdb 5px 6px,transparent 6.5px),
    conic-gradient(from 17deg,#5de4ba0a 0deg,#5de4baad 46deg,transparent 47deg)}
.marca::after{content:"";width:8px;height:8px;border-radius:50%;background:var(--cor2);flex:none}
h1{margin:6px 0 0;font-size:clamp(25px,2.35vw,34px);line-height:1.18;letter-spacing:-.025em}
.lado{display:flex;align-items:center;gap:12px 20px;flex-wrap:wrap}
.quando{font-size:14px;color:#dbefef}
.btn-claro{border:1px solid #8ab4b7;background:#ffffff0b;color:#fff;border-radius:9px;
  padding:9px 15px;min-height:42px;font-weight:600}
.btn-claro:hover{background:#ffffff20}
main{max-width:calc(var(--largura) + 2 * var(--lateral));margin:-42px auto 40px;padding:0 var(--lateral)}
.numeros,.ganhos,.card,.aviso,.vazio{background:#fff;border-radius:15px;border:1px solid var(--linha);box-shadow:var(--sombra)}
.numeros{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));padding:17px 0;row-gap:18px}
.num{min-width:0;padding:0 clamp(12px,1.5vw,24px);border-inline-start:1px solid var(--linha)}
.num:first-child{border:0}
.num b{display:block;font-size:clamp(21px,1.95vw,28px);line-height:1.16;letter-spacing:-.025em}
.num span{display:block;color:var(--suave);font-size:13px;line-height:1.32;margin-top:5px}
.num.hoje b,.num:nth-child(2) b{color:var(--verde)}
#n-suspeitas{color:var(--ambar)}
.ganhos{padding:17px 20px;margin-top:14px;display:grid;
  grid-template-columns:minmax(0,1fr) minmax(0,1.2fr);gap:12px 24px}
.g-cab{display:flex;gap:6px 12px;align-items:baseline;flex-wrap:wrap}
.g-cab h2{margin:0;font-size:17px}
.g-periodo,.g-nums span{color:var(--suave);font-size:13px}
.g-nums{display:flex;gap:10px 28px;flex-wrap:wrap;margin-top:12px}
.g-nums b{display:block;font-size:22px;line-height:1.25}
.g-total b{color:var(--verde)}
.g-lista{border-inline-start:1px solid var(--linha);padding-inline-start:24px}
.g-rot,.rot{font-size:12px;color:var(--suave);font-weight:700;text-transform:uppercase;letter-spacing:.06em}
.g-top{list-style:none;margin:4px 0 0;padding:0;font-size:14px;max-height:140px;overflow:auto;scrollbar-width:thin}
.g-top li{display:flex;gap:10px;align-items:baseline;padding:5px 0;border-bottom:1px solid var(--linha)}
.g-top li:last-child{border:0}
.g-n{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.g-top small{color:var(--suave);white-space:nowrap}
.g-top b{white-space:nowrap}
.g-aviso{grid-column:1/-1;margin:0;color:var(--ambar);font-size:13px}

/* Filtros e comandos */
.barra{padding:16px 0 10px;display:flex;flex-direction:column;gap:7px;background:var(--fundo)}
.chips{display:flex;gap:7px;flex-wrap:wrap;align-items:center}
.rot{margin-right:3px}
.chip{border:1px solid #c4d5d5;background:#fff;border-radius:99px;padding:7px 14px;font-size:14px;
  font-weight:600;white-space:normal;line-height:1.28;min-height:36px}
.chip:hover{border-color:var(--petroleo);background:#f6fafa}
.chip.ativo{background:var(--petroleo);color:#fff;border-color:var(--petroleo)}
.chip.nova-chip.ativo{background:var(--azul);border-color:var(--azul)}
#temas{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:thin;scrollbar-color:#89a4a5 transparent;
  padding:6px 5px;margin:-3px -5px;scroll-padding-inline:6px}
#temas>*{flex:none}
#temas .chip{font-size:13px;padding:5px 12px;min-height:32px}
.ferramentas{display:flex;gap:10px 16px;flex-wrap:wrap;align-items:center;margin-top:3px}
.ferramentas input[type=search],.ferramentas select,.campo input,#modelo,
#conferir24 input:not([type=checkbox]),#conferir24 select{
  border:1px solid var(--borda);border-radius:9px;padding:9px 12px;background:#fff;min-width:0;min-height:42px
}
input::placeholder,textarea::placeholder{color:#60757d;opacity:1}
#busca{flex:1 1 260px;min-width:0}
.alternar{display:inline-flex;gap:8px;align-items:center;font-size:14px;font-weight:500;
  cursor:pointer;user-select:none;min-height:36px}
.alternar input{appearance:none;width:38px;height:22px;border-radius:99px;background:#687e82;
  position:relative;cursor:pointer;margin:0;transition:background .15s;flex:none}
.alternar input::after{content:"";position:absolute;top:3px;left:3px;width:16px;height:16px;
  border-radius:50%;background:#fff;transition:left .15s}
.alternar input:checked{background:var(--verde)}
.alternar input:checked::after{left:19px}
.btn,.acoes a,.acoes button,.acoes24 button,button.revisar24{
  border-radius:9px;padding:9px 13px;font-size:14px;line-height:1.32;min-height:42px;
  font-weight:600;border:1px solid #afc2c4;background:#fff;color:var(--tinta);text-decoration:none;
  display:inline-flex;align-items:center;justify-content:center;text-align:center
}
.btn:where(:enabled):hover,.acoes a:hover,.acoes button:where(:enabled):hover,.acoes24 button:where(:enabled):hover{background:#eaf3f3;border-color:var(--petroleo)}
.btn.primario,.acoes .copiar,.acoes24 button[type=submit]{background:var(--verde);border-color:var(--verde);color:#fff}
.btn.primario:enabled:hover,.acoes .copiar:enabled:hover,.acoes24 button[type=submit]:enabled:hover{background:#05513e;border-color:#05513e}
button:disabled,.btn:disabled,.acoes button:disabled,.acoes24 button:disabled{
  background:#edf1f2;color:#586c72;border-color:#d5e1e2;cursor:not-allowed
}
.resumo{font-size:14px;color:var(--suave);margin:1px 0 14px;min-height:21px}
.link-btn{border:0;background:none;color:var(--azul);padding:0;text-decoration:underline;text-underline-offset:3px}
@media (min-width:1060px) and (min-height:800px){
  html{scroll-padding-top:228px}
  .barra{position:sticky;top:0;z-index:5}
}

/* Cartões */
.grade{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,282px),1fr));gap:17px}
.card{position:relative;min-width:0;overflow:hidden;display:flex;flex-direction:column;transition:box-shadow .15s,border-color .15s}
.card:hover,.card:focus-within{border-color:#a9bebe;box-shadow:0 5px 15px #12393d12}
.card.suspeita{border-color:#da918c}
.card.sel{border-color:var(--verde);box-shadow:0 0 0 2px var(--verde)}
.card.postado .foto img{opacity:.65;filter:saturate(.45)}
.foto{isolation:isolate;position:relative;height:clamp(172px,14vw,202px);
  background:linear-gradient(135deg,#f8fafb,#ecf3f4);border-bottom:1px solid #e4ebeb;
  display:flex;align-items:center;justify-content:center;font-size:46px}
.foto img{display:block;width:100%;height:100%;object-fit:contain;background:white}
.selos{position:absolute;top:11px;left:11px;right:66px;display:flex;gap:6px;flex-wrap:wrap;align-items:flex-start}
.selo,.desc,.selo-postado{border-radius:7px;padding:4px 9px;font-size:12px;line-height:1.4;
  font-weight:700;color:#fff;box-shadow:0 1px 4px #173a4021;max-width:100%}
.s-Priorizar{background:var(--verde)}
.s-Conferir{background:var(--ambar)}
.s-Observar{background:var(--azul)}
.s-Sem{background:#4d646d}
.s-nova{background:#fff;color:var(--azul)}
.desc{position:absolute;top:11px;right:11px;background:#fff;color:var(--cor);font-size:13px}
.marcar{position:absolute;left:11px;bottom:11px;width:36px;height:36px;border-radius:9px;
  background:#fff;border:1px solid var(--linha);box-shadow:0 1px 4px #173a4026;
  display:flex;align-items:center;justify-content:center;cursor:pointer}
.marcar input{width:19px;height:19px;margin:0;cursor:pointer}
.selo-postado{position:absolute;right:11px;bottom:11px;background:var(--petroleo);max-width:calc(100% - 72px)}
.corpo{padding:16px;display:flex;flex-direction:column;gap:7px;flex:1;min-width:0}
.conf{display:flex;flex-direction:column;align-items:flex-start;gap:6px;font-size:13px;line-height:1.4;min-width:0;max-width:100%}
.conf b{border-radius:6px;padding:3px 8px;font-weight:700;max-width:100%}
.conf ul{list-style:none;margin:0;padding:0;max-width:100%}
.conf li{color:var(--suave);white-space:normal;overflow-wrap:anywhere}
.conf li+li{margin-top:2px}
.c-verificada b,.tag.queda{background:var(--menta);color:var(--verde)}
.c-provavel b{background:#edf2f5;color:#385564}
.c-suspeita b{background:#fceae8;color:var(--vermelho)}
.c-suspeita li{color:var(--vermelho)}
.nome{font-weight:650;font-size:17px;line-height:1.32;letter-spacing:-.01em}
.loja{color:var(--suave);font-size:13px;margin-top:-3px}
.preco{font-size:26px;line-height:1.24;letter-spacing:-.02em;font-weight:700;display:flex;flex-wrap:wrap;
  align-items:baseline;column-gap:7px;color:var(--petroleo)}
.preco small{font-size:13px;color:var(--suave);font-weight:500;letter-spacing:normal}
.linha{display:flex;gap:5px;flex-wrap:wrap;font-size:13px;color:var(--suave)}
.linha:empty{display:none}
.tag{background:#edf3f4;border-radius:6px;padding:3px 7px;max-width:100%}
.tag.queda{background:var(--menta);font-weight:650}
.tag.ganho{background:#eef3ff;color:#344b89;font-weight:600}
.tag.menor{background:#e3f2f3;color:var(--petroleo);font-weight:600}
.grafico{margin-top:4px}
.spark{display:block;width:100%;height:auto;overflow:visible}
.spark .linha-preco{fill:none;stroke:#166267;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.spark .mediana{stroke:#758a8d;stroke-width:1.2;stroke-dasharray:3 3}
.spark .atual{fill:var(--cor);stroke:#fff;stroke-width:2}
.spark .pt rect{fill:transparent}
.spark .pt circle{fill:var(--tinta);opacity:0}
.spark .pt:hover circle{opacity:1}
.leg{font-size:12px;color:var(--suave);margin-top:2px;display:flex;flex-wrap:wrap;gap:0 5px}
.tracejado{display:inline-block;width:14px;border-top:1.5px dashed #758a8d;vertical-align:middle;margin:0 4px 2px 0}
.acoes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:auto;padding-top:7px}
.acoes a,.acoes button{padding-inline:7px}
.acoes .copiar,.acoes .revisar24,.acoes .status24{grid-column:1/-1}
.acoes .revisar24,button.revisar24{border-color:var(--petroleo);color:var(--petroleo);background:#e7f2f2}
.acoes .revisar24:enabled:hover,button.revisar24:enabled:hover{background:#d7eceb}
.acoes .postei.on{border-color:#8ccbb4;color:var(--verde);background:var(--menta)}

/* Revisão por oferta */
.status24,#aval24{font-size:13px;line-height:1.42;font-weight:600;overflow-wrap:anywhere;
  margin:5px 0 0;padding:9px 11px;border-radius:7px;border-inline-start:3px solid #829ba1;background:#f0f4f5;color:#385665}
.status24.liberada,#aval24.liberada{background:var(--menta);color:var(--verde);border-color:#159671}
.status24.bloqueada,#aval24.bloqueada{background:#fff0ee;color:var(--vermelho);border-color:#c44a3f}
.status24.pendente,#aval24.pendente{background:#fff6e3;color:#72460c;border-color:#bb7c1d}
dialog#revisao24{width:min(710px,calc(100vw - 24px))}
#conferir24{padding:22px;display:grid;gap:14px;grid-template-columns:minmax(0,1fr)}
#conferir24 h2,#conferir24 p{margin:0}
#conferir24 h2{font-size:20px;line-height:1.25}
.grade24,.checks24{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 15px}
.grade24 label{display:flex;flex-direction:column;min-width:0;justify-content:flex-end;gap:5px;font-size:14px;font-weight:600}
.grade24 input,.grade24 select{width:100%;font-size:16px;font-weight:400}
.grade24 label:has(input[type=url]),.grade24 label:only-child{grid-column:1/-1}
.checks24{gap:8px 14px}
.checks24 label{display:flex;align-items:center;gap:9px;cursor:pointer;min-height:40px;font-size:14px;line-height:1.4}
.checks24 input[type=checkbox]{width:19px;height:19px;cursor:pointer;margin:0;flex:none}
#aval24{font-size:14px}
#aval24:empty{display:none}
.acoes24,.m-acoes{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end;align-items:center}
.acoes24{padding-top:12px;border-top:1px solid var(--linha)}
.acoes24 button:disabled,.acoes button.revisar24:disabled,.btn.primario:disabled{background:#edf1f2;color:#586c72;border-color:#d5e1e2}

/* Avisos e seleção */
.aviso{border-left:4px solid var(--ambar);padding:16px 18px;margin:16px 0}
.aviso h2{margin:0 0 6px;font-size:17px}
.aviso ul{margin:8px 0 0;padding-left:20px}
.ok{color:var(--verde);font-weight:600}
.erro{color:var(--vermelho);font-weight:600}
.vazio{grid-column:1/-1;text-align:center;color:var(--suave);padding:38px 18px;display:flex;
  flex-direction:column;gap:12px;align-items:center;border-style:dashed}
details,footer{margin-top:22px;color:var(--suave);font-size:13px;line-height:1.65}
footer{border-top:1px solid #ccdcde;padding-top:16px}
.selbar,.toast{position:fixed;box-shadow:0 8px 32px #072d3640;bottom:calc(16px + env(safe-area-inset-bottom));
  left:50%;border-radius:14px;display:flex;align-items:center;max-width:calc(100vw - 24px);width:max-content}
.selbar{transform:translateX(-50%);background:#fff;border:1px solid #bdd0d1;padding:10px 12px;
  gap:8px;z-index:20;flex-wrap:wrap;justify-content:center}
.selbar b{margin:0 4px}
body.com-sel main{padding-bottom:100px}
body.com-sel :focus-visible{scroll-margin-bottom:115px}
.toast{transform:translate(-50%,10px);background:var(--tinta);color:#fff;padding:12px 18px;opacity:0;
  visibility:hidden;transition:opacity .15s,transform .15s;pointer-events:none;gap:12px;z-index:40}
.toast.on{opacity:1;visibility:visible;transform:translate(-50%,0);pointer-events:auto}
.toast button{border:1px solid #91afb3;background:#ffffff14;color:#fff;border-radius:9px;padding:7px 11px;
  font-weight:600;flex:none}

/* Editor da mensagem */
dialog{border:0;border-radius:18px;padding:0;overflow:auto;overscroll-behavior:contain;width:min(900px,calc(100vw - 24px));
  max-height:calc(100vh - 24px);max-height:calc(100dvh - 24px);box-shadow:0 20px 60px #0a303957;color:var(--tinta)}
dialog::backdrop{background:#08242e99}
.m-caixa{display:flex;flex-direction:column;gap:14px;padding:20px 22px}
.m-cab{display:flex;justify-content:space-between;align-items:center;gap:12px}
.m-cab h2{margin:0;font-size:19px}
.fechar{border:0;background:#edf3f4;border-radius:50%;width:38px;height:38px;font-size:22px;line-height:1;flex:none}
.m-grade{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:18px}
.m-editor{display:flex;flex-direction:column;gap:10px}
.m-ajuda,.m-fixo{margin:0;color:var(--suave);font-size:13px}
.m-fixo b{color:var(--tinta);font-weight:600}
.marcadores{display:flex;gap:6px;flex-wrap:wrap}
.marcadores button{border:1px dashed #90a9ad;background:#f4f8fa;border-radius:7px;min-height:32px;
  padding:4px 8px;font:13px ui-monospace,Consolas,monospace}
.marcadores button:hover{border-color:var(--verde);color:var(--verde)}
#modelo{width:100%;min-height:190px;padding:12px;font:14px/1.5 ui-monospace,Consolas,monospace;resize:vertical}
.campo{display:flex;flex-direction:column;gap:5px;font-size:14px;font-weight:600}
.campo input{font-weight:400}
.m-previa{display:flex;flex-direction:column;gap:8px;background:#f1eee7;border-radius:12px;padding:14px}
.m-rot{font-size:13px;color:#425860;font-weight:600}
.bolha{background:#d9fdd3;border-radius:10px 0 10px 10px;padding:10px 12px;box-shadow:0 1px 1px #0000001a;align-self:flex-end;max-width:100%}
.bolha pre{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font:14px/1.45 "Segoe UI",system-ui,sans-serif;color:#111b21}
.m-acoes .esq{margin-right:auto}

/* Telas menores e preferências de acessibilidade */
@media (max-width:1040px){
  .numeros{grid-template-columns:repeat(3,minmax(0,1fr))}
  .num:nth-child(3n+1){border:0}
}
@media (max-width:760px){
  .m-grade,.ganhos{grid-template-columns:minmax(0,1fr)}
  .g-lista{border:0;border-top:1px solid var(--linha);padding:10px 0 0}
  .lado{justify-content:space-between;width:100%;gap:8px 12px}
  .ferramentas{gap:6px 12px}
  .ferramentas select,#busca{font-size:16px}
  #busca{flex:1 1 100%}
  .ferramentas select{flex:1}
  .ferramentas .btn{flex:1 1 100%}
  .chips{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:thin;padding:6px 5px;margin:-3px -5px}
  .chips>*{flex:none}
  .chip,#temas .chip{min-height:40px}
  .selbar{left:10px;right:10px;bottom:calc(8px + env(safe-area-inset-bottom));transform:none;
    width:auto;max-width:none;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
  .selbar #limpar-sel{grid-column:2;grid-row:1;justify-self:end}
  .selbar .btn{padding:8px}
  body.com-sel main{padding-bottom:165px}
  body.com-sel :focus-visible{scroll-margin-bottom:155px}
  body.com-sel .toast{bottom:calc(144px + env(safe-area-inset-bottom))}
  .toast{flex-wrap:wrap;gap:8px;font-size:14px}
  .toast button{flex:1 1 auto}
  .m-caixa,#conferir24{padding:16px}
  #modelo,.campo input{font-size:16px}
  .m-acoes .btn,.acoes24 button{padding:9px}
  .m-acoes .esq{border:0;padding:8px 0;color:var(--suave);text-decoration:underline}
}
@media (max-width:619px){
  .grade{grid-template-columns:minmax(0,1fr)}
  .grade24,.checks24{grid-template-columns:minmax(0,1fr);gap:10px}
  .checks24{gap:4px}
  .acoes24 button{flex:1 1 44%}
  .foto{height:182px}
  .marcar{width:42px;height:42px}
  .acoes button,.acoes a,.btn,.alternar{min-height:44px}
}
@media (max-width:540px){
  :root{--lateral:12px}
  header{padding-top:18px;padding-bottom:56px}
  .marca{font-size:11px;letter-spacing:.065em}
  .quando{font-size:13px;flex:1 1 140px}
  .numeros{grid-template-columns:repeat(2,minmax(0,1fr));padding:12px 0;row-gap:14px}
  .num:nth-child(n){border:0}
  .num:nth-child(even){border-inline-start:1px solid var(--linha)}
  .num:last-child:nth-child(odd){grid-column:1/-1}
  .num b{font-size:20px}
  .num span{font-size:12px}
  .ganhos{padding:14px}
  .g-nums{gap:10px 18px}
  .g-nums b{font-size:20px}
  .g-top li{gap:6px}
  .ferramentas select{flex:1 1 100%}
  .alternar{font-size:14px;flex:1 1 100%}
  .alternar input{order:2;margin-left:auto}
  .leg{font-size:13px}
  .selbar{padding:8px}
  .m-acoes{justify-content:stretch}
  #m-cancelar,.m-acoes .btn{flex:1 1 42%;min-height:44px}
  .m-acoes .esq{flex-basis:100%}
}
@media (prefers-reduced-motion:reduce){
  *,*::before,*::after{transition:none!important}
}
@media (forced-colors:active){
  .alternar input{appearance:auto;width:20px;height:20px}
  .alternar input::after{display:none}
  .chip.ativo,.card.sel,.postei.on{outline:2px solid Highlight}
  .spark .linha-preco,.spark .mediana{stroke:CanvasText}
  .spark .atual{fill:Highlight}
}
"""

PAINEL_JS = r"""
'use strict';
const D = JSON.parse(document.getElementById('dados').textContent);
const ITENS = Array.isArray(D.itens) ? D.itens : [];
const AVISO = String(D.aviso || 'Link de afiliado. Preço sujeito a alteração.');
const $ = (t, c, txt) => { const e = document.createElement(t); if (c) e.className = c; if (txt != null) e.textContent = txt; return e; };
const el = n => document.getElementById(n);
const DIA = 864e5, JANELA = 7 * DIA, GUARDA = 30 * DIA;
const MARCADORES = {
  nome: 'Nome do produto', preco: 'Preço atual', preco_antes: 'Preço de costume (mediana); só aparece quando o preço caiu',
  queda: 'Quanto caiu em relação ao preço de costume', desconto: 'Desconto anunciado pela loja', nota: 'Nota do produto',
  vendas: 'Quantidade vendida', loja: 'Nome da loja', link: 'Seu link de afiliado', cupom: 'Cupom conferido para este produto'
};
const RE = /\{(nome|preco_antes|preco|queda|desconto|nota|vendas|loja|link|cupom)\}/g;
const MODELO_PADRAO = ['🔥 {nome}', '💰 {preco} · costuma sair {preco_antes}', '⭐ {nota} · {vendas} vendidos',
  '🎟️ Cupom: {cupom}', '🛒 {link}', '', AVISO].join('\n');
const NIVEIS = { verificada: 'Queda verificada', provavel: 'Para conferir', suspeita: 'Em quarentena' };

// ---------- armazenamento: tudo em try/catch (file:// ou modo restrito podem recusar)
const guardar = {
  area(s) { return s ? window.sessionStorage : window.localStorage; },
  ler(k, padrao, s) { try { const v = this.area(s).getItem(k); return v == null ? padrao : JSON.parse(v); } catch (e) { return padrao; } },
  gravar(k, v, s) { try { this.area(s).setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } }
};
const objeto = v => (v && typeof v === 'object' && !Array.isArray(v)) ? v : {};
let memoriaSo = false;
function lerPostados() {
  if (memoriaSo) return postados;
  const m = objeto(guardar.ler('qtradar.postados', {})), out = {}, corte = Date.now() - GUARDA;
  for (const k of Object.keys(m)) { const v = m[k]; if (typeof v === 'string' && Date.parse(v) > corte) out[k] = v; }
  return out;
}
let postados = {};
postados = lerPostados();
function salvarPostados() {
  if (!memoriaSo && !guardar.gravar('qtradar.postados', postados)) memoriaSo = true;
  return !memoriaSo;
}
const ORD = {
  padrao: (a, b) => a.pos - b.pos,
  novas: (a, b) => (b.nova === true) - (a.nova === true) || a.pos - b.pos,
  queda: (a, b) => (b.queda ?? -1e9) - (a.queda ?? -1e9),
  ganho: (a, b) => (b.ganho ?? -1) - (a.ganho ?? -1),
  desconto: (a, b) => (b.desconto ?? -1) - (a.desconto ?? -1),
  preco: (a, b) => a.preco - b.preco,
  vendas: (a, b) => (b.vendas ?? 0) - (a.vendas ?? 0)
};
const prefs = objeto(guardar.ler('qtradar.prefs', {}));
let filtro = 'Todos', tema = '', busca = '', soNovas = false;
let ordem = ORD[prefs.ordem] ? prefs.ordem : 'padrao';
let ocultar = prefs.ocultar !== false, soReais = prefs.reais !== false;
const sel = new Set();
let modelo = normalizarModelo(guardar.ler('qtradar.modelo24', MODELO_PADRAO));
// O cupom global do painel anterior foi aposentado. Não migrar esse campo.

// ---------- utilidades
const chave = x => String(x.ref || x.id);
const pos = n => typeof n === 'number' && n > 0;
const linkOk = u => (typeof u === 'string' && /^https?:\/\/[^\s]+$/i.test(u)) ? u : '';
const imgOk = u => (typeof u === 'string' && /^(https:\/\/|data:image\/)/i.test(u)) ? u : '';
const semAcento = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const reaisTxt = c => 'R$ ' + Math.floor(c / 100) + ',' + String(c % 100).padStart(2, '0');
const dataBR = d => d.slice(8, 10) + '/' + d.slice(5, 7) + '/' + d.slice(0, 4);
const plural = (n, um, varios) => n + ' ' + (n === 1 ? um : varios);
function nivel(x) { const c = objeto(x.confianca); return Object.hasOwn(NIVEIS,c.nivel) ? c.nivel : 'suspeita'; }
function motivos(x) { const m = objeto(x.confianca).motivos; return Array.isArray(m) ? m.filter(t => typeof t === 'string' && t.trim()).slice(0, 8) : []; }
function recente(x) { const t = Date.parse(postados[chave(x)] || ''); return t > 0 && Date.now() - t < JANELA; }
function quando(iso) {
  const d = new Date(iso); if (isNaN(d)) return '';
  if (d.toDateString() === new Date().toDateString()) return 'hoje';
  return String(d.getDate()).padStart(2, '0') + '/' + String(d.getMonth() + 1).padStart(2, '0');
}

// ---------- mensagem
function semAviso(t) { const a = AVISO.toLowerCase(); return String(t).split('\n').filter(l => l.trim().toLowerCase() !== a).join('\n'); }
function temAviso(t) { const a = AVISO.toLowerCase(); return String(t).split('\n').some(l => l.trim().toLowerCase() === a); }
function normalizarModelo(t) {
  const c = semAviso(typeof t === 'string' ? t.slice(0, 4000) : '').replace(/\s+$/, '');
  return (c.trim() ? c : semAviso(MODELO_PADRAO).trim()) + '\n\n' + AVISO;
}
function valores(x, cp) {
  return {
    nome: String(x.nome || ''), preco: x.preco_txt ? (x.variantes ? 'a partir de ' : '') + x.preco_txt : '',
    preco_antes: pos(x.queda) ? String(x.base_txt || '') : '', queda: pos(x.queda) ? String(x.queda_txt || '') : '',
    desconto: pos(x.desconto) ? String(x.desconto_txt || '') : '', nota: String(x.nota_txt || ''),
    vendas: pos(x.vendas) ? x.vendas.toLocaleString('pt-BR') : '', loja: String(x.loja || ''),
    link: linkOk(x.link), cupom: String(cp || '')
  };
}
// Linha com marcador vazio some. Numa linha com " · ", só a parte vazia some.
function corpo(x, mod, cp) {
  const v = valores(x, cp), out = [];
  for (const linha of semAviso(mod).split('\n')) {
    if (!linha.match(RE)) { out.push(linha); continue; }
    const partes = linha.split(' · ').filter(p => (p.match(RE) || []).every(m => v[m.slice(1, -1)]))
      .map(p => p.replace(RE, (m, k) => v[k]));
    if (partes.some(p => p.trim())) out.push(partes.join(' · '));
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}
""" + revisao_web.LOGICA + revisao_web.INTERFACE + r"""


// ---------- aviso rápido (toast) com ação opcional
let toastTempo = 0;
function avisar(texto, acao, rotulo) {
  const t = el('toast'), b = el('toast-acao');
  el('toast-txt').textContent = texto;
  b.hidden = !acao; b.textContent = rotulo || 'Desfazer';
  b.onclick = acao ? () => { t.classList.remove('on'); acao(); } : null;
  posToast(); t.classList.add('on'); clearTimeout(toastTempo);
  toastTempo = setTimeout(() => t.classList.remove('on'), acao ? 7000 : 2400);
}
function posToast() { const sb = el('selbar'); el('toast').style.bottom = sb.hidden ? '' : (sb.offsetHeight + 24) + 'px'; }
async function copiar(txt) {
  try { await navigator.clipboard.writeText(txt); return true; }
  catch (e) {
    const a = $('textarea'); a.value = txt; a.setAttribute('readonly', ''); a.style.position = 'fixed'; a.style.opacity = '0';
    document.body.append(a); a.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch (e2) { ok = false; }
    a.remove(); return ok;
  }
}

// ---------- "Já postei" (marcação do próprio afiliado; nada é postado pelo painel)
function marcarPostado(ids, marcar) {
  postados = lerPostados();
  const antes = {}, agora = new Date().toISOString();
  ids.forEach(k => { antes[k] = postados[k]; if (marcar) postados[k] = agora; else delete postados[k]; if (marcar) sel.delete(k); });
  const salvo = salvarPostados(); desenhar();
  const n = ids.length;
  const txt = (marcar ? (n > 1 ? n + ' ofertas marcadas como já postadas.' : 'Marcada como já postada.') + (ocultar ? ' Saiu da lista.' : '')
    : 'Marcação removida.') + (salvo ? '' : ' (Este navegador não deixou salvar: vale até fechar a página.)');
  avisar(txt, () => {
    postados = lerPostados();
    ids.forEach(k => { if (antes[k]) postados[k] = antes[k]; else delete postados[k]; });
    salvarPostados(); desenhar(); avisar('Pronto, desfeito.');
  }, 'Desfazer');
}

// ---------- mini-gráfico de preço (SVG puro)
const NS = 'http://www.w3.org/2000/svg';
function svg(t, at) { const e = document.createElementNS(NS, t); for (const k in at) e.setAttribute(k, at[k]); return e; }
function titulo(e, t) { const s = svg('title', {}); s.textContent = t; e.prepend(s); return e; }
function mediana(v) { const s = [...v].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : Math.round((s[m - 1] + s[m]) / 2); }
function serie(x) {
  const pts = (Array.isArray(x.hist) ? x.hist : [])
    .filter(p => Array.isArray(p) && /^\d{4}-\d{2}-\d{2}$/.test(p[0]) && Number.isInteger(p[1]) && p[1] > 0)
    .map(p => ({ d: p[0], t: Date.UTC(+p[0].slice(0, 4), +p[0].slice(5, 7) - 1, +p[0].slice(8, 10)), v: p[1] }))
    .sort((a, b) => a.t - b.t);
  if (pts.length < 2) return null;
  const v = pts.map(p => p.v), ant = v.slice(0, -1);
  // Com 8+ pontos o último é o de hoje: a mediana usa os dias anteriores, como no "costuma sair".
  const med = pts.length >= 7 ? mediana(pts.length >= 8 ? ant : v) : null;
  const dias = pts.length;
  const menor = pts.length >= 8 && Number.isInteger(x.preco) && x.preco < Math.min(...ant);
  return { pts, med, dias, min: Math.min(...v), menor };
}
function grafico(sr) {
  const W = 240, H = 46, PX = 5, PY = 6, { pts, med } = sr;
  const vals = pts.map(p => p.v).concat(med == null ? [] : [med]);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 2) { lo -= 100; hi += 100; }
  const t0 = pts[0].t, span = Math.max(pts[pts.length - 1].t - t0, 1);
  const X = t => +(PX + (t - t0) / span * (W - 2 * PX)).toFixed(1), Y = c => +(PY + (hi - c) / (hi - lo) * (H - 2 * PY)).toFixed(1);
  const s = svg('svg', { viewBox: '0 0 ' + W + ' ' + H, class: 'spark', role: 'img',
    'aria-label': 'Preço nos últimos ' + sr.dias + ' dias, de ' + reaisTxt(Math.min(...pts.map(p => p.v))) + ' a ' + reaisTxt(Math.max(...pts.map(p => p.v))) });
  if (med != null) s.append(titulo(svg('line', { x1: PX, x2: W - PX, y1: Y(med), y2: Y(med), class: 'mediana' }), 'Mediana: ' + reaisTxt(med)));
  s.append(svg('polyline', { points: pts.map(p => X(p.t) + ',' + Y(p.v)).join(' '), class: 'linha-preco' }));
  const u = pts[pts.length - 1];
  s.append(svg('circle', { cx: X(u.t), cy: Y(u.v), r: 3.5, class: 'atual' }));
  pts.forEach((p, i) => {
    const xa = i ? (X(pts[i - 1].t) + X(p.t)) / 2 : 0, xb = i < pts.length - 1 ? (X(p.t) + X(pts[i + 1].t)) / 2 : W;
    const g = svg('g', { class: 'pt' });
    g.append(svg('rect', { x: xa, y: 0, width: Math.max(xb - xa, 1), height: H }), svg('circle', { cx: X(p.t), cy: Y(p.v), r: 3 }));
    s.append(titulo(g, dataBR(p.d) + ': ' + reaisTxt(p.v)));
  });
  const box = $('div', 'grafico'), leg = $('div', 'leg');
  leg.append($('span', null, sr.dias + ' dias ·'), $('span', null, 'menor ' + reaisTxt(sr.min)));
  if (med != null) { const m = $('span', null, '· '); m.append($('i', 'tracejado'), 'mediana ' + reaisTxt(med)); leg.append(m); }
  box.append(s, leg); return box;
}

// ---------- cartão
function card(x) {
  const k = chave(x), nv = nivel(x), mt = motivos(x), link = dominio24(x.link,x.ml,false) ? x.link : '', feito = postados[k];
  const c = $('article', 'card' + (sel.has(k) ? ' sel' : '') + (feito ? ' postado' : '') + (nv === 'suspeita' ? ' suspeita' : ''));
  c.dataset.id = k;
  const f = $('div', 'foto'), img = imgOk(x.img);
  if (img) { const i = $('img'); i.src = img; i.alt = ''; i.loading = 'lazy'; i.referrerPolicy = 'no-referrer'; i.onerror = () => i.remove(); f.append(i); }
  else f.append('🛍️');
  const tri = String(x.triagem || 'Sem base'), selos = $('div', 'selos');
  selos.append($('span', 'selo s-' + tri.split(' ')[0], tri));
  if (x.nova === true) selos.append($('span', 'selo s-nova', 'Nova'));
  f.append(selos);
  if (x.queda_txt && pos(x.queda) && nv==='verificada') f.append($('span', 'desc', '−' + x.queda_txt));
  const mk = $('label', 'marcar'), cb = $('input');
  mk.title = 'Selecionar para copiar junto com outras'; cb.type = 'checkbox'; cb.className = 'sel-item'; cb.checked = sel.has(k);
  cb.setAttribute('aria-label', 'Selecionar ' + (x.nome || 'oferta'));
  cb.onchange = () => { if (cb.checked) sel.add(k); else sel.delete(k); c.classList.toggle('sel', cb.checked); atualizarSel(); };
  mk.append(cb); f.append(mk);
  if (feito) f.append($('span', 'selo-postado', 'Postado ' + quando(feito)));
  const b = $('div', 'corpo');
  const cf = $('div', 'conf c-' + nv); cf.append($('b', null, (nv === 'verificada' ? '✓ ' : nv === 'suspeita' ? '⚠ ' : '') + NIVEIS[nv]));
  if (mt.length) { const ul = $('ul'); mt.slice(0, 2).forEach(m => ul.append($('li', null, m))); cf.append(ul); cf.title = mt.join('\n'); }
  b.append(cf);
  const nome = $('div', 'nome', x.nome); nome.title = String(x.nome || '');
  const selo = x.selo_loja === 'Oficial' && x.vendedor_txt ? '' : x.selo_loja;
  const loja = [x.loja, selo, x.vendedor_txt, temas.length > 1 ? x.tema : ''].filter(Boolean).join(' · ');
  b.append(nome, $('div', 'loja', loja));
  const p = $('div', 'preco', x.preco_txt); if (x.variantes) p.append($('small', null, 'a partir de')); b.append(p);
  const sr = serie(x), l = $('div', 'linha');
  if (x.queda_txt && pos(x.queda)) l.append($('span', 'tag queda', '▼ ' + x.queda_txt + ' vs ' + x.base_txt));
  else if (x.queda_txt) l.append($('span', 'tag', x.queda_txt + ' vs ' + x.base_txt));
  if (sr && sr.menor) l.append($('span', 'tag menor', 'Mínima em ' + sr.dias + ' dias observados'));
  if (x.ganho_txt) l.append($('span', 'tag ganho', 'Estimativa ' + x.ganho_txt + (x.comissao_txt ? ' (' + x.comissao_txt + ')' : '')));
  if (x.nota_txt) l.append($('span', 'tag', 'Produto ⭐ ' + x.nota_txt));
  if (pos(x.vendas)) l.append($('span', 'tag', x.vendas.toLocaleString('pt-BR') + ' vendidos'));
  b.append(l);
  if (sr) b.append(grafico(sr));
  const a = $('div', 'acoes');
  const agora=Date.now(), conf=revisada24(x,agora), impedimento=impedimento24(x,agora);
  const visto=x.visto?' · visto às '+String(x.visto).slice(11,16):'';
  const estado=D.demo?'Exemplo sem link · dados fictícios': conf?conf.texto:
    impedimento || ('Conferir carrinho e vendedor'+visto);
  b.append($('div','status24 '+(D.demo?'pendente':conf?'liberada':impedimento?'bloqueada':'pendente'),estado));
  const revisar=$('button','revisar24',D.demo?'Simular avaliação':conf?'Editar conferência':'Conferir oferta');
  revisar.type='button'; revisar.disabled=!!impedimento && !D.demo;
  revisar.onclick=()=>abrirRevisao24(x); a.append(revisar);
  const cp=$('button','copiar','Copiar mensagem'); cp.type='button'; cp.disabled=!conf || recente(x);
  cp.title=cp.disabled?'Confira a oferta antes de copiar. Itens já postados ficam bloqueados.':'Copiar para o WhatsApp';
  cp.onclick=()=>copiarLista([x],'Confira o preço e o link novamente.');
  cb.disabled=cp.disabled;
  a.append(cp);
  if (link) { const o = $('a', 'abrir', 'Abrir'); o.href = link; o.target = '_blank'; o.rel = 'noopener noreferrer'; a.append(o); }
  else { const o = $('button', 'abrir', 'Abrir'); o.type = 'button'; o.disabled = true; a.append(o); }
  const ps = $('button', 'postei' + (feito ? ' on' : ''), feito ? '✓ Já postei' : 'Já postei'); ps.type = 'button';
  ps.setAttribute('aria-pressed', String(!!feito));
  ps.title = feito ? 'Você marcou em ' + new Date(feito).toLocaleString('pt-BR') + '. Clique para desfazer.' : 'Marque depois de postar no seu grupo ou canal';
  ps.onclick = () => marcarPostado([k], !postados[k]);
  a.append(ps); b.append(a);
  c.append(f, b); return c;
}

// ---------- lista, filtros e contadores
const temas = [...new Set(ITENS.map(x => x.tema).filter(t => typeof t === 'string' && t))];
function filtrados() {
  return ITENS.filter(x => (filtro === 'Todos' || x.triagem === filtro) && (!tema || x.tema === tema) && (!soNovas || x.nova === true) &&
    (!busca || semAcento(x.nome + ' ' + x.loja + ' ' + (x.tema || '')).includes(busca))).sort(ORD[ordem] || ORD.padrao);
}
function desenhar() {
  const g = el('grade'), base = filtrados();
  const susp = soReais ? base.filter(x => nivel(x) === 'suspeita').length : 0;
  const semSusp = soReais ? base.filter(x => nivel(x) !== 'suspeita') : base;
  const lista = ocultar ? semSusp.filter(x => !recente(x)) : semSusp, jaPost = semSusp.length - lista.length;
  g.replaceChildren(...lista.map(card));
  if (!lista.length) {
    const v = $('div', 'vazio');
    if (!ITENS.length) v.append('Nenhuma oferta nesta rodada.');
    else if (!base.length) v.append('Nada com esse filtro.');
    else {
      v.append(jaPost ? 'Você já postou tudo deste filtro nos últimos 7 dias. 🎉' : 'Só sobraram ofertas suspeitas neste filtro.');
      const bt = $('button', 'btn', jaPost ? 'Mostrar as já postadas' : 'Mostrar as suspeitas'); bt.type = 'button';
      bt.onclick = () => jaPost ? definirOcultar(false) : definirReais(false); v.append(bt);
    }
    g.append(v);
  }
  const r = el('resumo'); r.replaceChildren();
  if (ITENS.length) {
    const liberadas=ITENS.filter(x=>revisada24(x) && !recente(x)).length;
    r.append(liberadas+' prontas para copiar · ');
    r.append('Mostrando ' + lista.length + ' de ' + plural(ITENS.length, 'oferta', 'ofertas'));
    if (susp) { r.append(' · ' + plural(susp, 'suspeita oculta', 'suspeitas ocultas') + ' '); const bt = $('button', 'link-btn', 'mostrar'); bt.type = 'button'; bt.onclick = () => definirReais(false); r.append(bt); }
    if (jaPost) { r.append(' · ' + plural(jaPost, 'já postada oculta', 'já postadas ocultas') + ' '); const bt = $('button', 'link-btn', 'mostrar'); bt.type = 'button'; bt.onclick = () => definirOcultar(false); r.append(bt); }
  }
  contadores(); atualizarSel();
}
function contadores() {
  const hoje = new Date().toDateString();
  el('n-postados').textContent = Object.values(postados).filter(v => new Date(v).toDateString() === hoje).length;
  const ns = ITENS.filter(x => nivel(x) === 'suspeita').length;
  el('n-suspeitas').textContent = ns;
  el('n-suspeitas-rot').textContent = soReais ? 'ocultas por suspeita' : 'suspeitas (à mostra)';
}
function atualizarSel() {
  for (const k of [...sel]) if (!ITENS.some(x => chave(x) === k)) sel.delete(k);
  for (const x of ITENS) if (sel.has(chave(x)) && (!revisada24(x) || recente(x))) sel.delete(chave(x));
  const n = sel.size;
  el('selbar').hidden = !n; document.body.classList.toggle('com-sel', n > 0);
  el('sel-qtd').textContent = plural(n, 'selecionada', 'selecionadas');
  posToast();
}
function salvarPrefs() { guardar.gravar('qtradar.prefs', { ocultar, reais: soReais, ordem }); }
function definirOcultar(v) { ocultar = v; el('ocultar-postados').checked = v; salvarPrefs(); desenhar(); }
function definirReais(v) { soReais = v; el('so-reais').checked = v; salvarPrefs(); desenhar(); }
function grupo(box, rot, opcoes, atual, escolher) {
  box.replaceChildren(); if (rot) box.append($('span', 'rot', rot));
  opcoes.forEach(([valor, texto]) => {
    const b = $('button', 'chip' + (valor === atual ? ' ativo' : ''), texto); b.type = 'button'; b.setAttribute('aria-pressed', String(valor === atual));
    b.onclick = () => { escolher(valor); box.querySelectorAll('.chip:not(.nova-chip)').forEach(e => { e.classList.toggle('ativo', e === b); e.setAttribute('aria-pressed', String(e === b)); }); desenhar(); };
    box.append(b);
  });
}
async function copiarLista(lista, vazio, top=false) {
  const agora=Date.now();
  const obter=x=>revisada24(x,agora);
  const aprovadas=lote24(lista,top,obter,recente);
  if (!aprovadas.length || (!top && aprovadas.length!==lista.length)) {
    desenhar(); return avisar(vazio);
  }
  const texto=aprovadas.map(x=>textoRevisado24(x,obter(x))).join('\n\n')+'\n\n'+AVISO;
  if (!(await copiar(texto))) return avisar('Não deu para copiar. Tente de novo.');
  avisar(plural(aprovadas.length,'mensagem copiada','mensagens copiadas')+'. Cole no WhatsApp.',
    ()=>marcarPostado(aprovadas.map(chave),true),'Marcar como já postadas');
}

// ---------- modelo da mensagem
const EXEMPLO = { nome: 'Produto de exemplo', loja: 'Loja exemplo', preco_txt: 'R$ 199,90', base_txt: 'R$ 249,90', queda: 20,
  queda_txt: '20%', desconto: 35, desconto_txt: '35%', nota_txt: '4,8', vendas: 1520, link: 'https://exemplo.com/seu-link' };
function previa() {
  const ta = el('modelo'), x = filtrados().find(i => linkOk(i.link)) || ITENS.find(i => linkOk(i.link)) || EXEMPLO;
  el('previa-de').textContent = x === EXEMPLO ? 'produto de exemplo' : String(x.nome || '').slice(0, 60);
  el('previa').textContent = (corpo(x, ta.value, el('cupom').value.trim()) + '\n\n' + AVISO).trim();
  el('m-faltou').hidden = temAviso(ta.value);
}
function abrirModal() {
  const d = el('modal-mensagem'); el('modelo').value = modelo; el('cupom').value = ''; previa();
  if (typeof d.showModal === 'function') d.showModal(); else d.setAttribute('open', '');
  el('modelo').focus();
}
function fecharModal() { const d = el('modal-mensagem'); if (typeof d.close === 'function') d.close(); else d.removeAttribute('open'); }
function montarModal() {
  const box = el('marcadores');
  Object.keys(MARCADORES).forEach(m => {
    const b = $('button', null, '{' + m + '}'); b.type = 'button'; b.title = MARCADORES[m];
    b.onclick = () => { const ta = el('modelo'); ta.setRangeText('{' + m + '}', ta.selectionStart, ta.selectionEnd, 'end'); ta.focus(); previa(); };
    box.append(b);
  });
  el('modelo').oninput = () => {el('modelo').setCustomValidity(''); previa();}; el('cupom').oninput = previa;
  el('btn-mensagem').onclick = abrirModal;
  el('m-fechar').onclick = fecharModal; el('m-cancelar').onclick = fecharModal;
  el('m-padrao').onclick = () => { el('modelo').setCustomValidity(''); el('modelo').value = MODELO_PADRAO; previa(); };
  el('m-salvar').onclick = () => {
    const faltou = !temAviso(el('modelo').value);
    if (/https?:\/\/|www\./i.test(el('modelo').value) || !['{nome}','{preco}','{link}','{cupom}'].every(k=>el('modelo').value.includes(k))) {
      el('modelo').setCustomValidity('Use os marcadores de nome, preço, link e cupom. Remova URLs fixas.');
      el('modelo').reportValidity(); return;
    }
    modelo = normalizarModelo(el('modelo').value);
    const ok = guardar.gravar('qtradar.modelo24', modelo);
    fecharModal();
    avisar(!ok ? 'Modelo aplicado, mas este navegador não deixou salvar.' :
      faltou ? 'Modelo salvo. O aviso de link de afiliado voltou para o final.' : 'Modelo salvo.');
  };
}

// ---------- recarga automática sem perder filtros, seleção e rolagem
function salvarSessao() {
  guardar.gravar('qtradar.sessao', { filtro, tema, soNovas, busca: el('busca').value, sel: [...sel], y: window.scrollY }, true);
}
function restaurarSessao() {
  const s = objeto(guardar.ler('qtradar.sessao', {}, true));
  if (typeof s.filtro === 'string' && (s.filtro === 'Todos' || ITENS.some(x => x.triagem === s.filtro))) filtro = s.filtro;
  if (typeof s.tema === 'string' && temas.includes(s.tema)) tema = s.tema;
  soNovas = s.soNovas === true && ITENS.some(x => x.nova === true);
  if (typeof s.busca === 'string') { el('busca').value = s.busca.slice(0, 200); busca = semAcento(s.busca.trim()); }
  if (Array.isArray(s.sel)) s.sel.forEach(k => { if (typeof k === 'string') sel.add(k); });
  return Number.isFinite(s.y) ? s.y : 0;
}

function iniciar() {
  const y = restaurarSessao();
  const fixos = ['Priorizar', 'Conferir desconto', 'Observar', 'Sem base'];
  const tris = fixos.concat([...new Set(ITENS.map(x => x.triagem))].filter(t => typeof t === 'string' && !fixos.includes(t)));
  const ch = el('chips');
  grupo(ch, '', [['Todos', 'Todos · ' + ITENS.length]].concat(tris.map(n => [n, n + ' · ' + ITENS.filter(x => x.triagem === n).length])
    .filter(o => !o[1].endsWith(' · 0'))), filtro, v => { filtro = v; });
  const novas = ITENS.filter(x => x.nova === true).length;
  if (novas) {
    const b = $('button', 'chip nova-chip' + (soNovas ? ' ativo' : ''), '✨ Só novas · ' + novas); b.type = 'button';
    b.setAttribute('aria-pressed', String(soNovas)); b.title = 'Ofertas que apareceram desde a última atualização';
    b.onclick = () => { soNovas = !soNovas; b.classList.toggle('ativo', soNovas); b.setAttribute('aria-pressed', String(soNovas)); desenhar(); };
    ch.append(b);
  }
  if (temas.length > 1) {
    el('temas').hidden = false;
    grupo(el('temas'), 'Tema', [['', 'Todos os temas']].concat(temas.map(t => [t, t + ' · ' + ITENS.filter(x => x.tema === t).length])),
      tema, v => { tema = v; });
  }
  el('busca').oninput = e => { busca = semAcento(e.target.value.trim()); desenhar(); };
  el('ordem').value = ordem;
  el('ordem').onchange = e => { ordem = ORD[e.target.value] ? e.target.value : 'padrao'; salvarPrefs(); desenhar(); };
  el('ocultar-postados').checked = ocultar; el('ocultar-postados').onchange = e => definirOcultar(e.target.checked);
  el('so-reais').checked = soReais; el('so-reais').onchange = e => definirReais(e.target.checked);
  el('copiar-top5').onclick=()=>copiarLista(filtrados(),'Confira primeiro uma oferta com queda verificada e link válido.',true);
  el('copiar-sel').onclick=()=>copiarLista(ITENS.filter(x=>sel.has(chave(x))).sort(ORD[ordem] || ORD.padrao),
    'Alguma oferta perdeu a validade. Confira a seleção novamente.');
  el('postar-sel').onclick = () => marcarPostado([...sel], true);
  el('limpar-sel').onclick = () => { sel.clear(); desenhar(); };
  montarModal();
  document.addEventListener('keydown', e => {
    const t = e.target.tagName;
    if (!el('revisao24').open && e.key === '/' && !/^(INPUT|TEXTAREA|SELECT)$/.test(t) && !el('modal-mensagem').open) { e.preventDefault(); el('busca').focus(); }
  });
  window.addEventListener('storage', e => { if (e.key === 'qtradar.postados') { postados = lerPostados(); desenhar(); } });
  window.addEventListener('pagehide', salvarSessao);
  if (D.recarregar > 0 && !D.demo) {
    const tentar = () => {
      const a = document.activeElement, digitando = a && (a.tagName === 'TEXTAREA' || (a.tagName === 'INPUT' && /^(search|text)$/.test(a.type)));
      if (el('revisao24').open || el('modal-mensagem').open || digitando || el('toast').classList.contains('on')) return setTimeout(tentar, 15000);
      salvarSessao(); location.reload();
    };
    setTimeout(tentar, D.recarregar * 1000);
  }
  desenhar();
  if (y > 0) window.scrollTo(0, y);
}
iniciar();
"""


def _txt(v):
    return escape("" if v is None else str(v))


def _plural(n, um, varios):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    return f"{n} {um if n == 1 else varios}"


def ganhos_html(g):
    """Bloco "Seus ganhos". Vazio quando não há dados (None)."""
    if not isinstance(g, dict):
        return ""
    top = [t for t in (g.get("top") or []) if isinstance(t, dict)]
    lista = ""
    if top:
        lista = ('<div class="g-lista"><div class="g-rot">O que mais rendeu</div><ol class="g-top">' + "".join(
            f'<li><span class="g-n" title="{_txt(t.get("nome"))}">{_txt(t.get("nome"))}</span>'
            f'<small>{escape(_plural(t.get("pedidos"), "pedido", "pedidos"))}</small>'
            f'<b>{_txt(t.get("ganho_txt"))}</b></li>' for t in top[:10]) + "</ol></div>")
    aviso = f'<p class="g-aviso">{_txt(g["aviso"])}</p>' if g.get("aviso") else ""
    periodo = f'<span class="g-periodo">{_txt(g["periodo"])}</span>' if g.get("periodo") else ""
    def numero(k):
        return _txt(g.get(k)) if g.get(k) not in (None, "") else "—"
    saldo = (f'<div class="g-total"><b>{numero("confirmado_txt")}</b><span>confirmadas</span></div>'
             f'<div><b>{numero("pendente_txt")}</b><span>pendentes</span></div>'
             if "confirmado_txt" in g and "pendente_txt" in g else
             f'<div class="g-total"><b>{numero("total_txt")}</b><span>comissão estimada</span></div>')
    return (f'<section id="ganhos" class="ganhos" aria-label="Seus ganhos"><div>'
            f'<div class="g-cab"><h2>Seus ganhos</h2>{periodo}</div><div class="g-nums">'
            f'{saldo}'
            f'<div><b>{numero("pedidos")}</b><span>pedidos</span></div>'
            f'<div><b>{numero("itens")}</b><span>itens vendidos</span></div></div></div>'
            f"{lista}{aviso}</section>")


MODAL_HTML = """<dialog id="modal-mensagem" aria-labelledby="m-titulo"><div class="m-caixa">
<div class="m-cab"><h2 id="m-titulo">Modelo da mensagem</h2><button type="button" class="fechar" id="m-fechar" aria-label="Fechar">×</button></div>
<div class="m-grade"><div class="m-editor">
<p class="m-ajuda">Toque num marcador para inserir onde está o cursor. Se o produto não tiver a informação, a linha some
(numa linha com “ · ”, só aquela parte some). Vale para todos os botões de copiar.</p>
<div id="marcadores" class="marcadores"></div>
<textarea id="modelo" spellcheck="false" aria-label="Texto do modelo"></textarea>
<p class="m-fixo">Sempre no final, mesmo se apagar: <b>__AVISO__</b> <span id="m-faltou" hidden>(vai voltar ao salvar)</span></p>
<label class="campo">Cupom fictício só para esta prévia
<input id="cupom" maxlength="60" autocomplete="off" placeholder="Na cópia, vale o cupom de cada oferta"></label>
</div><div class="m-previa"><div class="m-rot">Prévia no WhatsApp · <span id="previa-de"></span></div>
<div class="bolha"><pre id="previa"></pre></div></div></div>
<div class="m-acoes"><button type="button" class="btn esq" id="m-padrao">Restaurar padrão</button>
<button type="button" class="btn" id="m-cancelar">Cancelar</button>
<button type="button" class="btn primario" id="m-salvar">Salvar modelo</button></div>
</div></dialog>"""


def pagina(dados):
    itens = dados["itens"]
    ganhos_validos = [i["ganho"] for i in itens if i["ganho"]]
    prior = sum(1 for i in itens if i["triagem"] == "Priorizar")
    suspeitas = sum(1 for i in itens if isinstance(i.get("confianca"), dict)
                    and i["confianca"].get("nivel") == "suspeita")
    numeros = [(str(len(itens)), "ofertas para revisar", ""), (str(prior), "quedas verificadas", ""),
               (max(i["ganho_txt"] for i in itens if i["ganho"] == max(ganhos_validos))
                if ganhos_validos else "—", "maior comissão estimada", ""),
               (str(dados["descartados"]), "descartadas pelos filtros", ""),
               (str(suspeitas), "ocultas por suspeita", "suspeitas"),
               ("0", "postados hoje", "postados")]
    def tile(valor, rotulo, nome):
        ids = (f' id="n-{nome}"', f' id="n-{nome}-rot"') if nome else ("", "")
        classe = "num hoje" if nome == "postados" else "num"
        return f'<div class="{classe}"><b{ids[0]}>{escape(valor)}</b><span{ids[1]}>{escape(rotulo)}</span></div>'
    num_html = "".join(tile(*n) for n in numeros)
    avisos = ""
    if itens and not dados["demo"]:
        avisos = ('<div class="status24 pendente" style="margin-bottom:14px">'
                  'Abra a loja e use “Conferir oferta” para registrar preço e link. A consulta vale 30 min. '
                  'O Top 5 exige queda verificada e conferência válida. Nenhum envio é automático.</div>')
    if dados["parcial"] or (not any(i.get("atual", True) for i in itens) and dados["motivos"]):
        motivo_txt = "".join(f"<li>{escape(k)}{f' ({n}x)' if n > 1 else ''}</li>" for k, n in dados["motivos"])
        avisos += ('<div class="aviso"><h2>' + ("Busca incompleta" if itens else "Nenhuma oferta encontrada")
                   + "</h2>O que aconteceu:<ul>" + motivo_txt + "</ul></div>")
    if dados["diagnostico"]:
        linhas = "".join(f'<li><span class="{"ok" if ok else "erro"}">{"OK" if ok else "ERRO"}</span> '
                         f"{escape(n)}: {escape(d)}</li>" for n, ok, d in dados["diagnostico"])
        avisos += ('<div class="aviso"><h2>Teste da conexão com a Shopee</h2>'
                   "O erro 10000 não confirma as credenciais nem identifica a causa. Confira no painel de afiliados "
                   "em Open API "
                   "se o app está ativo.<ul>" + linhas + "</ul></div>")
    plataforma = dados["plataforma"]
    if plataforma == "Shopee":
        nota_link = ("Os links da Shopee já são o seu link de afiliado. O desconto é o anunciado pela loja e "
                     "pode partir de um preço inflado.")
        cores = ""
    else:
        nota_link = "Os links do Mercado Livre não são de afiliado: gere o seu antes de divulgar."
        cores = ":root{--cor:#2d3277;--cor2:#3483fa}"
    titulo = dados.get("titulo") or (("Demonstração" if dados["demo"] else plataforma) + f" · {len(itens)} ofertas")
    marca = f"QT RADAR {dados['versao']}" + (f" · {plataforma.upper()}" if dados.get("titulo") else "")
    consulta = f"Consulta de {dados['hora']} (Brasília)"
    quando = (f'<div class="quando" title="{escape(consulta)}">{escape(str(dados["atualizado"]))}</div>'
              if dados.get("atualizado") else f'<div class="quando">{escape(consulta)}</div>')
    js_dados = {"itens": itens, "plataforma": plataforma, "demo": bool(dados["demo"]), "aviso": AVISO,
                "recarregar": 60 if dados["intervalo"] or dados.get('reler') else 0}
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light">
<title>QT Radar | {escape(str(titulo))}</title><style>{PAINEL_CSS}{cores}</style></head><body>
<header><div class="topo"><div><div class="marca">{escape(marca)}{' · DADOS FICTÍCIOS' if dados["demo"] else ''}</div>
<h1>{escape(str(titulo))}</h1></div><div class="lado">{quando}
<button type="button" id="btn-mensagem" class="btn-claro" title="Editar o texto que vai para a área de transferência">✏️ Mensagem</button>
</div></div></header>
<main><section class="numeros">{num_html}</section>{ganhos_html(dados.get("ganhos"))}{avisos}
<noscript><div class="aviso"><h2>Ative o JavaScript</h2>O painel precisa de JavaScript para mostrar as ofertas.</div></noscript>
<div class="barra"{' hidden' if not itens else ''}><div id="chips" class="chips" role="group" aria-label="Filtrar por triagem"></div>
<div id="temas" class="chips" role="group" aria-label="Filtrar por tema" hidden></div>
<div class="ferramentas"><input id="busca" type="search" placeholder="Buscar produto, loja ou tema" aria-label="Buscar" title="Atalho: /">
<select id="ordem" aria-label="Ordenar"><option value="padrao">Ordem sugerida</option><option value="novas">Novas primeiro</option>
<option value="queda">Maior queda</option><option value="ganho">Maior comissão</option><option value="desconto">Maior desconto</option>
<option value="preco">Menor preço</option><option value="vendas">Mais vendidos</option></select>
<label class="alternar" title="Esconde as ofertas marcadas como suspeitas (desconto que não se confirma)"><input id="so-reais" type="checkbox" checked> Ocultar suspeitas</label>
<label class="alternar" title="Esconde o que você marcou como já postado nos últimos 7 dias"><input id="ocultar-postados" type="checkbox" checked> Ocultar já postados (7 dias)</label>
<button type="button" id="copiar-top5" class="btn primario" title="Até cinco quedas verificadas com revisão vigente, por economia real">Copiar top 5</button></div></div>
<p id="resumo" class="resumo" aria-live="polite"></p>
<section id="grade" class="grade"></section>
<footer>Você decide onde divulgar. No Radar nada é postado sozinho.
{escape(nota_link)} Antes de divulgar, confira o preço final com frete e cupom no carrinho.
A mensagem copiada sempre termina com o aviso de link de afiliado. "Priorizar" exige 7 dias de histórico
(queda de pelo menos {escape(str(max(10, dados["queda_min"])))}% sobre a mediana). Confira cada anúncio e o link.
A consulta vale 30 min e a conferência até 15 min nesta aba. “Top 5” exige queda verificada e conferência.</footer></main>
<div id="selbar" class="selbar" role="region" aria-label="Ofertas selecionadas" hidden><b id="sel-qtd">0 selecionadas</b>
<button type="button" id="copiar-sel" class="btn primario">Copiar selecionadas</button>
<button type="button" id="postar-sel" class="btn" title="Marcar as selecionadas como já postadas">✓ Já postei</button>
<button type="button" id="limpar-sel" class="btn">Limpar</button></div>
<div id="toast" class="toast" role="status" aria-live="polite"><span id="toast-txt"></span><button type="button" id="toast-acao" hidden></button></div>
{revisao_web.FORMULARIO}
{MODAL_HTML.replace("__AVISO__", escape(AVISO))}
<script type="application/json" id="dados">{json_html(js_dados)}</script>
<script>{PAINEL_JS}</script></body></html>"""
