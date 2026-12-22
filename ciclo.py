"""Ciclo do radar: qual tema visitar, quando, e como juntar o resultado à lista.

Só biblioteca padrão e sem rede. Não importa qt_radar: quem fala com a Shopee, avalia e
grava é o motor. Aqui ficam as decisões, com o relógio recebido de fora (segundos desde
1970), para que os testes simulem dias inteiros em instantes.

O estado mora em ciclo.json, ao lado do snapshot, e é lido por todas as janelas abertas.
Por isso o ritmo e o gasto da API são do computador, não de cada janela.
"""
from collections import Counter, deque
from datetime import datetime, timedelta, timezone
import math

FUSO = timezone(timedelta(hours=-3))
INTERVALO = 120                        # segundos entre temas, com a lista em dia
RAJADA = 5                             # entre temas nunca vistos, atrasados ou pedidos por ele
TETO = 200                             # requisições em qualquer janela de 60 min
RESERVA = 8                            # só começa uma visita se couber este tanto no teto
HORA = 3600
VALIDADE = 90 * 60                     # sem ser visto por mais que isto, o item pode sair
VALIDADE_MAXIMA = 10 * HORA            # e daqui não passa, mesmo com a Shopee fora do ar
NOVO = 30 * 60                         # duração do selo NOVO
MEMORIA = 7 * 24 * HORA                # visto há mais tempo que isto volta a contar como produto novo
QUEDA_NOVO = 97                        # preço em até 97% do anterior: baixou 3% ou mais
REPETIR = (600, 600, 1800, 3600)       # tema que falhou volta depois de
FALHAS = (240, 480, 960)               # intervalo com 3, 4, 5 ou mais visitas seguidas com falha
PAUSAS_LIMITE = (900, 1800, 3600)      # depois do 10030 ou do 429
PAUSA_ACESSO = 3600
PAUSA_MAXIMA = 24 * HORA
FOLGA_RELOGIO = 300                    # acerto pequeno do relógio não envelhece a lista
COMPLEMENTOS = ("vendidos", "comissao", "relevancia")
BLOCO, BLOCOS = 6, 2                   # a variedade vale nos 2 primeiros blocos de 6
POR_LOJA, POR_TEMA = 1, 2
# A parada "em alta" é uma lista da Shopee sem palavra. Os itens dela que não confirmam nenhum
# tema ficam com tema "". O que der errado nela não pode mexer com os outros temas.
DIA = 24 * HORA                        # tempo desligada, e validade da marca nos itens
REPETIR_ALTA = HORA                    # depois de um 10000
TENTATIVAS_ALTA = 3                    # falhas, ou leituras sem nenhum aprovado, até desligar
CUSTO_ALTA = 10                        # só tem a vez se couber isto além da reserva de um tema
PAGINAS_ALTA = (2, 3, 4)               # a página 1 vem sempre; uma destas acompanha


def chave(tema):
    return " ".join(str(tema or "").split()).casefold()


def iso(t):
    return datetime.fromtimestamp(t, FUSO).isoformat(timespec="seconds")


def segundos(valor):
    """Data ISO em segundos. Sem fuso, assume Brasília. None se inválida."""
    try:
        dt = datetime.fromisoformat(str(valor))
        return (dt if dt.tzinfo else dt.replace(tzinfo=FUSO)).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


# ------------------------------------------------------------------ estado

def _numero(v):
    return v if type(v) in (int, float) and 0 <= v < 1e11 else None


def _dic(v):
    return v if isinstance(v, dict) else {}


def _pausa(v):
    desde, dura = _numero(_dic(v).get("desde")), _numero(_dic(v).get("segundos"))
    if desde is None or dura is None:
        return None
    return {"desde": desde, "segundos": min(dura, PAUSA_MAXIMA), "vezes": int(_numero(v.get("vezes")) or 1)}


