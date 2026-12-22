"""Regras locais do painel. Um selo de preço nunca substitui a conferência da compra."""

FORMULARIO = """
<dialog id="revisao24" aria-labelledby="tit24">
<form id="conferir24" autocomplete="off">
<div class="m-cab"><h2 id="tit24">Conferir oferta</h2><button type="button" class="fechar" id="sair24" aria-label="Fechar">×</button></div>
<p id="nome24"></p>
<div class="grade24">
<label>Total do carrinho com frete (R$)<input name="total" type="text" inputmode="decimal" placeholder="Ex. 219,90" required></label>
<label>Frete incluído (R$)<input name="frete" type="text" inputmode="decimal" placeholder="0 se grátis" required></label>
<label>Ajuste fantasma a somar (R$)<input name="ajuste" type="text" inputmode="decimal" value="0" required></label>
<label>Outra loja com entrega (R$)<input name="outra" type="text" inputmode="decimal" placeholder="Mesma opção, CEP e pagamento" required></label>
<label>Mediana com entrega (R$)<input name="base" type="text" inputmode="decimal" placeholder="7 ou mais dias comparáveis" required></label>
<label>Pagamento<select name="pagamento"><option value="">Escolha</option><option>Pix</option><option>Cartão</option><option>Boleto</option><option>À vista</option></select></label>
<label>Cupom deste item<input name="codigo" type="text" maxlength="50" placeholder="Deixe vazio se não houver"></label>
<label>Condições de compra<input name="condicao" type="text" maxlength="92" placeholder="Ex. só no app, variante 220 V"></label>
<label>Link de afiliado<input name="url" type="url" maxlength="2048" placeholder="Cole o link gerado para o anúncio" required></label>
</div>
<p class="m-ajuda">Use o total já com o cupom. Informe o ajuste só se o carrinho ainda inclui um benefício pessoal. A mediana sugerida pelo Radar é do item sem frete. Confira e ajuste o valor para a mesma entrega.</p>
<div class="checks24">
<label><input name="loja" type="checkbox"> Conferi a loja, a reputação, o estoque e a variante.</label>
<label><input name="destino" type="checkbox"> O link é meu e abre este produto, na loja correta.</label>
<label><input name="condicoes" type="checkbox"> Conferi o total, as condições e o cupom, se houver.</label>
<label><input name="precos" type="checkbox"> Confirmei a mediana de 7+ dias e o concorrente para a mesma compra.</label>
</div>
<p id="aval24" aria-live="polite"></p>
<div class="acoes24"><button type="button" id="remover24">Zerar conferência</button><button type="button" id="cancelar24">Cancelar</button><button id="salvar24" type="submit">Confirmar oferta</button></div>
</form></dialog>
"""

