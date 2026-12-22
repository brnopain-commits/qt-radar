"""Triagem de preços do QT Radar.

Usa a biblioteca padrão e roda sem rede. A avaliação se limita aos dados
recebidos. A conferência de vendedor, estoque, frete e cupom ocorre à parte.
O valor da comissão não influencia a triagem.

Uso
---
    from verificacao import avaliar, resumo_niveis, produto_shopee
    r = avaliar(produto, hist, tema="air fryer")
    # {"nivel": "verificada" | "provavel" | "suspeita", "motivos": [...], "pontos": 0-100}

O campo ``preco`` deve trazer o preço atual em centavos inteiros. Opcionais
são ``teto`` (priceMax em centavos), ``variantes`` (bool), desconto anunciado,
nota, vendas, nome e tipo_loja (número ou lista). A função
``produto_shopee(node)`` converte os dados de ``productOfferV2``.
``hist`` reúne a mínima diária em ``{"AAAA-MM-DD": centavos}``. Só vale a
janela [hoje - 30 dias, hoje). A mínima de hoje pode já ter expirado.

Níveis e pontos
---------------
* suspeita (0 a 29 pontos): pelo menos um alerta abaixo. Os motivos listam só os alertas.
* provavel (30 a 79): faltam evidências de queda, ou a opção exata está indefinida.
* verificada (80 a 100): preço único sem alertas e histórico que confirma a queda.
Ordenar por ``pontos`` mantém os níveis em ordem.

Regras (limiares nas constantes logo abaixo; ajustados com bom senso)
--------------------------------------------------------------------
"Mediana" é a mediana dos menores preços diários dos dias anteriores na janela.

O selo exige pelo menos sete dias distintos, preço atual pelo menos 10% abaixo
da mediana e no máximo 3% acima do menor preço observado. A mensagem informa
quantos dias foram efetivamente monitorados, mesmo com lacunas no histórico.

Suspeita (basta uma):
1. Desconto anunciado de 80% ou mais.
2. Preço isca de variação: priceMax / priceMin >= 3 (a opção barata costuma ser
   acessório ou outro modelo). Variações menores ainda precisam de conferência
   e razões de 1,5 até menos de 3 perdem cinco pontos. Faixa invertida é suspeita.
   Se o integrador envia o campo teto em branco, falta confirmar o preço único.
3. Preço acima do normal: com 3+ dias de histórico, o preço atual está mais de 10%
   acima da mediana. A partir de sete dias, preço igual ou superior à mediana
   já exclui o anúncio das oportunidades por falta de economia observada.
4. Pico artificial: nos últimos 7 dias o preço chegou a 20% ou mais acima da mediana
   dos dias anteriores (pelo menos 3 dias entre 8 e 30 dias atrás) e hoje "caiu" só
   para perto do normal (não ficou nem 5% abaixo dele).
5. Desconto inflado: a loja anuncia 30% ou mais, há 3+ dias de histórico e o preço
   atual não está nem 10% abaixo da mediana (o "preço antes" não existiu). Quando a
   queda real existe mas é bem menor que a anunciada (15 pontos percentuais ou mais),
   vira aviso, sem bônus de desconto, com -5 pontos e sem o selo "verificada" (no
   máximo "provável"). Sem histórico de 3 dias, o desconto anunciado não rende bônus.
6. Fora do tema: o nome não tem nenhuma palavra significativa do tema. Acentos e
   maiúsculas são ignorados; plural simples vira singular (fones, aspiradores, robôs,
   botões, portáteis); ignora palavras de até 2 letras, números e ligações
   (de, com, para...). Palavras do tema com 4+ letras também valem dentro de palavras
   compostas ("fryer" em "Airfryer").
7. Acessório no lugar do produto (só quando o tema não é ele mesmo um acessório):
   o nome começa por uma palavra de ``ACESSORIOS`` (capa, película, filtro, escova,
   forma, pulseira...) ou todas as menções ao tema vêm logo depois de "para", "p/" ou
   "compatível (com)". Assim "Pulseira compatível com Smartwatch" é suspeita, mas
   "Fone Bluetooth compatível com iPhone" não é.
8. Termo de isca no nome: brinde, sorteio, rifa, réplica, imitação, 1ª linha,
   1° linha, primeira linha (também no plural).
9. Menos de 50 vendas ou, fora da Shopee, nota abaixo de 4,5 quando informada.
   Na Shopee, a coleta verifica o vendedor separadamente. A nota do produto
   só contribui para a pontuação.

A faixa provável parte de 30 pontos e tem teto de 79. Os bônus consideram
loja, nota, vendas, desconto anunciado e queda observada.

Campos da Open API de afiliados da Shopee (``productOfferV2``)
------------------------------------------------------------
Confirmado (cópia em texto da documentação oficial de 16/07/2025, mais tipos em SDKs
públicos; a página oficial https://affiliate.shopee.com.br/open_api só abre com login/JS):
* ``shopType`` ([Int]): 1 = OFFICIAL_SHOP (loja oficial / Shopee Mall),
  2 = PREFERRED_SHOP (vendedor Preferido, "Star"), 4 = PREFERRED_PLUS_SHOP
  (Preferido+, "Star+"). É lista. Também é filtro de ``shopOfferV2``.
* ``isKeySeller`` (Bool): só ARGUMENTO de filtro (``productOfferV2`` e
  ``shopOfferV2``; TRUE = só "key sellers" da Shopee). Não vem nos nós da resposta.
* ``productCatIds`` ([Int]): categorias nível 1, 2 e 3, nessa ordem; 0 quando o
  nível não existe. O argumento ``productCatId`` filtra por qualquer nível (ids do
  Brasil em https://seller.shopee.com.br/edu/category-guide).
* ``priceDiscountRate`` (Int): desconto mostrado na página do produto; 10 = 10%.
  É o desconto ANUNCIADO pela loja, por isso nunca é aceito sozinho.
* ``periodStartTime`` / ``periodEndTime`` (Int, Unix em segundos): início e fim da
  oferta de comissão (o mesmo nome aparece nas campanhas de ``shopeeOfferV2`` e
  ``shopOfferV2``). Não indicam promoção de preço; não são usados aqui.
* ``commissionRate`` (String, fração: "0.0123" = 1,23%): comissão máxima total.
  ``sellerCommissionRate`` (String, fração): parte paga pelo vendedor ("Commission
  Xtra"/AMS; o argumento ``isAMSOffer`` filtra quem paga). ``shopeeCommissionRate``:
  parte paga pela Shopee. ``commission``: valor = preço x commissionRate, em reais.
* ``priceMin`` / ``priceMax`` (String, em reais), ``ratingStar`` (String, nota do
  produto na página), ``sales`` (Int).
* ``sortType`` do productOfferV2: 1 relevância, 2 mais vendidos, 3 maior preço,
  4 menor preço, 5 maior comissão.

Fontes:
* https://github.com/bestpromo/shopee-afiliates-sdk/blob/538020af109b43121d027db8adf85fce6cf47ad9/doc/shopee16-07-2025.txt
  (cópia da documentação oficial: tipos e descrições acima)
* https://github.com/bestpromo/shopee-afiliates-sdk/blob/538020af109b43121d027db8adf85fce6cf47ad9/src/models/ProductOfferList.ts
* https://github.com/RenanGalvao/saapi/blob/8fb7d2132722093ff444826961ac719a608b092d/src/saapi/queries/shop_offer_v2.py
  (OFFICIAL_SHOP = 1, PREFERRED_SHOP = 2, PREFERRED_PLUS_SHOP = 4)
* https://github.com/market-place-affiliate/commonlib/blob/82e5fcca95216362c76d138072db489fa02fe586/shopee/dto.go
  (shopType []int, productCatIds []int, priceDiscountRate int)
* https://github.com/VitorEsc/BotShopeeTelegram/blob/ad84f176ac9e3c30b946ff4814afd7903ac664ae/bot/APIShopee.md
  (resumo em português: 1 = Oficial, 2 = Preferida, 4 = Preferida+)
* https://www.affiliateshopee.com.br/documentacao (sellerCommissionRate = "comissão
  paga pelo vendedor"; isKeySeller como filtro; valores de sortType)

Suposições (não confirmadas):
* ``shopType`` vazio ou ausente = loja comum, sem selo.
* O nome dos selos no app brasileiro pode variar ("Preferido", "Indicado").
* Todos os limiares (10%, 3%, 20%, 30%, 80%, 3x, nota 4,5, 50 vendas...) são
  escolhas deste módulo, não regras da Shopee ou do Mercado Livre.
* ``ratingStar`` "0" significa produto sem avaliação.
"""
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
import re
from statistics import median
import unicodedata

