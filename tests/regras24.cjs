const check = require('node:assert/strict');
const now=Date.parse('2026-12-20T13:00:00-03:00');
const x={ref:'test',ml:false,nome:'Air fryer',atual:true,visto:'2026-12-20T12:55:00-03:00',link:'https://s.shopee.com.br/abc',
  confianca:{nivel:'verificada'},afiliado:true,preco:24900,selo_loja:'Oficial',vendedor_aprovado:true};
const v={total:'249',frete:'0',ajuste:'0',base:'339',outra:'300',loja:true,destino:true,condicoes:true,
  precos:true,url:x.link,pagamento:'Pix',codigo:'CUPOM10',condicao:''};
const a=parecer24(x,v,now);
check.equal(a.ok,true);
check.equal(a.economia,5100);
check.equal(a.classe,'POSTA FORTE');
check.equal(parecer24(x,{...v,total:'149',codigo:''},now).ok,false);
check.equal(parecer24(x,{...v,total:'149',codigo:'',condicao:'Desconto automático no app'},now).ok,true);
check.equal(parecer24({...x,preco:0},v,now).ok,false);
check.equal(parecer24(x,{...v,total:'219,90',outra:'252,89',ajuste:'10'},now,true).ok,false);
check.equal(cents24('1.299,91'),129991);
check.equal(cents24('199.991'),null);
check.equal(cents24('-1'),null);
check.equal(parecer24(x,{...v,total:'274',frete:'25',outra:'269'},now).ok,false);
check.equal(parecer24(x,{...v,total:'270',outra:'300'},now).ok,true);
check.equal(parecer24(x,{...v,total:'270',ajuste:'0,01'},now).ok,false);
for(const campo of ['loja','destino','condicoes','precos'])check.equal(parecer24(x,{...v,[campo]:false},now).ok,false);
for(const campo of ['base','outra','frete','total','pagamento'])check.equal(parecer24(x,{...v,[campo]:''},now).ok,false);
for(const alteracao of [{atual:false},{visto:null},{visto:'2026-12-20T12:30:00-03:00'},{afiliado:false},
  {variantes:true},{vendedor_aprovado:false},{vendedor_aprovado:undefined},{confianca:{nivel:'suspeita'}},{confianca:undefined}])
  check.equal(parecer24({...x,...alteracao},v,now).ok,false);
const ml={...x,ml:true,afiliado:false,link:'https://produto.mercadolivre.com.br/MLB-12345678'};
check.equal(parecer24(ml,{...v,url:'https://meli.la/abc'},now).ok,true);
for (const url of [ml.link,'https://meli.la.invalid/abc','https://meli.la/abc?session_id=x','javascript:confirm(1)', 'https://user@meli.la/abc'])
  check.equal(parecer24(ml,{...v,url},now).ok,false);
const r={chave:assinatura24(x),quando:now,valores:v};
check.ok(temRevisao24(x,r,now));
check.equal(temRevisao24(x,r,now+15*60000),null);
check.equal(temRevisao24({...x,preco:22900},r,now),null);
check.equal(temRevisao24({...x,link:'https://s.shopee.com.br/novo'},r,now),null);
const candidatos=Array.from({length:9},(_,i)=>({...x,id:i}));
candidatos[0].confianca={nivel:'provavel'};
candidatos[1].confianca={nivel:'suspeita'};
const obter=t=>t.id===1?null:{economia:9-t.id,ref:10};
check.deepEqual(lote24(candidatos,true,obter,t=>t.id===2).map(t=>t.id),[3,4,5,6,7]);
check.equal(lote24(candidatos.slice(0,3),true,obter,t=>t.id===2).length,0);
check.equal(lote24(candidatos.slice(0,2),false,obter,()=>false).length,1);