def carregar(dados, t):
    """Estado do ciclo a partir do arquivo. O que estiver ausente ou estranho vira o padrão."""
    d = _dic(dados)
    estado = {
        "versao": 1, "ultima": _numero(d.get("ultima")), "rajada": int(_numero(d.get("rajada")) or 0),
        "falhas_seguidas": int(_numero(d.get("falhas_seguidas")) or 0),
        "limite": _pausa(d.get("limite")), "acesso": _pausa(d.get("acesso")),
        "gastos": [], "avulsos": [], "temas": {}, "vistos": {}, "alta": _alta(_dic(d.get("alta"))),
    }
    for conta in ("gastos", "avulsos"):
        for par in d.get(conta) if isinstance(d.get(conta), list) else []:
            if isinstance(par, list) and len(par) == 2 and None not in map(_numero, par):
                estado[conta].append(par)
    for k, f in _dic(d.get("temas")).items():
        f = _dic(f)
        estado["temas"][k] = {
            "tentado": _numero(f.get("tentado")), "ok": _numero(f.get("ok")), "repetir": _numero(f.get("repetir")),
            "falhas": int(_numero(f.get("falhas")) or 0), "dia": str(f.get("dia") or ""),
            "vez": int(_numero(f.get("vez")) or 0),
            "listas": _horas(f.get("listas"))}
    for i, v in _dic(d.get("vistos")).items():
        if isinstance(v, list) and len(v) == 4 and None not in map(_numero, v):
            estado["vistos"][i] = v
    _acertar_relogio(estado, t)
    for conta in ("gastos", "avulsos"):
        estado[conta] = [g for g in estado[conta] if t - g[0] < HORA]
    estado["alta"]["vistos"] = {i: v for i, v in estado["alta"]["vistos"].items() if t - v < DIA}
    estado["vistos"] = {i: v for i, v in estado["vistos"].items() if t - v[0] <= MEMORIA}
    return estado


def _horas(v):
    return {str(k): q for k, q in _dic(v).items() if _numero(q) is not None}


def _alta(a):
    pagina = a.get("pagina")
    return {"tentado": _numero(a.get("tentado")), "ok": _numero(a.get("ok")), "repetir": _numero(a.get("repetir")),
            "desligada": a.get("desligada") is True, "falhas": int(_numero(a.get("falhas")) or 0),
            "vazias": int(_numero(a.get("vazias")) or 0), "pagina": pagina if pagina in PAGINAS_ALTA else 2,
            "listas": _horas(a.get("listas")), "vistos": _horas(a.get("vistos"))}


def _acertar_relogio(estado, t):
    """Relógio que andou para trás: leva o estado inteiro junto.

    Sem isso, uma hora de atraso seria uma hora de ciclo parado. As distâncias entre os
    horários continuam as mesmas, então teto, pausas e repetições seguem valendo.
    """
    fichas = [*estado["temas"].values(), estado["alta"]]
    pausas = [p for p in (estado["limite"], estado["acesso"]) if p]
    passados = [estado["ultima"], *(g[0] for g in estado["gastos"] + estado["avulsos"]), *(p["desde"] for p in pausas),
                *(f[c] for f in fichas for c in ("tentado", "ok")), *(v[0] for v in estado["vistos"].values())]
    atraso = max((p for p in passados if p is not None), default=t) - t
    if atraso <= 0:
        return
    if estado["ultima"] is not None:
        estado["ultima"] -= atraso
    for conta in ("gastos", "avulsos"):
        estado[conta] = [[q - atraso, n] for q, n in estado[conta]]
    for p in pausas:
        p["desde"] -= atraso
    for f in fichas:
        for c in ("tentado", "ok", "repetir"):
            if f[c] is not None:
                f[c] -= atraso
        for c in ("listas", "vistos"):
            if c in f:
                f[c] = {n: v - atraso for n, v in f[c].items()}
    estado["vistos"] = {i: [v[0] - atraso, v[1], v[2], v[3] - atraso] for i, v in estado["vistos"].items()}


def _ficha(estado, tema):
    vazia = {"tentado": None, "ok": None, "repetir": None, "falhas": 0, "dia": "", "vez": 0, "listas": {}}
    return estado["temas"].setdefault(chave(tema), vazia)


def _resta(pausa, t):
    return max(0, pausa["desde"] + pausa["segundos"] - t) if pausa else 0


# ------------------------------------------------------------------- ritmo