__all__ = ["NIVEIS", "ACESSORIOS", "ISCAS", "avaliar", "resumo_niveis", "produto_shopee"]

NIVEIS = ("verificada", "provavel", "suspeita")
FUSO = timezone(timedelta(hours=-3))

JANELA = 30                      # dias de histórico considerados
DIAS_VERIFICAR = 7               # mínimo para "verificada"
DIAS_COMPARAR = 3                # mínimo para desconto inflado, pico e preço acima do normal
QUEDA_VERIFICADA = Decimal("0.90")   # preço <= 90% da mediana
FOLGA_MINIMO = Decimal("1.03")       # preço <= mínimo da janela + 3%
DESCONTO_INFLADO = 30
DESCONTO_IRREAL = 80
DIFERENCA_DESCONTO = 15          # pontos percentuais entre anunciado e real para avisar
RECENTES = 7                     # dias "recentes" para o pico artificial
PICO = Decimal("1.20")
VOLTA_PICO = Decimal("0.95")
ACIMA_NORMAL = Decimal("1.10")
ISCA_VARIACAO = 3
AVISO_VARIACAO = Decimal("1.5")
NOTA_MIN, NOTA_BOA = Decimal("4.5"), Decimal("4.8")
VENDAS_MIN, VENDAS_BOAS = 50, 500

