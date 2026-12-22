"""Ganhos | o que de fato vendeu e quanto rendeu (relatório da Open API de afiliados da Shopee).

Recebe o `api` do QT Radar (chamável `api(query) -> dict` com o campo `data` da resposta) e não
importa qt_radar. As exceções do cliente (Parar, Interromper, SemDados, ErroCampos, ErroInterno)
são reconhecidas pelo nome da classe. Somente leitura: nada é postado, comprado ou alterado.

ESQUEMA PESQUISADO EM 20/12/2026 (nenhuma chamada real foi feita daqui; não havia credenciais)

Fontes
  [A] Cópia da documentação oficial (affiliate.shopee.com.br/open_api), conversionReport e
      validatedReport: github.com/LucasEMourao/price-alert-skill/blob/main/docs/GetConversionReport.md
      e .../docs/GetValidatedReport.md
  [B] Cópia da documentação oficial de 16/07/2025 (productOfferV2 e "Important notes"):
      github.com/bestpromo/shopee-afiliates-sdk/blob/main/doc/shopee16-07-2025.txt
  [C] Documentação não oficial: https://www.affiliateshopee.com.br/documentacao
  [D] Resposta real de exemplo do Brasil (500 conversões, nov/2026):
      github.com/Santosl2/shopee-affiliate-stats-panel/blob/main/response.json
  [E] Clientes brasileiros em uso: github.com/consultor-frederico/shopee-auto-ofertas
      (src/vendas.py, src/shopee.py, src/teste_shopee.py), github.com/Jurandy1/Afiliadoteste
      (functions/index.js), github.com/brunotropolis/ofertas-beta (scripts/build_shopee_vendas_sync.mjs)

conversionReport: confirmado em [A][B][C], usado em [D][E]
  Argumentos: purchaseTimeStart, purchaseTimeEnd (Int, segundos Unix), limit (Int, máximo 500 por
  página [A][B]), scrollId (String). Há outros filtros (completeTimeStart/End, orderStatus,
  buyerType, device, fraudStatus...) que este módulo não usa.
  nodes: purchaseTime (Int), conversionId (Int64), totalCommission (String), utmContent (String:
  os subIds do link unidos por "-", ex. "whatsapp----" [D]), orders { orderId (String),
  orderStatus (UNPAID | PENDING | COMPLETED | CANCELLED), items { itemId (Int64), itemName,
  itemPrice (String, preço unitário), qty (Int), itemTotalCommission (String),
  displayItemStatus (String, situação do item combinando pedido e fraude), modelId (Int64) } }.
  pageInfo { hasNextPage, scrollId } (também limit).
  Formatos vistos em [D]: valores em texto com até 4 casas ("16.3989", "95.9"); qty, itemId e
  purchaseTime inteiros; displayItemStatus em PENDING/COMPLETED/CANCELLED/UNPAID e, em 1 caso,
  item CANCELLED dentro de pedido COMPLETED (por isso a situação do item tem prioridade); itens
  cancelados às vezes ainda trazem comissão diferente de zero (por isso são excluídos pela situação).
  Regras [A][B]: o scrollId vale uma vez e por 30 s; a consulta SEM scrollId exige intervalo maior
  que 30 s; só os últimos 3 meses podem ser consultados ("Recent 3 Months"; fora disso, erro).
  Limite geral: 2000 chamadas/hora em [B]; [E, jeffmonteiroo/shopee-br-affiliate-mcp] cita 8000/h
  no portal BR em 10/2026.
validatedReport: confirmado em [A][C] (validationId Int64 do faturamento, limit, scrollId;
  mesmos nodes/orders/items + refundAmount, netCommission). Não é usado: exige o validationId de
  cada fechamento, que só aparece no painel de faturamento.
productOfferV2: confirmado em [B][C]
  sortType: 1 relevância, 2 mais vendidos, 3 maior preço, 4 menor preço, 5 maior taxa de comissão
  (COMMISSION_DESC). listType: 0 todos, 1 maior comissão, 2 top performance... mas [B] diz que
  listType só pode ser usado com matchId e NÃO com o resto (keyword, sortType): não serve para
  "maior comissão dentro de um tema", e [E] registrou em 10/2026 que listType:1 volta vazio.
  isAMSOffer (Bool): true = só ofertas em que o vendedor paga comissão extra (Comissão Xtra).
  Campos: commissionRate (fração, "0.25" = 25%), commission (valor = preço x taxa),
  sellerCommissionRate, shopeeCommissionRate, além dos campos básicos já usados pelo radar.

Suposições (não confirmadas em documentação)
  - Fim do período inclusivo (o exemplo oficial usa ...999 como fim): janelas não se sobrepõem.
  - Não há limite documentado de dias POR consulta; janelas de 30 dias são escolha conservadora
    (clientes públicos usam de 4 a 90 dias). O recuo máximo é de 89 dias (o menor "3 meses").
  - isAMSOffer combinado com keyword e sortType: não vedado na documentação e usado em [E].
  - O relatório costuma atrasar 1 a 2 dias (observação de [E], não da documentação).
  - O total pode diferir alguns centavos do portal: cada item é arredondado para centavos.

Situação considerada por item
  COMPLETED ainda pode sofrer ajustes antes do pagamento. PENDING entra na previsão.
  UNPAID, CANCELLED, INVALID e FRAUD ficam fora, mesmo se o outro campo indicar conclusão.
  Um status ausente ou desconhecido na API deixa a apuração incompleta.
  O resumo não substitui a validação de pagamento da Shopee.

API pública
  consultar_conversoes(api, inicio, fim, limite=500, max_paginas=10, *, agora=None,
                       dormir=time.sleep, mostrar=None, janela_dias=30) -> Conversoes
  resumo(conversoes, periodo_txt) -> dict no contrato do painel
  ganhos_do_periodo(api, dias=30, *, demo=False, agora=None, dormir=time.sleep, mostrar=None)
                       -> dict no contrato do painel (nunca levanta exceção)
  variantes_maior_comissao(tema, limite, campos_base=CAMPOS_PRODUTO_BASE) -> [(filtro, campos)]
  variantes_comissao_extra(tema, limite, campos_base=CAMPOS_PRODUTO_BASE) -> [(filtro, campos)]
  ordenar_por_comissao(nodes) -> nodes do productOfferV2 do que paga mais ao que paga menos
  comissao_estimada(node) -> centavos por venda de um produto do productOfferV2 (ou None)
  simular_conversoes(agora=None) -> Conversoes fictícias (modo demonstração)
  periodo_ultimos_dias(dias, agora=None) -> (inicio, fim, texto)
  normalizar(nodes), janelas(inicio_ts, fim_ts, dias), status_normalizado(item, pedido),
  centavos(v) -> int ou None, brl(centavos) -> "R$ 1.234,56"
  consultar_conversoes não levanta as exceções da API (nem Parar): veja .falha/.avisos/.parcial.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import re
import time

FUSO = timezone(timedelta(hours=-3))
DIA = 86400

LIMITE_PAGINA = 500           # máximo por página [A][B]
JANELA_DIAS = 30              # suposição conservadora
HISTORICO_DIAS = 89           # "Recent 3 Months" [B]; 89 é o menor intervalo de 3 meses
INTERVALO_NOVA_CONSULTA = 31  # consulta sem scrollId exige mais de 30 s [A][B]

# Igual a qt_radar.SHOPEE_CAMPOS_BASE (repetido aqui para não importar qt_radar).
CAMPOS_PRODUTO_BASE = ("itemId productName priceMin priceMax priceDiscountRate "
                       "sales ratingStar shopName offerLink productLink imageUrl")
CAMPOS_COMISSAO = "commissionRate commission"
CAMPOS_COMISSAO_DETALHE = "sellerCommissionRate shopeeCommissionRate"
ORDEM_MAIOR_COMISSAO = 5      # sortType COMMISSION_DESC [B][C]

CONCLUIDO, PENDENTE, NAO_PAGO, CANCELADO = "concluido", "pendente", "nao_pago", "cancelado"
CONTA_NO_TOTAL = (CONCLUIDO, PENDENTE)

# Formas da consulta do relatório, da mais completa à mais simples. A primeira aceita fica.
_ITENS = ("itemId itemName itemPrice qty itemTotalCommission displayItemStatus modelId",
          "itemId itemName itemPrice qty itemTotalCommission",
          "itemId itemName itemTotalCommission")
FORMAS_RELATORIO = (
    "purchaseTime conversionId totalCommission utmContent orders{orderId orderStatus items{"
    + _ITENS[0] + "}}",
    "purchaseTime conversionId totalCommission utmContent orders{orderId orderStatus items{"
    + _ITENS[1] + "}}",
    "purchaseTime conversionId totalCommission orders{orderId orderStatus items{" + _ITENS[2] + "}}",
)


class Conversoes(list):
    """Lista de vendas normalizadas, com o que aconteceu na consulta.

    avisos: textos para o usuário; falha: motivo quando nada pôde ser lido; parcial: parte do
    período ficou de fora; demo: dados fictícios; paginas: páginas lidas com sucesso.
    """

    def __init__(self, itens=()):
        super().__init__(itens)
        self.avisos = []
        self.falha = None
        self.parcial = False
        self.demo = False
        self.paginas = 0


# ------------------------------------------------------------------ utilidades

def _objeto(v):
    return v if isinstance(v, dict) else {}


def _lista(v):
    return v if isinstance(v, list) else []


def _texto(v, tamanho=200):
    """Uma linha limpa, sem caracteres de controle."""
    s = "".join(c if c.isprintable() else " " for c in str(v if v is not None else ""))
    s = " ".join(s.split())
    return s if len(s) <= tamanho else s[:tamanho - 1].rstrip() + "…"


def _numero(v):
    """ID numérico como texto ("123"); vazio se não for um inteiro positivo."""
    if isinstance(v, bool):
        return ""
    s = str(v if v is not None else "").strip()
    return s if re.fullmatch(r"[1-9][0-9]{0,19}", s) else ""


def _decimal(v):
    """Número de texto ou número. Aceita "16.3989", "12,5", "1.234,56", "R$ 9,90". None se inválido."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, Decimal)):
        n = Decimal(v)
    else:
        s = str(v).strip().removeprefix("R$").strip()
        if len(s) > 64:
            return None
        if "," in s and "." in s:
            if re.fullmatch(r"-?[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]+", s):
                s = s.replace(".", "").replace(",", ".")
            elif re.fullmatch(r"-?[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]+", s):
                s = s.replace(",", "")
            else:
                return None
        else:
            s = s.replace(",", ".")
        if not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?|-?\.[0-9]+", s):
            return None
        try:
            n = Decimal(s)
        except InvalidOperation:
            return None
    return n if n.is_finite() else None