def escolher(estado, temas, t, parada=""):
    """(tema, a partir de quando). Primeiro o vencido na fila de repetição; senão, o tentado há mais tempo.

    parada é o nome da parada "em alta", se estiver ligada. Ela só ocupa a vez de um tema já
    visitado, na hora em que ele seria visitado: assim nunca muda o horário dos outros.
    """
    fila, livres = [], []
    for ordem, tema in enumerate(temas):
        f = estado["temas"].get(chave(tema)) or {}
        if f.get("repetir") is not None:
            fila.append((f["repetir"], ordem, tema))
        else:
            livres.append((f.get("tentado") or 0, ordem, tema))
    if fila and (min(fila)[0] <= t or not livres):
        quando, _, tema = min(fila)
        if quando <= t:
            return tema, t
        tentado = estado["temas"][chave(tema)]["tentado"] or 0
    elif livres:
        quando, (tentado, _, tema) = t, min(livres)
    else:
        return "", t
    return (parada if parada and _vez_da_alta(estado, tentado, quando) else tema), quando


def _vez_da_alta(estado, tentado, t):
    a = estado["alta"]
    return ((a["tentado"] or 0) < tentado and (a["repetir"] is None or a["repetir"] <= t)
            and disponivel(estado, t) >= RESERVA + CUSTO_ALTA)


def alta_desligada(estado, t):
    a = estado["alta"]
    return a["desligada"] and a["repetir"] is not None and a["repetir"] > t


def alta_em_espera(estado, t):
    """Desligada por um dia, ou esperando a nova tentativa depois de um 10000."""
    return estado["alta"]["repetir"] is not None and estado["alta"]["repetir"] > t


def disponivel(estado, t):
    """Quantas requisições ainda cabem no teto agora."""
    return TETO - sum(n for q, n in estado["gastos"] + estado["avulsos"] if t - q < HORA)


def _espera_orcamento(estado, t):
    # Os avulsos (parada "em alta" que não deu certo) contam no teto, mas não no ritmo dos temas.
    falta = RESERVA - TETO + sum(n for q, n in estado["gastos"] if t - q < HORA)
    for quando, n in sorted(g for g in estado["gastos"] if t - g[0] < HORA):
        if falta <= 0:
            break
        falta -= n
        if falta <= 0:
            return quando + HORA - t
    return 0


def bloqueio(estado, t):
    """Motivo para não consultar agora, mesmo que alguém peça a visita. Vazio se pode."""
    if _resta(estado["limite"], t):
        return "limite"
    if _resta(estado["acesso"], t):
        return "acesso"
    return "orcamento" if _espera_orcamento(estado, t) else ""


def espera(estado, temas, t, parada=""):
    """Quanto falta para a próxima visita, por quê, e qual será o tema na hora dela."""
    for motivo in ("limite", "acesso"):
        if resta := _resta(estado[motivo], t):
            return _espera(estado, temas, t, resta, motivo, parada)
    seguidas = estado["falhas_seguidas"]
    if estado["rajada"]:
        passo, motivo = RAJADA, "rajada"
    elif seguidas >= 3:
        passo, motivo = FALHAS[min(seguidas - 3, len(FALHAS) - 1)], "falhas"
    elif _ha_atrasado(estado, temas, t) and not _limite_recente(estado, t):
        passo, motivo = RAJADA, "rajada"
    else:
        passo, motivo = INTERVALO, "intervalo"
    falta = 0 if estado["ultima"] is None else max(0, estado["ultima"] + passo - t)
    liberado = escolher(estado, temas, t)[1]
    if not estado["rajada"] and liberado - t > falta:
        falta, motivo = liberado - t, "falhas"
    orcamento = _espera_orcamento(estado, t)
    if orcamento > falta:
        falta, motivo = orcamento, "orcamento"
    return _espera(estado, temas, t, falta, motivo, parada)


def _espera(estado, temas, t, falta, motivo, parada):
    # Arredonda para cima: acordar um instante antes daria outra volta à toa.
    falta = math.ceil(falta * 10) / 10
    return {"segundos": falta, "motivo": motivo, "tema": escolher(estado, temas, t + falta, parada)[0]}