LOJAS = {1: ("Loja oficial", 12), 4: ("Loja Preferida+", 9), 2: ("Loja Preferida", 6)}

# Palavras que não identificam o produto.
VAZIAS = frozenset({
    "de", "da", "do", "das", "dos", "com", "sem", "para", "pra", "por", "uma", "um", "uns",
    "umas", "e", "ou", "em", "no", "na", "nos", "nas", "o", "a", "os", "as", "the", "and",
    "for", "with", "kit", "novo", "nova", "original", "oferta", "promocao",
})
# "para"/"compatível" antes do tema indicam acessório PARA o produto.
LIGACOES = frozenset({"para", "pra", "p", "compativel", "compativeis", "compat", "for"})
# Primeira palavra do nome que indica acessório ou peça (singular, sem acento).
ACESSORIOS = frozenset({
    "capa", "capinha", "case", "pelicula", "protetor", "suporte", "pulseira", "correia",
    "refil", "filtro", "escova", "mop", "pano", "peca", "reposicao", "acessorio", "adesivo",
    "skin", "almofada", "espuma", "ponteira", "cesto", "forma", "tapete", "papel",
    "assadeira", "tampa", "soquete", "estojo",
})
# Palavras ignoradas no começo do nome antes de procurar o acessório.
INICIO_NEUTRO = VAZIAS | {"jogo", "par", "combo", "x", "un", "und", "unid", "unidade", "pcs", "pc", "c"}
# Termos de isca: (palavras normalizadas, como mostrar).
ISCAS = (
    (("brinde",), "brinde"), (("sorteio",), "sorteio"), (("rifa",), "rifa"),
    (("replica",), "réplica"), (("imitacao",), "imitação"),
    (("1", "a", "linha"), "1ª linha"), (("1", "linha"), "1° linha"),
    (("primeira", "linha"), "primeira linha"),
)