def centavos(v):
    """Reais (texto ou número) em centavos inteiros, ROUND_HALF_UP. None se inválido ou absurdo."""
    n = _decimal(v)
    if n is None or n.copy_abs() > Decimal("99999999.99"):
        return None
    return int((n * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def brl(c):
    """Centavos em texto brasileiro: 123456 -> "R$ 1.234,56"."""
    c = int(c or 0)
    sinal, c = ("-" if c < 0 else ""), abs(c)
    return f"{sinal}R$ {c // 100:,}".replace(",", ".") + f",{c % 100:02d}"


def _data_iso(ts):
    n = _decimal(ts)
    if n is None or n <= 0 or n != n.to_integral_value():
        return ""
    try:
        return datetime.fromtimestamp(int(n), FUSO).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def _sub_id(utm):
    """utmContent "whatsapp-grupo1---" -> "whatsapp-grupo1"; "----" -> ""."""
    s = _texto(utm, 120).rstrip("-")
    return s if any(c.isalnum() for c in s) else ""


def _pedido(v):
    if isinstance(v, bool):
        return ""
    s = _texto(v, 60)
    return s if re.fullmatch(r"[A-Za-z0-9_-]{1,60}", s) else ""


def status_normalizado(item_status, pedido_status=None):
    """Aceita conclusão explícita. Cancelamento e falta de pagamento têm precedência."""
    estados = (_texto(item_status, 40).upper(), _texto(pedido_status, 40).upper())
    for st in estados:
        if any(p in st for p in ("CANCEL", "INVALID", "FRAUD", "REJECT", "REFUND", "RETURN")):
            return CANCELADO, st
    if "UNPAID" in estados:
        return NAO_PAGO, "UNPAID"
    bruto = estados[0] or estados[1]
    if bruto == "COMPLETED":
        return CONCLUIDO, bruto
    return PENDENTE, bruto  # formato compatível, sem confirmar estados desconhecidos


def _instante(v, fim):
    """datetime, date ou segundos Unix em segundos Unix. date: início 00:00, fim 23:59:59 (-03:00)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, datetime):
        return int((v if v.tzinfo else v.replace(tzinfo=FUSO)).timestamp())
    if isinstance(v, date):
        hora = (23, 59, 59) if fim else (0, 0, 0)
        return int(datetime(v.year, v.month, v.day, *hora, tzinfo=FUSO).timestamp())
    if isinstance(v, int):
        return v
    return None


def janelas(inicio_ts, fim_ts, dias=JANELA_DIAS):
    """Divide [inicio, fim] (inclusivo) em janelas de até `dias` dias, sem sobreposição.

    "Últimos 30 dias" (agora - 30 dias até agora, fim incluído) cabe numa janela só.
    """
    passo = max(1, int(dias)) * DIA
    saida, a = [], inicio_ts
    while a <= fim_ts:
        b = min(a + passo, fim_ts)
        saida.append((a, b))
        a = b + 1
    return saida


def _dm(ts, ano=True):
    return datetime.fromtimestamp(ts, FUSO).strftime("%d/%m/%Y" if ano else "%d/%m")


def periodo_ultimos_dias(dias, agora=None):
    """(inicio, fim, texto) dos últimos `dias` dias até agora, no fuso -03:00."""
    agora = agora or datetime.now(FUSO)
    if agora.tzinfo is None:
        agora = agora.replace(tzinfo=FUSO)
    dias = max(1, min(int(dias), HISTORICO_DIAS))
    inicio = (agora - timedelta(days=dias)).astimezone(FUSO)
    txt = (f"últimos {dias} dias ({_dm(int(inicio.timestamp()), False)} a "
           f"{_dm(int(agora.timestamp()))})")
    return inicio, agora, txt


# ------------------------------------------------------------- erros do cliente

def _classes(e):
    return {c.__name__ for c in type(e).__mro__}


def _erro_de_campos(e):
    """A Shopee recusou a forma da consulta (ErroCampos/ErroInterno ou mensagem equivalente)."""
    msg = str(e).lower()
    return bool({"ErroCampos", "ErroInterno"} & _classes(e)) or "cannot query field" in msg or "11001" in msg


def _para_tudo(e):
    """Credencial recusada, limite de consultas ou sem conexão: não adianta seguir."""
    return bool({"Parar", "Interromper"} & _classes(e))


def _explicar(e):
    msg = _texto(e, 160)
    nomes = _classes(e)
    if "Parar" in nomes:
        return "a Shopee recusou o acesso ao relatório" + (f" ({msg})" if msg else "")
    if {"ErroCampos", "ErroInterno"} & nomes:
        return "a Shopee recusou a consulta do relatório" + (f" ({msg})" if msg else "")
    if {"SemDados", "Interromper"} & nomes:
        return msg or "sem resposta da Shopee"
    return f"erro inesperado ({msg or type(e).__name__})"


# ------------------------------------------------------------ relatório

def _consulta(inicio_ts, fim_ts, limite, scroll, campos):
    extra = ",scrollId:" + json.dumps(scroll) if scroll else ""
    return ("{conversionReport(purchaseTimeStart:" + str(inicio_ts) + ",purchaseTimeEnd:" + str(fim_ts)
            + ",limit:" + str(limite) + extra + "){nodes{" + campos
            + "}pageInfo{hasNextPage scrollId}}}")


def _scroll_ok(v):
    return isinstance(v, str) and bool(v.strip()) and len(v) <= 2048 and v.isprintable()


def normalizar(nodes):
    """Nodes do conversionReport em linhas, uma por item vendido."""
    saida = []
    for node in _lista(nodes):
        node = _objeto(node)
        base = {"data": _data_iso(node.get("purchaseTime")),
                "sub_id": _sub_id(node.get("utmContent")),
                "conversao": _numero(node.get("conversionId"))}
        linhas = []
        pedidos = _lista(node.get("orders"))
        for ordem in pedidos:
            ordem = _objeto(ordem)
            pedido = _pedido(ordem.get("orderId"))
            status_pedido, _ = status_normalizado(None, ordem.get("orderStatus"))
            for item in _lista(ordem.get("items")):
                item = _objeto(item)
                status, original = status_normalizado(item.get("displayItemStatus"), ordem.get("orderStatus"))
                qtd = _decimal(item.get("qty"))
                qtd_ok = qtd is not None and 1 <= qtd <= 2147483647 and qtd == qtd.to_integral_value()
                comissao = centavos(item.get("itemTotalCommission"))
                linhas.append(dict(
                    base, pedido=pedido, status=status, status_original=original, status_pedido=status_pedido,
                    item_id=_numero(item.get("itemId")), modelo=_numero(item.get("modelId")),
                    nome=_texto(item.get("itemName"), 120) or "Produto sem nome",
                    preco_centavos=centavos(item.get("itemPrice")),
                    comissao_centavos=comissao if comissao is not None else 0,
                    comissao_ausente=comissao is None, status_ausente=status == PENDENTE and original != "PENDING",
                    qtd=int(qtd) if qtd_ok else 1, qtd_ausente=not qtd_ok))
        if not linhas and len(pedidos) == 1:
            # Jamais atribuir o total de vários pedidos à situação do primeiro.
            unico = _objeto(pedidos[0])
            status, original = status_normalizado(None, unico.get("orderStatus"))
            total = centavos(node.get("totalCommission"))
            if total is None and status in CONTA_NO_TOTAL:
                continue
            linhas.append(dict(base, pedido=_pedido(unico.get("orderId")), sem_itens=True,
                               status_pedido=status,
                               status_ausente=status == PENDENTE and original != "PENDING",
                               status=status, status_original=original, item_id="", modelo="",
                               nome="Pedido sem itens detalhados", preco_centavos=None,
                               comissao_centavos=total or 0, qtd=0))
        saida.extend(linhas)
    return saida


def _parcial(rel, aviso):
    rel.parcial = True
    if aviso not in rel.avisos:
        rel.avisos.append(aviso)


def _conciliar(linhas, rel):
    """Uma linha por pedido, produto e modelo, inclusive ao mudar de página ou conversão.

    Prefere detalhes ao total agregado. Entre cópias divergentes, cancelamento e
    compra não paga prevalecem. Divergências de valor exigem conferência manual.
    """
    por_item, bloqueios, detalhados, modelos = {}, {}, set(), set()
    for linha in linhas:
        if not isinstance(linha, dict):
            _parcial(rel, "Há registros sem dados de venda.")
            continue
        pedido = _pedido(linha.get("pedido"))
        item, modelo = _numero(linha.get("item_id")), _numero(linha.get("modelo"))
        if not pedido or (not item and not linha.get("sem_itens")):
            _parcial(rel, "Vendas sem identificação suficiente ficaram fora da soma.")
            continue
        st = linha.get("status")
        if st not in (CONCLUIDO, PENDENTE, CANCELADO, NAO_PAGO):
            _parcial(rel, "Vendas com situação desconhecida ficaram fora da soma.")
            continue
        if linha.get("status_pedido") in (NAO_PAGO, CANCELADO) and bloqueios.get(pedido) != CANCELADO:
            bloqueios[pedido] = linha["status_pedido"]
        if item:
            detalhados.add(pedido)
        if modelo:
            modelos.add((pedido, item))
        chave = pedido, item, modelo
        anterior = por_item.get(chave)
        atual = dict(linha, pedido=pedido, item_id=item, modelo=modelo)
        if anterior:
            anteriores = anterior["status"], st
            if CANCELADO in anteriores:
                atual["status"] = CANCELADO
            elif NAO_PAGO in anteriores:
                atual["status"] = NAO_PAGO
            elif PENDENTE in anteriores:
                atual["status"] = PENDENTE
            campos = ("comissao_centavos", "qtd", "comissao_ausente", "status_ausente", "qtd_ausente")
            if anterior.get("conflito") or any(anterior.get(k) != atual.get(k) for k in campos):
                atual["conflito"] = True
        por_item[chave] = atual
    saida = []
    for (pedido, item, modelo), x in por_item.items():
        if not item and pedido in detalhados:
            continue
        if not modelo and (pedido, item) in modelos:
            _parcial(rel, "Variação sem identificação sobreposta a registros detalhados. Confira o pedido.")
            continue
        if pedido in bloqueios:
            x["status"] = bloqueios[pedido]
        c = x.get("comissao_centavos")
        invalido = not isinstance(c, int) or isinstance(c, bool) or abs(c) > 9999999999
        if x["status"] in CONTA_NO_TOTAL:
            if x.get("conflito") or x.get("status_ausente") or x.get("comissao_ausente") or invalido:
                _parcial(rel, "Há comissões ausentes, divergentes ou sem situação válida. Foram excluídas da soma.")
                continue
            if x.get("sem_itens") or x.get("qtd_ausente"):
                _parcial(rel, "Há compras sem quantidade ou detalhamento. A contagem de itens é parcial.")
            if c < 0:
                _parcial(rel, "A soma inclui um ajuste negativo. Confira o fechamento na Shopee.")
        elif invalido or x.get("conflito"):
            x["comissao_centavos"] = 0
        saida.append(x)
    return saida


def consultar_conversoes(api, inicio, fim, limite=LIMITE_PAGINA, max_paginas=10, *, agora=None,
                         dormir=time.sleep, mostrar=None, janela_dias=JANELA_DIAS):
    """Vendas entre `inicio` e `fim` (datetime, date ou segundos Unix), já normalizadas.

    Cada linha: {pedido, data (ISO -03:00), status, item_id, nome, preco_centavos,
    comissao_centavos, sub_id} e também qtd, conversao, modelo, status_original.
    Respeita os últimos 89 dias, divide em janelas de `janela_dias`, espera 31 s antes de cada
    consulta nova sem scrollId e lê no máximo `max_paginas` por janela. Não levanta exceção da
    API: o que falhar vai para `.falha` (nada lido) ou `.avisos` com `.parcial = True`.
    `mostrar`: função opcional para mensagens de andamento (ex.: print).
    """
    res = Conversoes()
    agora = agora or datetime.now(FUSO)
    agora_ts = int((agora if agora.tzinfo else agora.replace(tzinfo=FUSO)).timestamp())
    ini, fi = _instante(inicio, False), _instante(fim, True)
    if ini is None or fi is None:
        res.falha = "período inválido"
        return res
    fi = min(fi, agora_ts)
    piso = agora_ts - HISTORICO_DIAS * DIA
    if ini < piso:
        ini = piso
        res.avisos.append(f"A Shopee só mostra os últimos 3 meses; o período começa em {_dm(ini)}.")
    if ini > fi:
        res.falha = "período vazio ou no futuro"
        return res
    try:
        limite = max(1, min(int(limite), LIMITE_PAGINA))
        max_paginas = max(1, int(max_paginas))
    except (TypeError, ValueError):
        limite, max_paginas = LIMITE_PAGINA, 10

    forma, consultas_novas, erros, parar = 0, 0, [], False
    for a, b in janelas(ini, fi, janela_dias):
        if parar:
            break
        scroll, paginas, cursores = None, 0, set()
        while True:
            if scroll is None:
                if consultas_novas:
                    if mostrar:
                        mostrar(f"  Relatório de vendas: aguardando {INTERVALO_NOVA_CONSULTA} s "
                                "(regra da Shopee entre consultas)...")
                    dormir(INTERVALO_NOVA_CONSULTA)
                consultas_novas += 1
            try:
                dados = api(_consulta(a, b, limite, scroll, FORMAS_RELATORIO[forma]))
            except Exception as e:  # o cliente tem várias classes; ver _classes
                if scroll is None and _erro_de_campos(e) and forma + 1 < len(FORMAS_RELATORIO):
                    forma += 1  # mesma janela, consulta mais simples
                    if mostrar:
                        mostrar("  A Shopee recusou o relatório; tentando uma forma mais simples...")
                    continue
                erros.append((_dm(a, False) + " a " + _dm(b, False), _explicar(e)))
                parar = _para_tudo(e)
                break
            rel = _objeto(_objeto(dados).get("conversionReport"))
            if not isinstance(rel.get("nodes"), list):
                erros.append((_dm(a, False) + " a " + _dm(b, False), "relatório ausente ou inválido"))
                break
            paginas += 1
            res.paginas += 1
            for node in rel["nodes"]:
                ts = _decimal(_objeto(node).get("purchaseTime"))
                if ts is None or not a <= ts <= b or ts != ts.to_integral_value():
                    _parcial(res, "Conversões sem data válida ou fora do período foram excluídas.")
                    continue
                linhas = normalizar([node])
                if not linhas or any(not _lista(_objeto(o).get("items")) for o in _lista(node.get("orders"))):
                    _parcial(res, "Há pedidos sem detalhamento. Não foi possível conferir todos os itens.")
                res.extend(linhas)
            info = _objeto(rel.get("pageInfo"))
            if not isinstance(info.get("hasNextPage"), bool):
                _parcial(res, "A Shopee não confirmou se o relatório chegou à última página.")
                break
            if not info["hasNextPage"]:
                break
            if not _scroll_ok(info.get("scrollId")):
                _parcial(res, "A Shopee indicou mais vendas, mas não mandou a próxima página.")
                break
            if info["scrollId"] in cursores:
                _parcial(res, "A paginação se repetiu. A leitura foi interrompida para evitar duplicação.")
                break
            if paginas >= max_paginas:
                res.parcial = True
                res.avisos.append(f"Leitura parada em {max_paginas} páginas de {limite} conversões "
                                  f"({_dm(a, False)} a {_dm(b, False)}); pode haver mais vendas.")
                break
            scroll = info["scrollId"]
            cursores.add(scroll)
    res[:] = _conciliar(res, res)
    if erros:
        if not res.paginas:
            res.falha = erros[0][1]
        else:
            res.parcial = True
            for trecho, motivo in erros:
                res.avisos.append(f"Vendas de {trecho} não foram lidas: {motivo}.")
            if parar:
                res.avisos.append("A leitura parou antes do fim do período.")
    return res


# ------------------------------------------------------------------ resumo

def resumo(conversoes, periodo_txt):
    """Resumo para o painel.

    Contrato: {"periodo", "total_txt", "pedidos", "itens", "top": [{"nome", "ganho_txt",
    "pedidos"}] (até 5, por comissão), "aviso": str ou None}. Extras: total_centavos,
    confirmado_txt/_centavos, pendente_txt/_centavos, nao_pago_txt, nao_pagos, cancelados,
    canais (top 5 por sub_id), disponivel, parcial, demo. No top também vai ganho_centavos.
    """
    conferencia = Conversoes()
    linhas = _conciliar(conversoes or [], conferencia)
    falha = getattr(conversoes, "falha", None)
    avisos = list(dict.fromkeys([a for a in getattr(conversoes, "avisos", []) if a] + conferencia.avisos))
    demo = bool(getattr(conversoes, "demo", False))
    parcial = bool(getattr(conversoes, "parcial", False) or conferencia.parcial)

    soma = {CONCLUIDO: 0, PENDENTE: 0, NAO_PAGO: 0, CANCELADO: 0}
    por_pedido, produtos, canais, desconhecidos, itens = {}, {}, {}, 0, 0
    for x in linhas:
        st, c, pedido = x["status"], x["comissao_centavos"], x["pedido"]
        por_pedido.setdefault(pedido, set()).add(st)
        soma[st] += c
        if st not in CONTA_NO_TOTAL:
            continue
        if st == PENDENTE and not x.get("status_original"):
            desconhecidos += 1
        if not x.get("sem_itens"):
            qtd = x.get("qtd")
            if not x.get("qtd_ausente") and type(qtd) is int and qtd > 0:
                itens += qtd
            p = produtos.setdefault(x["item_id"], {"nome": _texto(x.get("nome"), 100) or "Produto sem nome",
                                                     "c": 0, "pedidos": set()})
            p["c"] += c
            p["pedidos"].add(pedido)
        k = _texto(x.get("sub_id"), 60) or "sem sub_id"
        q = canais.setdefault(k, {"c": 0, "pedidos": set()})
        q["c"] += c
        q["pedidos"].add(pedido)

    total = soma[CONCLUIDO] + soma[PENDENTE]
    validos = [p for p, st in por_pedido.items() if st & set(CONTA_NO_TOTAL)]
    nao_pagos = [p for p, st in por_pedido.items() if not st & set(CONTA_NO_TOTAL) and NAO_PAGO in st]
    cancelados = [p for p, st in por_pedido.items() if st == {CANCELADO}]

    def top(grupo, nome):
        ordem = sorted(grupo.items(), key=lambda kv: (-kv[1]["c"], -len(kv[1]["pedidos"]), str(kv[0])))
        return [dict({nome: kv[1]["nome"] if nome == "nome" else kv[0]}, ganho_txt=brl(kv[1]["c"]),
                     ganho_centavos=kv[1]["c"], pedidos=len(kv[1]["pedidos"])) for kv in ordem[:5]]

    sem_dados = (falha is not None or parcial) and not linhas
    partes = []
    if demo:
        partes.append("Demonstração com vendas fictícias.")
    if parcial:
        partes.append("Relatório parcial. Confira os valores no painel de afiliados antes de usá-los.")
    if falha and sem_dados:
        partes.append(f"Não foi possível ler suas vendas na Shopee: {falha}. A busca de ofertas não é afetada.")
    elif not linhas and not sem_dados:
        partes.append("Nenhuma venda registrada no período. Vendas recentes podem levar 1 a 2 dias "
                      "para aparecer no relatório.")
    else:
        if any(x["status"] == PENDENTE for x in linhas) or nao_pagos or cancelados or desconhecidos:
            partes.append(f"O total soma concluídos ({brl(soma[CONCLUIDO])}, ainda sujeitos à validação "
                          f"da Shopee) e pendentes ({brl(soma[PENDENTE])}, que podem ser cancelados até a "
                          "entrega).")
        if nao_pagos:
            partes.append(f"Fora do total: {len(nao_pagos)} pedido(s) aguardando o pagamento do comprador "
                          f"({brl(soma[NAO_PAGO])} se forem pagos).")
        if cancelados:
            partes.append(f"{len(cancelados)} pedido(s) cancelado(s) não contam.")
        if desconhecidos:
            partes.append(f"{desconhecidos} item(ns) sem situação informada contados como pendentes.")
    partes.extend(avisos)

    return {
        "periodo": _texto(periodo_txt, 80),
        "total_txt": "—" if sem_dados else brl(total),
        "pedidos": len(validos),
        "itens": itens,
        "top": top(produtos, "nome"),
        "aviso": " ".join(partes) or None,
        "total_centavos": total,
        "confirmado_centavos": soma[CONCLUIDO], "confirmado_txt": "—" if sem_dados else brl(soma[CONCLUIDO]),
        "pendente_centavos": soma[PENDENTE], "pendente_txt": "—" if sem_dados else brl(soma[PENDENTE]),
        "nao_pago_txt": "—" if sem_dados else brl(soma[NAO_PAGO]), "nao_pagos": len(nao_pagos), "cancelados": len(cancelados),
        "canais": top(canais, "sub_id"),
        "disponivel": not sem_dados, "parcial": parcial, "demo": demo,
    }


def ganhos_do_periodo(api, dias=30, *, demo=False, agora=None, dormir=time.sleep, mostrar=None):
    """Atalho para o programa: últimos `dias` dias já resumidos. Nunca levanta exceção."""
    try:
        inicio, fim, txt = periodo_ultimos_dias(dias, agora)
    except (TypeError, ValueError, OverflowError):
        inicio, fim, txt = periodo_ultimos_dias(30, agora)
    try:
        if demo:
            conv = simular_conversoes(agora=fim)
        else:
            conv = consultar_conversoes(api, inicio, fim, agora=fim, dormir=dormir, mostrar=mostrar)
        return resumo(conv, txt)
    except Exception as e:  # o relatório é um extra: nunca derruba a rodada
        conv = Conversoes()
        conv.falha = _explicar(e)
        return resumo(conv, txt)


# --------------------------------------------------- produtos que pagam mais

def variantes_maior_comissao(tema, limite, campos_base=CAMPOS_PRODUTO_BASE):
    """Formas do productOfferV2 para "o que paga mais" num tema, da mais completa à mais simples.

    Mesmo formato de qt_radar.variantes_busca: [(filtro, campos)]. sortType 5 ordena pela taxa de
    comissão. Sem listType, que não pode ser combinado com keyword. As duas últimas formas não
    ordenam pela comissão: use ordenar_por_comissao nos resultados.
    """
    n = max(1, min(int(limite), 50))
    k = "keyword:" + json.dumps(str(tema))
    ordem = f"{k},sortType:{ORDEM_MAIOR_COMISSAO},page:1,limit:{n}"
    com = campos_base + " " + CAMPOS_COMISSAO
    return [(ordem, com + " " + CAMPOS_COMISSAO_DETALHE), (ordem, com), (ordem, campos_base),
            (f"{k},page:1,limit:{n}", com), (f"{k},limit:{min(n, 10)}", campos_base)]


def variantes_comissao_extra(tema, limite, campos_base=CAMPOS_PRODUTO_BASE):
    """Como variantes_maior_comissao, mas só ofertas com comissão extra do vendedor (isAMSOffer).

    Lista vazia na resposta não é erro: significa que ninguém paga extra nesse tema agora.
    """
    n = max(1, min(int(limite), 50))
    k = "keyword:" + json.dumps(str(tema)) + ",isAMSOffer:true"
    ordem = f"{k},sortType:{ORDEM_MAIOR_COMISSAO},page:1,limit:{n}"
    com = campos_base + " " + CAMPOS_COMISSAO
    return [(ordem, com + " " + CAMPOS_COMISSAO_DETALHE), (ordem, com), (f"{k},page:1,limit:{n}", com)]


def comissao_estimada(node):
    """Centavos que um produto do productOfferV2 paga por venda: commission, senão preço x taxa."""
    node = _objeto(node)
    c = centavos(node.get("commission"))
    if c is not None and c >= 0:
        return c
    preco, taxa = centavos(node.get("priceMin")), _decimal(node.get("commissionRate"))
    if preco is None or taxa is None or taxa < 0:
        return None
    taxa = taxa if taxa < 1 else taxa / 100  # fração documentada; aceita percentual por segurança
    return int((Decimal(preco) * taxa).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def ordenar_por_comissao(nodes):
    """Nodes do productOfferV2 do que paga mais ao que paga menos (sem valor vão para o fim)."""
    nodes = [n for n in _lista(nodes) if isinstance(n, dict)]
    return sorted(nodes, key=lambda n: (comissao_estimada(n) is None, -(comissao_estimada(n) or 0)))


# ------------------------------------------------------------- demonstração

_PRODUTOS_DEMO = {  # itemId: (nome, preço, taxa) coerentes com a demonstração do radar
    9001: ("Air fryer fictícia 4 L", "219.90", "0.10"),
    9002: ("Fone Bluetooth fictício", "89.90", "0.08"),
    9003: ("Smartwatch fictício", "159.00", "0.08"),
    9007: ("Aspirador robô fictício", "899.00", "0.06"),
    9008: ("Lâmpada inteligente fictícia", "49.90", "0.12"),
    9009: ("Garrafa térmica fictícia", "79.90", "0.09"),
}
# (dias atrás, hora, sub_id, situação, [(itemId, qtd)])
_PEDIDOS_DEMO = (
    (27, 10, "whatsapp", "COMPLETED", [(9001, 1)]),
    (24, 21, "instagram", "COMPLETED", [(9007, 1)]),
    (21, 9, "whatsapp", "COMPLETED", [(9002, 2), (9008, 1)]),
    (18, 13, "", "CANCELLED", [(9003, 1)]),
    (15, 20, "telegram", "COMPLETED", [(9001, 1)]),
    (12, 8, "whatsapp", "PENDING", [(9003, 1)]),
    (9, 19, "instagram", "PENDING", [(9001, 1), (9009, 1)]),
    (7, 22, "whatsapp", "PENDING", [(9007, 1)]),
    (5, 12, "", "PENDING", [(9008, 3)]),
    (4, 18, "telegram", "UNPAID", [(9002, 1)]),
    (3, 11, "whatsapp", "PENDING", [(9001, 1)]),
    (2, 15, "instagram", "PENDING", [(9002, 1)]),
)


def _nodes_demo(agora):
    nodes = []
    for n, (dias, hora, sub, situacao, itens) in enumerate(_PEDIDOS_DEMO, start=1):
        quando = (agora - timedelta(days=dias)).replace(hour=hora, minute=7 * n % 60, second=0, microsecond=0)
        linhas = []
        for item_id, qtd in itens:
            nome, preco, taxa = _PRODUTOS_DEMO[item_id]
            ganho = Decimal(preco) * qtd * Decimal(taxa)
            linhas.append({"itemId": item_id, "itemName": nome, "itemPrice": preco, "qty": qtd,
                           "modelId": item_id * 10 + 1, "displayItemStatus": situacao,
                           "itemTotalCommission": "0" if situacao == "CANCELLED" else f"{ganho:.4f}"})
        nodes.append({"purchaseTime": int(quando.timestamp()), "conversionId": 7000 + n,
                      "utmContent": sub + "----", "orders": [
                          {"orderId": f"DEMO{n:04d}", "orderStatus": situacao, "items": linhas}]})
    return sorted(nodes, key=lambda x: -x["purchaseTime"])


class _ApiDemo:
    """Imita o conversionReport (período, limit e scrollId) sem rede."""

    def __init__(self, nodes):
        self.nodes = nodes

    def __call__(self, query):
        num = lambda nome: int(re.search(nome + r":(\d+)", query).group(1))  # noqa: E731
        lim, ini, fim = num("limit"), num("purchaseTimeStart"), num("purchaseTimeEnd")
        achou = re.search(r'scrollId:"demo-(\d+)"', query)
        pos = int(achou.group(1)) if achou else 0
        dentro = [x for x in self.nodes if ini <= x["purchaseTime"] <= fim]
        mais = pos + lim < len(dentro)
        return {"conversionReport": {"nodes": dentro[pos:pos + lim], "pageInfo": {
            "hasNextPage": mais, "scrollId": f"demo-{pos + lim}" if mais else ""}}}


def simular_conversoes(agora=None):
    """Vendas fictícias dos últimos 30 dias, lidas pelo mesmo caminho do relatório real."""
    agora = agora or datetime.now(FUSO)
    agora = (agora if agora.tzinfo else agora.replace(tzinfo=FUSO)).astimezone(FUSO)
    inicio, fim, _ = periodo_ultimos_dias(30, agora)
    conv = consultar_conversoes(_ApiDemo(_nodes_demo(agora)), inicio, fim, limite=5, agora=agora,
                                dormir=lambda s: None)
    conv.demo = True
    return conv