def _ha_atrasado(estado, temas, t):
    fichas = [estado["temas"].get(chave(tema)) or {} for tema in temas]
    return any(f.get("repetir") is None and (f.get("ok") is None or t - f["ok"] > VALIDADE) for f in fichas)


def _limite_recente(estado, t):
    """Na hora seguinte a uma pausa pedida pela Shopee, os temas atrasados voltam no passo normal."""
    p = estado["limite"]
    return bool(p) and t < p["desde"] + p["segundos"] + HORA


def complemento(estado, tema, dia):
    """O que pedir além da página 1 dos mais vendidos. A primeira visita do dia pede a página 2."""
    f = estado["temas"].get(chave(tema)) or {}
    return COMPLEMENTOS[0 if f.get("dia") != dia else (f.get("vez", 0) + 1) % len(COMPLEMENTOS)]


# --------------------------------------------------------------- anotações

def anotar_gasto(estado, requisicoes, t, conta="gastos"):
    if requisicoes > 0:
        estado[conta].append([t, requisicoes])


def anotar_visita(estado, tema, resultado, consultado, inicio, t, dia, pausa=None):
    """Resultado de uma visita do ciclo. inicio é a hora da consulta; t, a do fim dela.

    consultado: a página 1 veio e os vendedores responderam. A falha da página complementar
    não conta contra o tema: essas ordenações falham bem mais que a principal.
    """
    estado["ultima"] = t
    estado["rajada"] = max(0, estado["rajada"] - 1)
    f = _ficha(estado, tema)
    if consultado:
        f["ok"] = int(inicio)
    if resultado in ("limite", "acesso"):
        # O tema continua sendo o próximo da vez: quem parou foi a Shopee, não ele.
        estado["rajada"] = 0
        anotar_pausa(estado, resultado, t, pausa)
        return
    estado["acesso"] = None
    f["tentado"] = t
    if resultado == "ok":
        f["falhas"], f["repetir"] = 0, None
    else:
        f["falhas"] += 1
        f["repetir"] = t + REPETIR[min(f["falhas"], len(REPETIR)) - 1]
    estado["falhas_seguidas"] = estado["falhas_seguidas"] + 1 if resultado == "falhou" else 0
    if resultado != "falhou":
        f["vez"] = COMPLEMENTOS.index(complemento(estado, tema, dia))
        f["dia"] = dia


def anotar_busca(estado, consultados, resultado, inicio, t, pausa=None):
    """Busca de vários temas feita por ele ou pela agenda. Os temas consultados ficam em dia."""
    estado["ultima"] = t
    for tema in consultados:
        _ficha(estado, tema).update(ok=int(inicio), tentado=t, falhas=0, repetir=None)
    if consultados:
        estado["falhas_seguidas"], estado["acesso"] = 0, None
    if resultado in ("limite", "acesso"):
        anotar_pausa(estado, resultado, t, pausa)


def anotar_alta(estado, desfecho, inicio, t, lida=False, aprovados=0, pagina=2, listas=(), ids=()):
    """Resultado da parada "em alta": ok, limite, falhou, desligar, ou adiada (sem internet).

    Não mexe em falhas seguidas, acesso nem fila dos temas. lida: a página 1 veio e as lojas
    responderam. pagina: a complementar da próxima vez.
    """
    a = estado["alta"]
    a["tentado"] = t
    if desfecho in ("ok", "limite"):
        estado["ultima"], estado["rajada"] = t, max(0, estado["rajada"] - 1) if desfecho == "ok" else 0
        a["listas"].update(dict.fromkeys(listas, int(inicio)))
        a["vistos"].update(dict.fromkeys(ids, int(inicio)))
    if desfecho == "ok":
        a.update(repetir=None, desligada=False, falhas=0, pagina=pagina)
        if lida:
            a["ok"], a["vazias"] = int(inicio), 0 if aprovados else a["vazias"] + 1
    elif desfecho == "falhou":
        a["falhas"] += 1
        a["repetir"] = t + REPETIR_ALTA
    if desfecho == "desligar" or max(a["falhas"], a["vazias"]) >= TENTATIVAS_ALTA:
        a.update(repetir=t + DIA, desligada=True, falhas=0, vazias=0)