# ------------------------------------------------------------------ leitura

def _centavos(v):
    return v if type(v) is int and v > 0 else None


def _dec(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        n = Decimal(str(v).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    return n if n.is_finite() else None


def _inteiro(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v >= 0 else None
    n = _dec(v)
    return int(n) if n is not None and n >= 0 and n == int(n) else None


def _data(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _tipos_loja(v):
    itens = v if isinstance(v, (list, tuple, set, frozenset)) else [v]
    return {n for n in (_inteiro(x) for x in itens) if n}


def _historico(hist, hoje):
    """Menor preço por dia na janela [hoje - 30, hoje). Hoje e o futuro ficam de fora."""
    inicio, dias = hoje - timedelta(days=JANELA), {}
    for k, v in (hist or {}).items():
        d, c = _data(k), _centavos(v)
        if d is not None and c and inicio <= d < hoje:
            dias[d] = min(c, dias.get(d, c))
    return dias


# ----------------------------------------------------------------- formatos

def _brl(c):
    return f"R$ {c // 100:,}".replace(",", ".") + f",{c % 100:02d}"


def _pct(n):
    n = Decimal(n)
    if n == n.to_integral_value() or n >= 10:
        return f"{n.quantize(Decimal(1), rounding=ROUND_HALF_UP)}%"
    # Uma queda de 9,99% pertence à faixa abaixo de 10%, mesmo na mensagem.
    if 0 < n < Decimal("0.01"):
        return "menos de 0,01%"
    pequeno = n.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return f"{pequeno:f}".rstrip("0").rstrip(".").replace(".", ",") + "%"


def _inteiro_br(n):
    return f"{n:,}".replace(",", ".")


def _redondo(x):
    return int(Decimal(str(x)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# -------------------------------------------------------------------- texto

def _normalizar(s):
    s = unicodedata.normalize("NFKD", str(s or "")).lower()
    return "".join(c for c in s if not unicodedata.combining(c))


def _tokens(s):
    return re.findall(r"[a-z]+|[0-9]+", _normalizar(s))


def _formas(p):
    """A palavra e seus singulares prováveis (plural simples do português)."""
    f = {p}
    if len(p) > 3 and p.endswith("s"):
        f.add(p[:-1])                                   # fones, robos, lampadas
        if p.endswith("es"):
            f.add(p[:-2])                               # aspiradores
        if p.endswith(("oes", "aes", "aos")):
            f.add(p[:-3] + "ao")                        # botoes, imitacoes
        if p.endswith("ais"):
            f.add(p[:-3] + "al")                        # manuais
        if p.endswith("eis"):
            f.add(p[:-3] + "il")                        # portateis
        if p.endswith("ns"):
            f.add(p[:-2] + "m")                         # bons
    return f


def _significativas(tema):
    return [t for t in _tokens(tema) if len(t) >= 3 and not t.isdigit() and t not in VAZIAS]


def _casa(palavra, token):
    fp = _formas(palavra)
    return bool(fp & _formas(token)) or any(len(f) >= 4 and f in token for f in fp)


def _alerta_tema(nome, tema):
    """Motivo de 'fora do tema' ou 'acessório', ou None."""
    palavras = _significativas(tema)
    if not palavras:
        return None
    toks = _tokens(nome)
    compacto = "".join(toks)
    posicoes = [i for i, t in enumerate(toks) if any(_casa(w, t) for w in palavras)]
    if not posicoes and not any(len(f) >= 4 and f in compacto for w in palavras for f in _formas(w)):
        return f"Fora do tema: o nome não fala de “{tema}”"
    tema_toks = _tokens(tema)
    if any(_formas(t) & ACESSORIOS or t in LIGACOES for t in tema_toks):
        return None  # o próprio tema é um acessório ("capa para celular")
    for i, t in enumerate(toks):
        if t.isdigit() or t in INICIO_NEUTRO:
            continue
        seguinte = toks[i + 1] if i + 1 < len(toks) else ""
        if _formas(t) & ACESSORIOS and seguinte not in ("inteligente", "smart"):
            return f"Parece acessório ou peça (“{t}”), não o próprio produto"
        break
    if posicoes and all(set(toks[max(0, i - 2):i]) & LIGACOES for i in posicoes):
        return f"Parece acessório para “{tema}”, não o próprio produto"
    return None


def tema_confere(nome, tema):
    """True se o nome fala do tema e não é acessório dele. Serve para um item achado por mais de um tema."""
    return _alerta_tema(str(nome or ""), str(tema or "")) is None


def _alerta_isca(nome):
    toks = [_formas(t) for t in _tokens(nome)]
    for termo, rotulo in ISCAS:
        n = len(termo)
        for i in range(len(toks) - n + 1):
            if all(termo[j] in toks[i + j] for j in range(n)):
                return f"Nome com termo de isca: “{rotulo}”"
    return None


# ----------------------------------------------------------------- avaliação

def avaliar(produto: dict, hist: dict[str, int], tema: str | None = None,
            hoje: date | None = None) -> dict:
    """Classifica uma oferta. Veja as regras no docstring do módulo."""
    p = produto if isinstance(produto, dict) else {}
    hoje = _data(hoje) if hoje is not None else datetime.now(FUSO).date()
    if hoje is None:
        return {"nivel": "suspeita", "motivos": ["Data de consulta inválida"], "pontos": 0}
    dias = _historico(hist if isinstance(hist, dict) else {}, hoje)
    preco = _centavos(p.get("preco"))
    if preco is None:
        return {"nivel": "suspeita", "motivos": ["Falta o preço da consulta atual"],
                "pontos": 0}

    teto = _centavos(p.get("teto"))
    faixa_incompleta = "teto" in p and teto is None
    variantes = bool(p.get("variantes")) or (teto is not None and teto > preco)
    desconto = _dec(p.get("desconto"))
    desconto = desconto if desconto is not None and 0 < desconto < 100 else None
    nota = _dec(p.get("nota"))
    nota = nota if nota is not None and nota > 0 else None
    vendas = _inteiro(p.get("vendas"))
    nome = str(p.get("nome") or "")

    alertas, avisos, penalidade = [], [], 0
    precos = Decimal(preco)

    # 1-2. desconto absurdo e preço isca de variação
    if desconto is not None and desconto >= DESCONTO_IRREAL:
        alertas.append(f"Desconto de {_pct(desconto)} é bom demais para ser verdade")
    if teto and teto < preco:
        alertas.append("Preço máximo inferior ao mínimo. Confira os dados do anúncio.")
    elif teto and teto > preco:
        if teto >= preco * ISCA_VARIACAO:
            alertas.append(f"Preço isca: vai de {_brl(preco)} a {_brl(teto)}; "
                           "o valor baixo deve ser outra opção ou acessório")
        else:
            avisos.append(f"Preço muda conforme a opção: {_brl(preco)} a {_brl(teto)}")
            if teto >= precos * AVISO_VARIACAO:
                penalidade += 5

    # 3-5. histórico
    n = len(dias)
    mediana = minimo = real = None
    # Sem histórico para comparar, o desconto anunciado não vale bônus nem prova de nada.
    desconto_ok = desconto is not None and n >= DIAS_COMPARAR
    if n >= DIAS_COMPARAR:
        mediana = Decimal(str(median(dias.values())))
        minimo = min(dias.values())
        real = (mediana - precos) / mediana  # fração da queda real (negativa = subiu)
        corte = hoje - timedelta(days=RECENTES)
        antigos = [v for d, v in dias.items() if d < corte]
        recentes = [v for d, v in dias.items() if d >= corte]
        normal = Decimal(str(median(antigos))) if len(antigos) >= DIAS_COMPARAR else None
        if precos > mediana * ACIMA_NORMAL:
            alertas.append(f"Preço hoje acima do normal: {_brl(preco)} "
                           f"(costuma ser {_brl(_redondo(mediana))})")
            desconto_ok = False
        elif normal and recentes and max(recentes) >= normal * PICO and precos >= normal * VOLTA_PICO:
            alertas.append(f"Preço subiu nos últimos dias (até {_brl(max(recentes))}) e “caiu” "
                           f"só até o normal ({_brl(_redondo(normal))}): falsa queda")
            desconto_ok = False
        elif desconto is not None and desconto >= DESCONTO_INFLADO and precos > mediana * QUEDA_VERIFICADA:
            alertas.append(f"Desconto inflado. Loja anuncia {_pct(desconto)} e a mediana dos "
                           f"{n} dias monitorados foi {_brl(_redondo(mediana))}.")
            desconto_ok = False
        elif n >= DIAS_VERIFICAR and precos >= mediana:
            alertas.append(f"Sem economia frente à mediana dos {n} dias monitorados "
                           f"({_brl(_redondo(mediana))}).")
            desconto_ok = False
        elif desconto is not None and real > 0 and desconto - real * 100 >= DIFERENCA_DESCONTO:
            avisos.append(f"A loja anuncia {_pct(desconto)}, mas a queda real foi de {_pct(real * 100)}")
            desconto_ok = False
            penalidade += 5
    # Desconto anunciado bem maior que a queda real impede o selo, mesmo que a penalidade
    # não derrube a pontuação (o piso de 80 pontos da faixa verificada não a apagaria).
    descolado = (desconto is not None and real is not None and real > 0
                 and desconto - real * 100 >= DIFERENCA_DESCONTO)

    # 6-8. nome
    if tema and str(tema).strip():
        alerta = _alerta_tema(nome, str(tema).strip()) if nome.strip() else \
            f"Fora do tema: produto sem nome para conferir “{str(tema).strip()}”"
        if alerta:
            alertas.append(alerta)
    alerta = _alerta_isca(nome)
    if alerta:
        alertas.append(alerta)

    # 9. reputação
    if p.get("origem") != "shopee" and nota is not None and nota < NOTA_MIN:
        alertas.append(f"Nota baixa: {nota:.1f} (mínimo 4,5)".replace(".", ",", 1))
    if vendas is not None and vendas < VENDAS_MIN:
        alertas.append(f"Poucas vendas: {vendas} (mínimo {VENDAS_MIN})")

    # qualidade (bônus de provável/verificada)
    qualidade, positivos = 0, []
    tipos = _tipos_loja(p.get("tipo_loja"))
    for codigo, (rotulo, bonus) in LOJAS.items():
        if codigo in tipos:
            qualidade += bonus
            positivos.append(rotulo)
            break
    if nota is not None and nota >= NOTA_BOA:
        qualidade += 10
        rotulo = "Nota do produto" if p.get("origem") == "shopee" else "Nota"
        positivos.append(f"{rotulo} {nota:.1f}".replace(".", ","))
    elif nota is not None and nota >= NOTA_MIN:
        qualidade += 4
    if vendas is not None and vendas >= VENDAS_BOAS:
        qualidade += 10
        positivos.append(f"{_inteiro_br(vendas)} vendas")
    elif vendas is not None and vendas >= VENDAS_MIN:
        qualidade += 3
    if desconto_ok and 10 <= desconto <= 60:
        qualidade += 6
        positivos.append(f"Desconto anunciado de {_pct(desconto)}")

    if alertas:
        pontos = _redondo(qualidade / 4) + 15 - 10 * (len(alertas) - 1)
        return {"nivel": "suspeita", "motivos": alertas, "pontos": max(0, min(29, pontos))}

    queda = real * 100 if real is not None else Decimal(0)
    if (not variantes and not faixa_incompleta and not descolado and n >= DIAS_VERIFICAR
            and precos <= mediana * QUEDA_VERIFICADA and preco <= minimo * FOLGA_MINIMO):
        if preco <= minimo:
            principal = (f"Menor preço frente aos {n} dias monitorados. {_brl(preco)} fica "
                         f"{_pct(queda)} abaixo da mediana de {_brl(_redondo(mediana))}.")
        else:
            principal = (f"Quase o menor preço frente aos {n} dias monitorados. {_brl(preco)} "
                         f"(mínimo {_brl(minimo)}, mediana {_brl(_redondo(mediana))})")
        pontos = 80 + min(10, float(queda) / 3) + qualidade / 5 - penalidade
        return {"nivel": "verificada", "motivos": [principal, *avisos, *positivos],
                "pontos": max(80, min(100, _redondo(pontos)))}

    if variantes:
        historia = "Confira a opção exata. Há variações de preço neste anúncio."
    elif faixa_incompleta:
        historia = "Sem preço máximo válido. Confira se o valor pertence à opção desejada."
    elif n == 0:
        historia = f"Sem histórico de preço ainda (precisa de {DIAS_VERIFICAR} dias para confirmar)"
    elif n < DIAS_VERIFICAR:
        historia = f"Histórico curto: {n} de {DIAS_VERIFICAR} dias para confirmar o preço"
    elif queda >= 10:
        historia = (f"{_pct(queda)} abaixo do comum, mas já esteve mais barato nos {n} dias monitorados "
                    f"({_brl(minimo)})")
    elif queda > 0:
        historia = f"Pouca queda: {_pct(queda)} abaixo do comum ({_brl(_redondo(mediana))})"
    else:
        historia = f"Preço normal para este produto (costuma ser {_brl(_redondo(mediana))})"
    bonus_hist = min(5, float(queda) / 2) if n >= DIAS_VERIFICAR and queda > 0 else 0
    pontos = 30 + qualidade + bonus_hist - penalidade
    return {"nivel": "provavel", "motivos": [historia, *avisos, *positivos],
            "pontos": max(30, min(79, _redondo(pontos)))}


def resumo_niveis(itens: Iterable) -> dict:
    """Conta itens por nível. Aceita resultados de ``avaliar`` ou dicionários que os
    guardam em ``confianca`` ou ``verificacao``. Níveis desconhecidos são ignorados."""
    contagem = dict.fromkeys(NIVEIS, 0)
    for x in itens or ():
        if not isinstance(x, dict):
            continue
        nivel = x.get("nivel")
        for chave in ("confianca", "verificacao"):
            if nivel is None and isinstance(x.get(chave), dict):
                nivel = x[chave].get("nivel")
        if nivel in contagem:
            contagem[nivel] += 1
    return contagem


def produto_shopee(node: dict) -> dict:
    """Converte um nó de ``productOfferV2`` no dicionário que ``avaliar`` espera.

    Chaves extras (``comissao_vendedor``, ``categorias``, ``fim_comissao``) não são
    usadas por ``avaliar``; servem para o painel."""
    n = node if isinstance(node, dict) else {}

    def reais(v):
        d = _dec(v)
        return _redondo(d * 100) if d is not None and d > 0 else None

    def fracao_pct(v):
        d = _dec(v)
        if d is None or d < 0:
            return None
        return d * 100 if d < 1 else d  # documentado como fração; aceita percentual

    try:
        fim = _inteiro(n.get("periodEndTime"))
        fim = datetime.fromtimestamp(fim, FUSO).date() if fim else None
    except (OverflowError, OSError, ValueError):
        fim = None
    categorias = n.get("productCatIds")
    return {
        "origem": "shopee", "preco": reais(n.get("priceMin")), "teto": reais(n.get("priceMax")),
        "desconto": _dec(n.get("priceDiscountRate")), "nota": _dec(n.get("ratingStar")),
        "vendas": _inteiro(n.get("sales")), "nome": str(n.get("productName") or ""),
        "loja": str(n.get("shopName") or ""), "tipo_loja": n.get("shopType"),
        "comissao": fracao_pct(n.get("commissionRate")),
        "comissao_vendedor": fracao_pct(n.get("sellerCommissionRate")),
        "categorias": [c for c in (_inteiro(x) for x in categorias) if c]
        if isinstance(categorias, list) else [],
        "fim_comissao": fim,
    }