LOGICA = r"""
// Todos os valores abaixo são centavos inteiros. O desconto já está no total do carrinho.
const VALIDADE24 = 30 * 60000, REVISAO24 = 15 * 60000;
function cents24(value) {
  if (typeof value !== 'string') return null;
  let s = value.trim();
  if (/^[1-9]\d{0,2}(?:\.\d{3})+,\d{1,2}$/.test(s)) s = s.replace(/\./g, '');
  if (!/^\d{1,9}([.,]\d{1,2})?$/.test(s)) return null;
  const [a, b=''] = s.replace(',', '.').split('.');
  return Number(a) * 100 + Number(b.padEnd(2,'0'));
}
function dominio24(raw, ml, afiliado) {
  if (typeof raw !== 'string' || raw.length > 2048 || /[\s\\<>"'|]/.test(raw)) return false;
  try {
    const u = new URL(raw), h = u.hostname;
    if (u.protocol !== 'https:' || u.username || u.password || u.port || u.pathname === '/') return false;
    if (/checkout|access_token|refresh_token|session_id|password|redirect_uri/i.test(decodeURIComponent(raw))) return false;
    if (!ml) return h === 'shp.ee' || h === 'shopee.com.br' || h.endsWith('.shopee.com.br');
    if (afiliado) return (h === 'meli.la' && /^\/[a-zA-Z0-9_-]+\/?$/.test(u.pathname)) ||
      (h === 'www.mercadolivre.com.br' && /^\/sec\/[a-zA-Z0-9_-]+\/?$/.test(u.pathname));
    return h === 'mercadolivre.com.br' || h.endsWith('.mercadolivre.com.br');
  } catch { return false; }
}
function impedimento24(x, agora) {
  if (!x || !x.atual) return 'Ausente na última consulta. Atualize a busca.';
  if (x.confianca?.nivel !== 'verificada' && x.confianca?.nivel !== 'provavel') return 'Item em quarentena.';
  if (x.variantes) return 'Variação de preço. Confirme outra oferta com preço único.';
  const idade = agora - Date.parse(x.visto);
  if (!Number.isFinite(idade) || idade < 0 || idade >= VALIDADE24) return 'Consulta vencida. Faça nova busca.';
  if (x.ml !== true && !x.afiliado) return 'Link de afiliado ausente.';
  if (x.ml !== true && x.vendedor_aprovado !== true) return 'Nota do vendedor pendente. Atualize a busca.';
  if (!dominio24(x.link, x.ml, false)) return 'Link de origem inválido.';
  return '';
}
function parecer24(x, v, agora, simulacao=false) {
  const motivo = simulacao ? '' : impedimento24(x, agora);
  if (motivo) return {ok:false, texto:motivo};
  const total=cents24(v.total), frete=cents24(v.frete), ajuste=cents24(v.ajuste);
  const base=cents24(v.base), outra=cents24(v.outra);
  if (!total || frete===null || ajuste===null || total <= frete || !base || !outra)
    return {ok:false,texto:'Informe o total, o frete, o ajuste e as duas referências em reais.'};
  const final=total+ajuste, ref=Math.min(base,outra), economia=ref-final;
  const detalhe = 'Total ajustado ' + reaisTxt(final) + ' · Referência ' + reaisTxt(ref) + '. ';
  if (economia*10 < ref) return {ok:false,texto:detalhe+'Economia inferior a 10%. Não divulgar.'};
  if (!['Pix','Cartão','Boleto','À vista'].includes(v.pagamento)) return {ok:false,texto:detalhe+'Selecione o pagamento.'};
  if (!/^[\w-]{0,50}$/.test(v.codigo) || /[\r\n]|:\/\/|www\./i.test(v.condicao) || v.condicao.length>92)
    return {ok:false,texto:'Confira o código e as condições. Use só o campo de link para a URL.'};
  if (!simulacao && (!Number.isSafeInteger(x.preco) || x.preco <= 0))
    return {ok:false,texto:'Preço da consulta inválido. Faça nova busca.'};
  if (!simulacao && final-frete < x.preco && !v.codigo && !v.condicao.trim())
    return {ok:false,texto:'O carrinho ficou abaixo do anúncio. Informe o cupom ou a condição que explica a diferença.'};
  if (!simulacao && (!dominio24(v.url, x.ml, true) || (x.ml && v.url===x.link) || (!x.ml && v.url!==x.link)))
    return {ok:false,texto:x.ml?'Cole o link de afiliado meli.la ou www.mercadolivre.com.br/sec/ gerado para este anúncio.':'Confira o link retornado pela Shopee.'};
  if (!simulacao && !(v.loja && v.destino && v.condicoes && v.precos)) return {ok:false,texto:detalhe+'Confira os quatro pontos acima.'};
  const classe = economia*100 >= ref*25 ? 'POSTA AGORA' : economia*100 >= ref*15 ? 'POSTA FORTE' : 'POSTA';
  return {ok:true,classe,ref,final,frete,economia,preco:final-frete, texto:classe+' · '+detalhe+'Economia de '+reaisTxt(economia)+'.'};
}
function temRevisao24(x, r, agora) {
  if (!r || !r.valores || r.chave !== assinatura24(x) || !Number.isFinite(r.quando) ||
      agora < r.quando || agora-r.quando >= REVISAO24 || r.quando < Date.parse(x.visto)) return null;
  try {
    const a=parecer24(x,r.valores,agora);
    return a.ok ? {...a, ...{dados:r.valores}} : null;
  } catch { return null; }
}
function assinatura24(x) {
  return JSON.stringify([x.ref,x.preco,x.loja,x.nome,x.link,x.visto,x.selo_loja,x.vendedor_aprovado,x.vendedor_txt,x.confianca?.nivel]);
}
function lote24(lista,top,obter,postado) {
  const disponiveis=lista.filter(x=>!postado(x) && (!top || x.confianca?.nivel==='verificada') && !!obter(x));
  if (!top) return disponiveis;
  return disponiveis.sort((a,b)=>{
    const u=obter(a),v=obter(b);
    return v.economia/v.ref-u.economia/u.ref || v.economia-u.economia;
  }).slice(0,5);
}
"""
INTERFACE = r"""
const bucket24='qtradar.revisoes24.'+D.plataforma+(D.demo?'.demo':'');
const confirmadas24=objeto(guardar.ler(bucket24,{},true));
const memorizar24=()=>guardar.gravar(bucket24,confirmadas24,true);
for (const x of ITENS) x.ml=D.plataforma==='Mercado Livre';
function revisada24(x,agora=Date.now()) {
  if (D.demo) return null;
  return temRevisao24(x,confirmadas24[chave(x)],agora);
}
function paraTexto24(x, r) {
  const v=r.dados;
  return {...x,link:v.url, preco_txt:reaisTxt(r.preco)+' ('+v.pagamento+')',
    variantes:false,base_txt:'',queda:null,queda_txt:'',desconto_txt:'',desconto:null,
    cupomItem:v.codigo, detalhes24:[r.frete ? 'Frete de referência '+reaisTxt(r.frete) : 'Frete grátis no CEP consultado',
      'Total no CEP consultado '+reaisTxt(r.final),v.condicao].filter(Boolean).join(' · ')};
}
function textoRevisado24(x,r) {
  const y=paraTexto24(x,r);
  let partes=corpo(y,modelo,y.cupomItem).split('\n').filter(l=>l.trim());
  partes=partes.filter(l=>!l.includes(y.link));
  const tem=t=>partes.some(l=>l.includes(t));
  if (!tem(y.nome)) partes.unshift('🔥 '+y.nome);
  if (!tem(y.preco_txt)) partes.push('💰 '+y.preco_txt);
  if (y.cupomItem && !tem(y.cupomItem)) partes.push('🎟️ Cupom: '+y.cupomItem);
  partes.push(y.detalhes24,'🛒 '+y.link);
  return partes.join('\n');
}
let edita24=null;
function montarRevisao24(){
  const dialog=el('revisao24'),f=el('conferir24'), field=k=>f.elements.namedItem(k);
  const check=['loja','destino','condicoes','precos'];
  const nomes=['total','frete','ajuste','outra','base','pagamento','codigo','condicao','url'];
  const ler=()=>{
    const v={};
    for (const k of nomes) v[k]=field(k).value.trim();
    for (const k of check) v[k]=field(k).checked;
    return v;
  };
  function mostrar(){
    if (!edita24) return;
    const a=parecer24(edita24,ler(),Date.now(),D.demo);
    el('aval24').textContent=(D.demo?'Simulação · ':'')+a.texto;
    el('aval24').className=a.ok?'liberada':'pendente';
    el('salvar24').disabled=!a.ok || D.demo;
    return a;
  }
  f.oninput=mostrar; f.onchange=mostrar;
  el('sair24').onclick=el('cancelar24').onclick=()=>dialog.close();
  dialog.onclose=()=>{edita24=null;};
  el('remover24').onclick=()=>{
    delete confirmadas24[chave(edita24)]; memorizar24();dialog.close();desenhar();
  };
  f.onsubmit=e=>{
    e.preventDefault();
    if (D.demo || !edita24 || !mostrar().ok) return;
    const x=edita24;
    confirmadas24[chave(x)]={chave:assinatura24(x),quando:Date.now(),valores:ler()};
    const salvo=memorizar24();
    dialog.close();desenhar();avisar(salvo?'Conferência válida por até 15 min.':'Conferência ativa só até recarregar.');
  };
  return x=>{
    edita24=x;f.reset();
    el('nome24').textContent=x.nome+' · '+x.loja+' · '+x.preco_txt;
    field('url').readOnly=!x.ml;
    field('url').value=x.ml?'':x.link;
    if (x.base) field('base').value=(x.base/100).toFixed(2).replace('.',',');
    if (D.demo) {
      el('tit24').textContent='Simular uma conferência';
      field('url').closest('label').style.display='none';
      f.querySelector('.checks24').style.display='none';
      el('salvar24').style.display='none';el('remover24').style.display='none';
      el('cancelar24').textContent='Fechar simulação';
      field('total').value=(x.preco/100).toFixed(2).replace('.',',');
      field('frete').value='0';field('pagamento').value='Pix';
      field('outra').value=(Math.round(x.preco*115/100)/100).toFixed(2).replace('.',',');
    }
    const r=revisada24(x);
    if (r) for (const k of nomes) field(k).value=r.dados[k];
    for(const k of check) field(k).checked=false;
    mostrar();dialog.showModal();field('total').focus();
  };
}
const abrirRevisao24=montarRevisao24();
"""