def anotar_pausa(estado, motivo, t, minimo=None):
    """10030 ou 429: 15, 30 e 60 min, ou o que a Shopee pediu, se for mais. Acesso recusado: 60 min."""
    if motivo == "acesso":
        estado["acesso"] = {"desde": t, "segundos": PAUSA_ACESSO, "vezes": 1}
        return
    vezes = estado["limite"]["vezes"] + 1 if _limite_recente(estado, t) else 1
    dura = max(PAUSAS_LIMITE[min(vezes, len(PAUSAS_LIMITE)) - 1], min(minimo or 0, PAUSA_MAXIMA))
    estado["limite"] = {"desde": t, "segundos": dura, "vezes": vezes}


def anotar_rajada(estado, visitas):
    estado["rajada"] = max(0, int(visitas))
    estado["acesso"] = None


def anotar_listas(estado, listas, t):
    """Listagens lidas em cada tema. A primeira leitura de uma listagem é a base dela."""
    for tema, nomes in listas.items():
        if tema:
            _ficha(estado, tema)["listas"].update(dict.fromkeys(nomes, t))


def lista_conhecida(estado, tema, nome, t):
    ficha = estado["temas"].get(chave(tema)) if chave(tema) else estado["alta"]
    quando = (ficha or {}).get("listas", {}).get(nome)
    return quando is not None and t - quando <= MEMORIA


def anotar_visto(estado, item_id, preco, variantes, t, aprovado):
    """Memória de 7 dias por itemId. Só o preço de item aprovado serve de base para o NOVO."""
    antes = estado["vistos"].get(item_id)
    if antes and not aprovado:
        estado["vistos"][item_id] = [t, *antes[1:]]
    else:
        estado["vistos"][item_id] = [t, preco, int(bool(variantes)), antes[3] if antes else t]


def anotar_saida(estado, item, t):
    """Item tirado pelos filtros dele. Se o filtro baixar e ele voltar, não é novidade."""
    visto = segundos(item["visto"]) or t
    primeira = segundos(item["primeira"]) or visto
    estado["vistos"].setdefault(item["id"], [visto, item["preco"], int(bool(item.get("variantes"))), primeira])


# ------------------------------------------------------------------- fusão

def novidade(estado, item, conhecida, t):
    """"produto", "preco" ou "". O item de uma listagem lida pela primeira vez é base, não novidade."""
    antes = estado["vistos"].get(item["id"])
    if not antes or t - antes[0] > MEMORIA:
        return "produto" if conhecida else ""
    # Anúncio que ganhou uma opção mais barata não é queda de preço.
    mesma_forma = bool(antes[2]) == bool(item["variantes"])
    return "preco" if mesma_forma and item["preco"] * 100 <= antes[1] * QUEDA_NOVO else ""


def normalizar(itens, gerado_em, t):
    """Itens do snapshot anterior, inclusive no formato antigo, que não tinha visto nem primeira."""
    prontos = []
    gerado = segundos(gerado_em)
    for i in itens if isinstance(itens, list) else []:
        i = _dic(i)
        confianca = _dic(i.get("confianca"))
        if (not i.get("id") or type(i.get("preco")) is not int or i.get("vendedor_aprovado") is False
                or confianca.get("nivel") not in ("verificada", "provavel")
                or type(confianca.get("pontos")) not in (int, float)):
            continue
        visto = segundos(i.get("visto"))
        visto = gerado if visto is None else visto
        if visto is None or visto > t + FOLGA_RELOGIO:
            visto = t - VALIDADE  # idade desconhecida: não finge que é recente nem some de repente
        visto = min(visto, t)
        prontos.append(dict(i, id=str(i["id"]), visto=iso(visto), primeira=i.get("primeira") or iso(visto),
                            novo_em=i.get("novo_em") or "", novo_motivo=i.get("novo_motivo") or ""))
    return prontos


def fundir(estado, antigos, novos, voltaram, pendentes, consultados, radar, t):
    """Junta a consulta à lista. Devolve (itens, quantos viraram NOVO agora).

    - novos: [(item aprovado, a listagem já era conhecida?)]
    - voltaram: ids que a Shopee devolveu nesta consulta, aprovados ou não
    - pendentes: {id: (preço, variantes)} dos que voltaram sem a nota do vendedor
    - consultados: temas lidos com sucesso nesta consulta; "" é a parada "em alta"
    Não aparecer na consulta não marca nada: só o tempo tira o item (ver _continua).
    """
    por_id = {i["id"]: i for i in antigos}
    lidos = {k: f["ok"] for k, f in estado["temas"].items() if f["ok"] is not None}
    lidos[""] = estado["alta"]["ok"] or 0
    lidos.update(dict.fromkeys(map(chave, consultados), int(t)))
    radar = set(map(chave, radar))
    itens, recentes = {}, 0
    for item, conhecida in novos:
        antigo, memoria = por_id.get(item["id"]), estado["vistos"].get(item["id"])
        motivo = novidade(estado, item, conhecida, t)
        recentes += bool(motivo)
        primeira = antigo["primeira"] if antigo else iso(memoria[3] if memoria else t)
        itens[item["id"]] = dict(
            item, visto=iso(t), primeira=primeira,
            novo_em=iso(t) if motivo else (antigo or {}).get("novo_em", ""),
            novo_motivo=motivo or (antigo or {}).get("novo_motivo", ""))
    for i in antigos:
        if i["id"] in itens:
            continue
        if i["id"] in voltaram and pendentes.get(i["id"]) != (i["preco"], bool(i.get("variantes"))):
            continue  # voltou reprovado, ou com outro preço e sem a nota do vendedor
        if _continua(i, lidos, radar, t):
            itens[i["id"]] = i
    for i in itens.values():
        desde = segundos(i["novo_em"])
        i["nova"] = desde is not None and 0 <= int(t) - desde < NOVO
        i["em_alta"] = i["id"] in estado["alta"]["vistos"]
    return list(itens.values()), recentes


def _continua(item, lidos, radar, t):
    """O item não visto fica até passar da validade E o tema dele já ter sido lido de novo sem ele.

    Assim, com a Shopee fora do ar, a lista permanece, com a idade à vista.
    """
    visto = segundos(item["visto"])
    idade = t - visto
    if idade > VALIDADE_MAXIMA:
        return False
    tema = chave(item.get("tema"))
    return idade <= VALIDADE or (tema in radar and lidos.get(tema, 0) <= visto)


def variar(itens, isento):
    """Espalha lojas e temas nos primeiros blocos. Quem sai desce; ninguém some da lista.

    Os itens sem tema (só da parada "em alta") contam juntos como um tema, e para eles o limite
    vale até o fim da lista: são 50 por página e tomariam conta dela.
    """
    resto, pronto = list(itens), []
    for _ in range(BLOCOS):
        lojas, temas, bloco, adiados = Counter(), Counter(), [], []
        for i in resto:
            loja, tema = str(i.get("loja_id") or i.get("loja") or ""), chave(i.get("tema"))
            cabe = lojas[loja] < POR_LOJA and temas[tema] < POR_TEMA
            if len(bloco) < BLOCO and (isento(i) or cabe):
                bloco.append(i)
                lojas[loja] += 1
                temas[tema] += 1
            else:
                adiados.append(i)
        # Sem variedade suficiente, completa na ordem normal em vez de deixar buraco.
        faltam = BLOCO - len(bloco)
        pronto += bloco + adiados[:faltam]
        resto = adiados[faltam:]
    return pronto + _espacar(resto, isento)


def _espacar(itens, isento):
    """Dois itens sem tema por bloco, enquanto houver outros para acompanhar."""
    sem, com = deque(), deque()
    for ordem, i in enumerate(itens):
        (sem if not chave(i.get("tema")) and not isento(i) else com).append((ordem, i))
    pronto, usados = [], 0
    while sem or com:
        if len(pronto) % BLOCO == 0:
            usados = 0
        pode = sem and (not com or (usados < POR_TEMA and sem[0][0] < com[0][0]))
        usados += bool(pode)
        pronto.append((sem if pode else com).popleft()[1])
    return pronto
