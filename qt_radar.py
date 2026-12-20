#!/usr/bin/env python3
"""QT Radar 2 | Caçador de ofertas para Shopee e Mercado Livre Brasil.

Dois cliques no QT_Radar.exe abrem um menu. Também aceita linha de comando:

Teste local:   QT_Radar.exe --demo --loja shopee --abrir
Shopee:        QT_Radar.exe --loja shopee --tema "air fryer" --tema "fone bluetooth" --abrir
Mercado Livre: QT_Radar.exe --loja mercadolivre --tema "Smart TV 50 4K" --abrir
Ajuda:         QT_Radar.exe --help

Somente leitura: o robô não posta, não compra e não envia mensagens.
Credenciais são pedidas na hora (entrada oculta) ou lidas de variáveis de
ambiente. Nunca ficam gravadas em arquivo.
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from getpass import getpass
import hashlib
from html import escape
import io
import json
import os
from pathlib import Path
import re
from statistics import median
import sys
import tempfile
import time
import urllib.error as err
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import webbrowser

VERSAO = "2.2"
FUSO = timezone(timedelta(hours=-3))
COLUNAS = ("produto;plataforma;preco;frete;regiao;mediana;concorrente;"
           "vendedor;pagamento;cupom;ja_aplicado;link;condicoes").split(";")

ML_API = "https://api.mercadolibre.com"
ML_TEMAS = ("Fritadeira elétrica sem óleo 5 L", "Smart TV 50 4K", "Fone de ouvido Bluetooth")

SHOPEE_API = "https://open-api.affiliate.shopee.com.br/graphql"
SHOPEE_TEMAS = ("air fryer", "fone bluetooth", "smartwatch", "aspirador robô", "lâmpada inteligente")
# Campos confirmados em clientes públicos da Open API de afiliados (Brasil).
SHOPEE_CAMPOS_BASE = ("itemId productName priceMin priceMax priceDiscountRate "
                      "sales ratingStar shopName offerLink productLink imageUrl")
SHOPEE_CAMPOS = SHOPEE_CAMPOS_BASE + " commissionRate commission"
# Ordem do productOfferV2. Valores vistos em clientes públicos, não na documentação oficial.
ORDENS = {"relevancia": 1, "vendidos": 2, "comissao": 5}
# Códigos de erro da Open API que indicam problema de acesso (não adianta repetir).
SHOPEE_ACESSO = {"10020", "10031", "10032", "10033", "10034", "10035"}


def pasta_base():
    """Pasta do programa. No .exe é a pasta do executável, não a pasta temporária."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


class Parar(Exception):
    """Erro que impede continuar (credencial recusada, entrada inválida)."""


class Interromper(Exception):
    """Para esta rodada, mas mantém o que já foi coletado."""


class SemDados(Exception):
    """Uma consulta individual não está disponível; o item é pulado."""


class SemRedirecionar(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Nunca encaminhar credenciais para outro destino.


# ----------------------------------------------------------------- utilidades

def numero(v):
    s = str(v)
    return s if re.fullmatch(r"[1-9][0-9]{0,19}", s) else ""


def codigo(v):
    return str(v) if re.fullmatch(r"MLB[0-9]{1,18}", str(v)) else ""


def valor(v):
    """Reais (texto ou número) em centavos inteiros. None se inválido."""
    try:
        n = Decimal(str(v).strip().replace(",", "."))
        if n.is_finite() and Decimal("0.01") <= n <= Decimal("9999999.99"):
            return int((n * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        pass
    return None


def piso_centavos(v):
    """Aceita qualquer forma de zero ('0', '0.0', '00', '0,00') e valores em reais."""
    try:
        n = Decimal(str(v).strip().replace(",", "."))
    except InvalidOperation:
        return None
    if not n.is_finite() or n < 0:
        return None
    return 0 if n == 0 else valor(v)


def decimal(v):
    try:
        n = Decimal(str(v).strip().replace(",", "."))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def reais(n):
    return f"{n // 100},{n % 100:02d}"


def texto(v):
    """Uma linha limpa: sem caracteres de controle, ponto e vírgula ou aspas duplas."""
    s = "".join(c if c.isprintable() else " " for c in str(v or ""))
    return " ".join(s.replace(";", ",").replace('"', "'").split())


def campo(v):
    s = texto(v)
    return "'" + s if s.startswith(("=", "+", "-", "@")) else s


def permalink(v):
    """Link de anúncio do Mercado Livre, sem parâmetros. Vazio se suspeito."""
    try:
        u = urlsplit(str(v))
        host = u.hostname or ""
        if (u.scheme not in ("http", "https") or u.username or u.password or u.port
                or not (host == "mercadolivre.com.br" or host.endswith(".mercadolivre.com.br"))
                or not u.path.startswith("/") or u.path == "/" or "/checkout" in u.path
                or any(c in u.path for c in ' ;"\\\r\n\t')):
            return ""
        return "https://" + host + u.path
    except ValueError:
        return ""


def link_shopee(v):
    """Link de afiliado da Shopee (offerLink). Mantém a consulta, que carrega o rastreio."""
    try:
        s = str(v or "")
        u = urlsplit(s)
        host = (u.hostname or "").lower()
        if (u.scheme != "https" or u.username or u.password or u.port
                or not (host in ("shopee.com.br", "shp.ee") or host.endswith(".shopee.com.br"))
                or any(c in s for c in ' ;"\\<>\r\n\t')):
            return ""
        return s
    except ValueError:
        return ""


def objeto(v):
    return v if isinstance(v, dict) else {}


def lista(v):
    return v if isinstance(v, list) else []


def gravar(caminho, conteudo):
    """Substitui o arquivo só depois de escrever a nova versão por completo."""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=caminho.parent, delete=False, mode="w",
                                         encoding="utf-8", newline="",
                                         prefix=".tmp_", suffix=".parcial") as h:
            tmp = Path(h.name)
            h.write(conteudo)
        tmp.replace(caminho)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


# ------------------------------------------------------------------ rede

class Cliente:
    """Requisições com pausa mínima, repetição em falhas temporárias e 429 com espera."""
    pausa = 0.4

    def __init__(self):
        self.http = build_opener(SemRedirecionar())
        self.proxima = 0
        self.falhas_seguidas = 0

    def _abrir(self, req, ao_401):
        for tentativa in range(4):
            time.sleep(max(0, self.proxima - time.monotonic()))
            self.proxima = time.monotonic() + self.pausa
            try:
                with self.http.open(req, timeout=20) as f:
                    corpo = f.read()
                self.falhas_seguidas = 0
                return corpo
            except err.HTTPError as ex:
                if ex.code == 401:
                    raise Parar(ao_401)
                if ex.code == 429:
                    self.limite(tentativa, ex.headers.get("Retry-After") if ex.headers else None)
                    continue
                if ex.code not in (500, 502, 503, 504):
                    raise SemDados("HTTP " + str(ex.code))
            except (err.URLError, TimeoutError, ConnectionError, OSError):
                pass
            if tentativa < 3:
                time.sleep(2 ** tentativa)
        self.falhas_seguidas += 1
        if self.falhas_seguidas >= 3:
            raise Interromper("Sem conexão estável. Verifique a internet e tente depois.")
        raise SemDados("falha de conexão")

    def limite(self, tentativa, espera=None):
        if tentativa >= 3:
            raise Interromper("Limite de consultas atingido. Aumente o intervalo e tente depois.")
        segundos = int(espera) if str(espera or "").isdigit() else 15 * (tentativa + 1)
        segundos = min(max(segundos, 5), 120)
        print(f"  Limite de consultas. Aguardando {segundos} s...", flush=True)
        time.sleep(segundos)


class MercadoLivre(Cliente):
    def __init__(self, token):
        super().__init__()
        if not token or not token.isascii() or any(c.isspace() for c in token):
            raise Parar("Token ausente ou inválido. Forneça um access token OAuth.")
        self.token = token

    def __call__(self, rota, **param):
        url = ML_API + rota + (("?" + urlencode(param)) if param else "")
        req = Request(url, headers={"Authorization": "Bearer " + self.token,
                                    "Accept": "application/json",
                                    "User-Agent": "QT-Radar-BR/" + VERSAO})
        corpo = self._abrir(req, "Token recusado (HTTP 401). Gere um novo access token pelo OAuth.")
        try:
            return json.loads(corpo, parse_float=Decimal)
        except ValueError:
            raise SemDados("resposta inválida")


class ErroCampos(SemDados):
    """A API não aceitou a forma da consulta (campos ou parâmetros)."""


class ErroInterno(ErroCampos):
    """Erro 10000 persistente. Pode ser instabilidade ou algo na consulta."""


class Shopee(Cliente):
    pausa = 1.0

    def __init__(self, app_id, segredo):
        super().__init__()
        app_id = str(app_id or "").strip()
        if not re.fullmatch(r"[0-9]{4,20}", app_id):
            raise Parar("AppID inválido. Use o número do painel de afiliados > Open API.")
        if not segredo or not segredo.isascii() or any(c.isspace() for c in segredo):
            raise Parar("Senha da API ausente ou inválida.")
        self.app_id, self.segredo = app_id, segredo
        self.origem, self.salvar = "digitado", False

    def assinar(self, payload, ts):
        fator = self.app_id + ts + payload + self.segredo
        return hashlib.sha256(fator.encode("utf-8")).hexdigest()

    def __call__(self, query):
        for tentativa in range(4):
            payload = json.dumps({"query": query}, separators=(",", ":"))
            ts = str(int(time.time()))
            req = Request(SHOPEE_API, data=payload.encode("utf-8"), method="POST", headers={
                "Content-Type": "application/json",
                "Authorization": (f"SHA256 Credential={self.app_id}, Timestamp={ts}, "
                                  f"Signature={self.assinar(payload, ts)}"),
                "User-Agent": "QT-Radar-BR/" + VERSAO})
            corpo = self._abrir(req, "A Shopee recusou o acesso (HTTP 401). Confira AppID e senha.")
            try:
                dados = json.loads(corpo, parse_float=Decimal)
            except ValueError:
                raise SemDados("resposta inválida da Shopee")
            erros = lista(objeto(dados).get("errors"))
            primeiro = objeto(erros[0]) if erros else {}
            cod = str(objeto(primeiro.get("extensions")).get("code") or "")
            if self.salvar and cod not in SHOPEE_ACESSO:
                self.guardar()  # a Shopee não recusou as credenciais
            if not erros:
                return objeto(objeto(dados).get("data"))
            msg = texto(primeiro.get("message"))[:160]
            if cod == "10030" or "rate limit" in msg.lower():
                self.limite(tentativa)
                continue
            if cod in SHOPEE_ACESSO:
                dica = (" Se você redefiniu a senha, use a opção 5 do menu para apagar a antiga."
                        if self.origem == "salvo" else "")
                raise Parar(f"A Shopee recusou o acesso (código {cod}). Confira AppID e senha "
                            "e o relógio do computador." + dica)
            if cod == "10000" and tentativa < 2:
                time.sleep((3, 8)[tentativa])  # erro interno da Shopee: costuma passar
                continue
            if cod == "10000":
                raise ErroInterno("erro interno da Shopee (10000)")
            if cod in ("10010", "11001") or "cannot query field" in msg.lower():
                raise ErroCampos(f"consulta recusada ({cod or 'sem código'}): {msg}")
            raise SemDados(f"Shopee {cod or 'erro'}: {msg}")
        raise Interromper("Limite de consultas da Shopee. Tente mais tarde.")

    def guardar(self):
        self.salvar = False
        try:
            cofre_gravar(self.app_id, self.segredo)
            print("  AppID e senha guardados com proteção do Windows. "
                  "Na próxima vez não será preciso digitar.")
        except OSError:
            print("  Não foi possível guardar as credenciais; digite de novo na próxima vez.")


# ------------------------------------------------------------ Mercado Livre

def ids_anuncios(api, posicao):
    """Um resultado pode ser um anúncio, uma página de catálogo ou um produto do vendedor."""
    pid = str(posicao.get("id", ""))
    tipo = posicao.get("type")
    if re.fullmatch(r"MLBU[0-9]{1,18}", pid):
        up = objeto(api("/user-products/" + pid))
        sid = numero(up.get("seller_id"))
        if not sid:
            raise SemDados("produto de vendedor sem ID acessível")
        res = objeto(api(f"/users/{sid}/items/search", user_product_id=pid))
        ids = [i for i in lista(res.get("results")) if codigo(i)]
        if not ids:
            raise SemDados("produto de vendedor sem anúncio disponível")
        return ids[:3]
    if not codigo(pid):
        raise SemDados("ID não reconhecido")
    if tipo == "ITEM":
        return [pid]
    if tipo == "PRODUCT":
        prod = objeto(api("/products/" + pid))
        item = codigo(objeto(prod.get("buy_box_winner")).get("item_id"))
        if not item:
            raise SemDados("catálogo sem anúncio vencedor")
        return [item]
    raise SemDados("tipo não suportado")


def ml_descobrir(api, args, motivos):
    cats = set(args.categoria or [])
    ids = list(dict.fromkeys(args.item or []))
    temas = args.tema or ([] if cats or ids else list(ML_TEMAS))
    for tema in temas:
        try:
            achados = lista(api("/sites/MLB/domain_discovery/search", q=tema, limit=1))
            cat = objeto(achados[0]) if achados else {}
            cid = codigo(cat.get("category_id"))
            if not cid:
                raise SemDados("categoria não identificada")
            cats.add(cid)
            print(f"  {texto(tema)} -> {texto(cat.get('category_name')) or cid} ({cid})")
        except SemDados as e:
            motivos["categorias / " + str(e)] += 1
    vistos = set()
    for cid in sorted(cats):
        try:
            ranking = lista(objeto(api("/highlights/MLB/category/" + cid)).get("content"))[:args.limite]
            if not ranking:
                raise SemDados("ranking vazio")
        except SemDados as e:
            motivos["ranking / " + str(e)] += 1
            continue
        for row in ranking:
            row = objeto(row)
            chave = (str(row.get("type")), str(row.get("id")))
            if chave in vistos:
                continue
            vistos.add(chave)
            try:
                ids.extend(ids_anuncios(api, row))
            except SemDados as e:
                motivos["catálogo / " + str(e)] += 1
    return list(dict.fromkeys(ids))


def ml_avaliar(api, iid, cache, args):
    item = objeto(api("/items/" + iid))
    if item.get("id") != iid or item.get("site_id") != "MLB":
        raise SemDados("identificação divergente")
    if item.get("condition") != "new" or item.get("status") != "active":
        raise SemDados("usado ou inativo")
    if not numero(item.get("available_quantity")):
        raise SemDados("estoque não comprovado")
    if len(lista(item.get("variations"))) > 1:
        raise SemDados("várias variantes no anúncio")
    nome, link = texto(item.get("title")), permalink(item.get("permalink"))
    sid = numero(item.get("seller_id"))
    if not nome or not link or not sid:
        raise SemDados("nome, vendedor ou link inválido")
    if sid in args.bloquear:
        raise SemDados("vendedor bloqueado")
    oficial = bool(numero(item.get("official_store_id")))
    if not oficial and not args.lideres:
        raise SemDados("fora de loja oficial")
    if sid not in cache:
        cache[sid] = objeto(api("/users/" + sid))
    user = cache[sid]
    rep = objeto(user.get("seller_reputation"))
    if (numero(user.get("id")) != sid or rep.get("level_id") != "5_green"
            or rep.get("real_level") not in (None, "", "5_green", "green")):
        raise SemDados("reputação insuficiente ou não informada")
    if not oficial:
        concluidas = int(numero(objeto(rep.get("transactions")).get("completed")) or 0)
        if rep.get("power_seller_status") not in ("gold", "platinum") or concluidas < 100:
            raise SemDados("histórico insuficiente")
    preco = objeto(api("/items/" + iid + "/sale_price", context="channel_marketplace"))
    cent = valor(preco.get("amount"))
    if preco.get("currency_id") != "BRL" or not cent:
        raise SemDados("preço indisponível em reais")
    if cent < args.piso:
        raise SemDados("abaixo do piso")
    variante = str(objeto((lista(item.get("variations")) or [{}])[0]).get("id") or "-")
    return novo_produto(id=iid, chave=f"{iid}:{sid}:{variante}", nome=nome, link=link,
                        loja=texto(user.get("nickname") or sid) + (" • Oficial" if oficial else " • MercadoLíder"),
                        preco=cent, afiliado=False)


def ml_simular(rota, **param):
    """Imita as respostas da API para exercitar o mesmo fluxo, sem rede."""
    if rota.endswith("/domain_discovery/search"):
        return [{"category_id": "MLB100", "category_name": "Categoria simulada"}]
    if rota.startswith("/highlights/"):
        return {"content": [{"id": "MLB200", "type": "PRODUCT"},
                            {"id": "MLB301", "type": "ITEM"}, {"id": "MLB302", "type": "ITEM"},
                            {"id": "MLB303", "type": "ITEM"}, {"id": "MLB304", "type": "ITEM"}]}
    if rota == "/products/MLB200":
        return {"buy_box_winner": {"item_id": "MLB300"}}
    if rota.startswith("/users/"):
        return {"id": 123, "nickname": "Loja de demonstração",
                "seller_reputation": {"level_id": "5_green"}}
    if rota.endswith("/sale_price"):
        return {"currency_id": "BRL", "amount": {"MLB300": 249, "MLB301": 289,
                                                 "MLB302": 129}.get(rota.split("/")[2], 179)}
    if rota.startswith("/items/"):
        item = rota.split("/")[-1]
        return {"id": item, "site_id": "MLB", "condition": "new", "status": "active",
                "seller_id": 123, "official_store_id": None if item == "MLB304" else 50,
                "available_quantity": 0 if item == "MLB303" else 1,
                "title": {"MLB300": "Fritadeira fictícia 5 L", "MLB301": "Cafeteira fictícia",
                          "MLB302": "Fone fictício"}.get(item, "Excluído"),
                "permalink": "https://produto.mercadolivre.com.br/" + item}
    raise SemDados("simulação desconhecida")


def coletar_ml(api, args, motivos, cache, produtos):
    ids = ml_descobrir(api, args, motivos)
    print(f"  {len(ids)} anúncios distintos para conferir.", flush=True)
    for iid in ids:
        try:
            produtos.append(ml_avaliar(api, iid, cache, args))
        except SemDados as e:
            motivos["anúncios / " + str(e)] += 1


# ------------------------------------------------------------------- Shopee

def shopee_query(filtro, campos):
    return "{productOfferV2(" + filtro + "){nodes{" + campos + "}}}"


def variantes_busca(tema, args):
    """Formas da busca, da mais completa à mais simples. A primeira aceita fica memorizada."""
    k = "keyword:" + json.dumps(tema)
    com_ordem = f"{k},sortType:{ORDENS[args.ordem]},page:1,limit:{args.limite}"
    sem_ordem = f"{k},page:1,limit:{args.limite}"
    return [(com_ordem, SHOPEE_CAMPOS), (com_ordem, SHOPEE_CAMPOS_BASE),
            (sem_ordem, SHOPEE_CAMPOS_BASE), (f"{k},limit:{min(args.limite, 10)}", SHOPEE_CAMPOS_BASE)]


def shopee_nodes(api, opcoes, estado):
    """Tenta as variantes a partir da última que funcionou."""
    inicio = estado.get("variante", 0)
    ultimo = None
    for i in range(inicio, len(opcoes)):
        filtro, campos = opcoes[i]
        try:
            dados = api(shopee_query(filtro, campos))
        except ErroCampos as e:
            ultimo = e
            if i + 1 < len(opcoes):
                print("  A Shopee recusou a consulta; tentando uma forma mais simples...", flush=True)
            continue
        if i != inicio:
            estado["variante"] = i
        return [objeto(n) for n in lista(objeto(dados.get("productOfferV2")).get("nodes"))]
    if isinstance(ultimo, ErroInterno) and not estado.get("funcionou"):
        raise Interromper("A Shopee respondeu com erro interno (código 10000) em todas as "
                          "tentativas. Não é problema da sua senha. Tente de novo em alguns minutos.")
    raise ultimo or SemDados("consulta recusada")


def comissao_pct(v):
    """Aceita fração (0.08) ou percentual (8) e devolve percentual. Formato não documentado."""
    n = decimal(v)
    if n is None or n < 0:
        return None
    return n * 100 if n < 1 else n


def shopee_avaliar(n, args):
    iid = numero(n.get("itemId"))
    nome = texto(n.get("productName"))
    link = link_shopee(n.get("offerLink"))
    if not iid or not nome:
        raise SemDados("produto sem identificação")
    if not link:
        raise SemDados("sem link de afiliado")
    if iid in args.bloquear:
        raise SemDados("produto bloqueado")
    preco, teto = valor(n.get("priceMin")), valor(n.get("priceMax"))
    if not preco:
        raise SemDados("preço indisponível")
    if preco < args.piso:
        raise SemDados("abaixo do piso")
    nota = decimal(n.get("ratingStar"))
    if nota is None or nota <= 0:
        raise SemDados("nota não informada")
    if nota < args.nota:
        raise SemDados("nota abaixo do mínimo")
    vendas = int(numero(n.get("sales")) or 0)
    if vendas < args.vendas:
        raise SemDados("poucas vendas")
    desconto = decimal(n.get("priceDiscountRate"))
    pct = comissao_pct(n.get("commissionRate"))
    ganho = valor(n.get("commission"))
    if ganho is None and pct is not None:
        ganho = int((Decimal(preco) * pct / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    x = novo_produto(id=iid, chave="shopee:" + iid, nome=nome, link=link,
                     loja=texto(n.get("shopName")) or "Loja Shopee", preco=preco, afiliado=True,
                     img=n.get("imageUrl"))
    x.update(variantes=bool(teto and teto > preco),
             desconto=desconto if desconto is not None and 0 < desconto < 100 else None,
             comissao=pct, ganho=ganho, vendas=vendas, nota=nota)
    return x


def coletar_shopee(api, args, motivos, cache, produtos):
    estado = cache.setdefault("shopee", {})
    buscas = [("item " + i, [(f"itemId:{i}", SHOPEE_CAMPOS), (f"itemId:{i}", SHOPEE_CAMPOS_BASE)])
              for i in (args.item or [])]
    temas = args.tema or ([] if buscas else list(SHOPEE_TEMAS))
    buscas += [(tema, variantes_busca(tema, args)) for tema in temas]
    vistos = set()
    for rotulo, opcoes in buscas:
        try:
            nodes = shopee_nodes(api, opcoes, estado if not rotulo.startswith("item ") else {})
            if not nodes:
                raise SemDados("busca sem resultados")
        except SemDados as e:
            motivos["busca / " + str(e)] += 1
            continue
        estado["funcionou"] = True
        print(f"  {texto(rotulo)}: {len(nodes)} produtos", flush=True)
        for n in nodes:
            iid = numero(n.get("itemId"))
            if iid and iid in vistos:
                continue
            if iid:
                vistos.add(iid)
            try:
                produtos.append(shopee_avaliar(n, args))
            except SemDados as e:
                motivos["produtos / " + str(e)] += 1


def shopee_simular(query):
    """Respostas fictícias da Open API, sem rede."""
    base = {"shopName": "Loja de demonstração", "ratingStar": "4.8", "sales": 1200,
            "priceDiscountRate": 0, "commissionRate": "0.08"}
    nodes = [
        dict(base, itemId=9001, productName="Air fryer fictícia 4 L", priceMin="219.90",
             priceMax="219.90", priceDiscountRate=35, commissionRate="0.1",
             offerLink="https://s.shopee.com.br/demo1"),
        dict(base, itemId=9002, productName="Fone Bluetooth fictício", priceMin="89.90",
             priceMax="99.90", offerLink="https://s.shopee.com.br/demo2"),
        dict(base, itemId=9003, productName="Smartwatch fictício", priceMin="159.00",
             priceMax="159.00", priceDiscountRate=40, offerLink="https://s.shopee.com.br/demo3"),
        dict(base, itemId=9004, productName="Excluído: nota baixa", priceMin="120.00",
             priceMax="120.00", ratingStar="3.9", offerLink="https://s.shopee.com.br/demo4"),
        dict(base, itemId=9005, productName="Excluído: sem link", priceMin="140.00",
             priceMax="140.00", offerLink=""),
        dict(base, itemId=9006, productName="Excluído: barato demais", priceMin="19.90",
             priceMax="19.90", offerLink="https://s.shopee.com.br/demo6"),
    ]
    return {"productOfferV2": {"nodes": nodes}}


# ---------------------------------------------------------------- histórico

def novo_produto(**k):
    x = dict(base=None, queda=None, variantes=False, desconto=None, comissao=None,
             ganho=None, vendas=None, nota=None)
    x.update(k)
    return x


def comparar(produto, dias, hoje):
    """Compara com a mediana das mínimas de dias anteriores (pelo menos 7 nos últimos 30)."""
    inicio, fim = (hoje - timedelta(days=30)).isoformat(), hoje.isoformat()
    antigos = [v for d, v in dias.items() if inicio <= d < fim and type(v) is int and v > 0]
    if len(antigos) >= 7:
        base = int(Decimal(str(median(antigos))).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        produto["base"] = base
        produto["queda"] = Decimal(100) * (base - produto["preco"]) / base
    dias[fim] = min(produto["preco"], dias.get(fim, produto["preco"]))


def chave_v1(chave):
    """Converte a chave da versão 1 (anúncio:vendedor:catálogo:variante) para a atual."""
    partes = chave.split(":")
    if len(partes) == 4 and codigo(partes[0]):
        return f"{partes[0]}:{partes[1]}:{partes[3]}"
    return chave


def ler_historico(caminho, hoje):
    if not caminho.exists():
        return {}
    try:
        original = json.loads(caminho.read_text(encoding="utf-8"))
        if not isinstance(original, dict):
            raise ValueError("formato inesperado")
    except (ValueError, OSError) as e:
        reserva = caminho.with_name(f"minimas.corrompido-{datetime.now(FUSO):%Y%m%d-%H%M%S}.json")
        try:
            caminho.replace(reserva)
            print(f"  Aviso: histórico ilegível ({texto(e)[:60]}). Guardado em {reserva.name}; "
                  "recomeçando do zero.")
        except OSError:
            raise Parar(f"Histórico ilegível e não foi possível movê-lo: {caminho}")
        return {}
    corte, fim = (hoje - timedelta(days=30)).isoformat(), hoje.isoformat()
    dados = {}
    for chave, dias in original.items():
        destino = dados.setdefault(chave_v1(str(chave)), {})
        for d, v in objeto(dias).items():
            if corte <= str(d) <= fim and type(v) is int and v > 0:
                destino[d] = min(v, destino.get(d, v))
    return {k: v for k, v in dados.items() if v}


# ------------------------------------------------------------------ saídas

def triagem(x, args):
    q = x["queda"]
    if q is not None and q >= args.queda:
        return "Priorizar"
    if x["desconto"] is not None and x["desconto"] >= args.desconto:
        return "Conferir desconto"
    return "Sem base" if q is None else "Observar"


def csv_painel(produtos, demo, plataforma):
    buf = io.StringIO(newline="")
    w = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_NONE, lineterminator="\r\n")
    w.writerow(COLUNAS)
    for x in produtos:
        w.writerow([campo(("[DEMO] " if demo else "") + x["nome"]), plataforma, reais(x["preco"]),
                    "", "", "", "", campo(x["loja"]), "", "", "nao", "" if demo else x["link"], ""])
    return "\ufeff" + buf.getvalue()


def pct_txt(n):
    return "" if n is None else f"{n:.0f}%" if n == int(n) else f"{n:.2f}%".replace(".", ",")


def imagem_ok(v):
    try:
        u = urlsplit(str(v or ""))
        host = (u.hostname or "").lower()
        if u.scheme == "https" and not u.port and (
                host.endswith(".susercontent.com") or host.endswith(".shopee.com.br")
                or host.endswith(".shopeemobile.com") or host.endswith(".mlstatic.com")):
            return str(v)
    except ValueError:
        pass
    return ""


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


def item_painel(x, args, pos):
    return {
        "pos": pos, "id": x["id"], "nome": x["nome"], "loja": x["loja"],
        "link": "" if args.demo else x["link"], "img": "" if args.demo else imagem_ok(x.get("img")),
        "preco": x["preco"], "preco_txt": "R$ " + reais(x["preco"]), "variantes": x["variantes"],
        "base_txt": "" if x["base"] is None else "R$ " + reais(x["base"]),
        "queda": None if x["queda"] is None else float(x["queda"]), "queda_txt": pct_txt(x["queda"]),
        "desconto": None if x["desconto"] is None else float(x["desconto"]),
        "desconto_txt": pct_txt(x["desconto"]),
        "ganho": x["ganho"], "ganho_txt": "" if x["ganho"] is None else "R$ " + reais(x["ganho"]),
        "comissao_txt": pct_txt(x["comissao"]),
        "nota_txt": "" if x["nota"] is None else f"{x['nota']:.1f}".replace(".", ","),
        "vendas": x["vendas"], "triagem": triagem(x, args)}


def pagina(produtos, hora, args, motivos, plataforma, parcial, diag=()):
    itens = [item_painel(x, args, i) for i, x in enumerate(produtos)]
    ganhos = [x["ganho"] for x in produtos if x["ganho"]]
    prior = sum(1 for i in itens if i["triagem"] == "Priorizar")
    numeros = [(str(len(itens)), "ofertas para revisar"), (str(prior), "com queda real de preço"),
               ("R$ " + reais(max(ganhos)) if ganhos else "—", "maior comissão estimada"),
               (str(sum(n for k, n in motivos.items() if k.startswith(("produtos /", "anúncios /")))),
                "descartadas pelos filtros")]
    num_html = "".join(f'<div class="num"><b>{escape(a)}</b><span>{escape(b)}</span></div>'
                       for a, b in numeros)
    avisos = ""
    if parcial or (not itens and motivos):
        motivo_txt = "".join(f"<li>{escape(k.split(' / ', 1)[-1])}{f' ({n}x)' if n > 1 else ''}</li>"
                             for k, n in motivos.items())
        avisos += ('<div class="aviso"><h2>' + ("Busca incompleta" if itens else "Nenhuma oferta encontrada")
                   + "</h2>O que aconteceu:<ul>" + motivo_txt + "</ul></div>")
    if diag:
        linhas = "".join(f'<li><span class="{"ok" if ok else "erro"}">{"OK" if ok else "ERRO"}</span> '
                         f"{escape(n)}: {escape(d)}</li>" for n, ok, d in diag)
        avisos += ('<div class="aviso"><h2>Teste da conexão com a Shopee</h2>'
                   "Se tudo deu ERRO com código 10000, a Shopee está instável ou a sua liberação da API "
                   "ainda não terminou. Tente em alguns minutos e confira no painel de afiliados > Open API "
                   "se o app está ativo.<ul>" + linhas + "</ul></div>")
    if plataforma == "Shopee":
        nota_link = ("Os links da Shopee já são o seu link de afiliado. O desconto é o anunciado pela loja e "
                     "pode partir de um preço inflado.")
        cores = ""
    else:
        nota_link = "Os links do Mercado Livre não são de afiliado: gere o seu antes de divulgar."
        cores = ":root{--cor:#2d3277;--cor2:#3483fa}"
    titulo = ("Demonstração" if args.demo else plataforma) + f" · {len(itens)} ofertas"
    refresh = '<meta http-equiv="refresh" content="60">' if args.intervalo else ""
    return f"""<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{refresh}
<title>QT Radar | {escape(titulo)}</title><style>{PAINEL_CSS}{cores}</style></head><body>
<header><div class="topo"><div><div class="marca">QT RADAR {VERSAO}{' · DADOS FICTÍCIOS' if args.demo else ''}</div>
<h1>{escape(titulo)}</h1></div><div class="quando">Consulta de {escape(hora)} (Brasília)</div></div></header>
<main><section class="numeros">{num_html}</section>{avisos}
<div class="barra"{' hidden' if not itens else ''}><div id="chips" style="display:flex;gap:8px;flex-wrap:wrap"></div>
<input id="busca" type="search" placeholder="Buscar produto ou loja">
<select id="ordem"><option value="padrao">Ordem sugerida</option><option value="queda">Maior queda</option>
<option value="ganho">Maior comissão</option><option value="desconto">Maior desconto</option>
<option value="preco">Menor preço</option><option value="vendas">Mais vendidos</option></select></div>
<section id="grade" class="grade"></section>
<footer>{escape(nota_link)} Antes de divulgar, confira o preço final com frete e cupom no carrinho.
A mensagem copiada já traz o aviso de link de afiliado. "Priorizar" exige 7 dias de histórico
(queda de {args.queda}% ou mais sobre a mediana).</footer></main>
<div id="toast" class="toast"></div>
<script type="application/json" id="dados">{json_html({"itens": itens})}</script>
<script>{PAINEL_JS}</script></body></html>"""


# ------------------------------------------------------------------ rodada

def rodada(api, args):
    agora = datetime.now(FUSO)
    hoje, hora = agora.date(), agora.strftime("%d/%m/%Y às %H:%M")
    shopee = args.loja == "shopee"
    plataforma = "Shopee" if shopee else "Mercado Livre"
    print(f"\nQT Radar {VERSAO} | {hora} | {plataforma}{' | TESTE' if args.demo else ''}")
    pasta = args.saida.resolve() / ("Demonstracao" if args.demo else "") / (
        "Shopee" if shopee else "MercadoLivre")
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / "minimas.json"
    usar_hist = args.historico and not args.demo
    hist = ler_historico(caminho, hoje) if usar_hist else {}
    motivos, cache, produtos, parcial = Counter(), {}, [], False
    try:
        (coletar_shopee if shopee else coletar_ml)(api, args, motivos, cache, produtos)
    except Interromper as e:
        parcial = True
        motivos["interrompido / " + str(e)] += 1
        print("  " + str(e))
    diag = []
    if shopee and not args.demo and not produtos and callable(api):
        print("  Nada encontrado. Testando a conexão por partes...", flush=True)
        diag = diagnostico(api, mostrar=False)
    demo_base = {"MLB300": 33900, "MLB301": 29900, "9001": 25990, "9002": 9290}
    for x in produtos:
        if args.demo:
            base = demo_base.get(x["id"])
            dias = {(hoje - timedelta(days=i)).isoformat(): base for i in range(1, 8)} if base else {}
            comparar(x, dias, hoje)
        elif usar_hist:
            comparar(x, hist.setdefault(x["chave"], {}), hoje)
    ordem = {"Priorizar": 0, "Conferir desconto": 1, "Observar": 2, "Sem base": 3}
    produtos.sort(key=lambda x: (ordem[triagem(x, args)], -(x["queda"] or 0),
                                 -(x["ganho"] or 0), x["preco"]))
    destaques = [x for x in produtos if x["queda"] is not None and x["queda"] >= args.queda]
    if args.demo:
        verificar_demo(produtos, destaques, shopee)
    # Saídas primeiro; o histórico só avança se tudo foi gravado.
    try:
        for nome, lote in (("Revisar", produtos), ("Priorizar", destaques)):
            conteudo = csv_painel(lote, args.demo, plataforma)
            if not all(len(l.split(";")) == 13 for l in conteudo.splitlines()):
                raise Parar("Exportação inválida.")
            gravar(pasta / (nome + ".csv"), conteudo)
        painel = pasta / "Radar.html"
        gravar(painel, pagina(produtos, hora, args, motivos, plataforma, parcial, diag))
        if usar_hist:
            gravar(caminho, json.dumps(hist, ensure_ascii=False))
    except PermissionError as e:
        raise Interromper(f"Não foi possível gravar {Path(e.filename or '').name or 'um arquivo'}. "
                          "Feche o CSV no Excel e rode de novo. O histórico não foi alterado.")
    print(f"  {len(produtos)} para revisar. {len(destaques)} com queda relevante.")
    for causa, n in motivos.items():
        print(f"  {n} | {causa}")
    print("  Painel:", painel)
    print("  Lista para importar:", pasta / "Revisar.csv")
    if args.demo:
        print("  Teste concluído. Dados fictícios, links desativados.")
    elif not usar_hist:
        print("  Histórico desligado: sem mediana nem queda; Priorizar.csv só com o cabeçalho.")
    if not shopee and not produtos and any("HTTP 403" in k for k in motivos):
        raise Parar("Acesso recusado. Verifique os recursos liberados para sua aplicação.")
    return painel


SONDAS = [
    ("Consulta mínima (lista geral)", "{productOfferV2(listType:0,page:1,limit:1){nodes{itemId}}}"),
    ("Busca por palavra", '{productOfferV2(keyword:"fone",page:1,limit:1){nodes{itemId productName}}}'),
    ("Busca com ordem (sortType 2)",
     '{productOfferV2(keyword:"fone",sortType:2,page:1,limit:1){nodes{itemId}}}'),
    ("Campos básicos", '{productOfferV2(keyword:"fone",page:1,limit:1){nodes{' + SHOPEE_CAMPOS_BASE + "}}}"),
    ("Campos de comissão", '{productOfferV2(keyword:"fone",page:1,limit:1){nodes{itemId commissionRate commission}}}'),
]


def diagnostico(api, mostrar=True):
    """Testa a consulta em partes. Devolve [(nome, ok, detalhe)]."""
    resultado = []
    agora = datetime.now(timezone.utc)
    if mostrar:
        print(f"\nDiagnóstico da Shopee | relógio do computador: {agora:%d/%m/%Y %H:%M:%S} UTC\n")
    for nome, query in SONDAS:
        try:
            dados = api(query)
            n = len(lista(objeto(dados.get("productOfferV2")).get("nodes")))
            resultado.append((nome, True, f"{n} item(ns)"))
        except Parar as e:
            resultado.append((nome, False, str(e)))
            break
        except (SemDados, Interromper) as e:
            resultado.append((nome, False, str(e)))
        if mostrar:
            n, ok, det = resultado[-1]
            print(f"  {'OK  ' if ok else 'ERRO'}  {n}: {det}", flush=True)
    return resultado


def verificar_demo(produtos, destaques, shopee):
    if shopee:
        ok = ([p["id"] for p in produtos] == ["9001", "9003", "9002"]
              and produtos[0]["base"] == 25990 and [x["id"] for x in destaques] == ["9001"]
              and produtos[0]["ganho"] == 2199 and produtos[2]["variantes"])
    else:
        ok = ([p["id"] for p in produtos] == ["MLB300", "MLB301", "MLB302"]
              and produtos[0]["base"] == 33900 and produtos[2]["queda"] is None
              and [x["id"] for x in destaques] == ["MLB300"])
    if not ok:
        raise Parar("A simulação não produziu o resultado esperado.")


# ------------------------------------------------- credenciais no computador

def caminho_cofre():
    base = os.environ.get("APPDATA")
    return Path(base) / "QT Radar" / "shopee.dat" if base else None


def _dpapi(protegendo, dados):
    """Proteção do Windows (DPAPI): só o mesmo usuário, no mesmo computador, abre o arquivo."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    entrada, _b1 = blob(dados)
    entropia, _b2 = blob(b"QT-Radar-2")
    saida = BLOB()
    funcao = crypt32.CryptProtectData if protegendo else crypt32.CryptUnprotectData
    ok = funcao(ctypes.byref(entrada), None, ctypes.byref(entropia), None, None,
                0x1, ctypes.byref(saida))  # 0x1 = sem janelas do sistema
    if not ok:
        raise OSError("proteção do Windows indisponível")
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(saida.pbData, ctypes.c_void_p))


def cofre_disponivel():
    return os.name == "nt" and caminho_cofre() is not None


def cofre_ler(desproteger=None):
    caminho = caminho_cofre()
    if not caminho or not caminho.exists():
        return None
    try:
        bruto = (desproteger or (lambda b: _dpapi(False, b)))(caminho.read_bytes())
        d = json.loads(bruto.decode("utf-8"))
        return str(d["app_id"]), str(d["segredo"])
    except (OSError, ValueError, KeyError, TypeError):
        print("  Credenciais salvas ilegíveis. Digite de novo.")
        return None


def cofre_gravar(app_id, segredo, proteger=None):
    caminho = caminho_cofre()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    dados = json.dumps({"app_id": app_id, "segredo": segredo}).encode("utf-8")
    caminho.write_bytes((proteger or (lambda b: _dpapi(True, b)))(dados))
    return caminho


def cofre_apagar():
    caminho = caminho_cofre()
    if caminho and caminho.exists():
        caminho.unlink()
        return True
    return False


def ler_com_asteriscos(pergunta, getwch, escrever):
    """Leitura que mostra * a cada caractere. Aceita colar com o botão direito."""
    escrever(pergunta)
    chars = []
    while True:
        c = getwch()
        if c in ("\r", "\n"):
            escrever("\n")
            return "".join(chars)
        if c == "\x03":
            raise KeyboardInterrupt
        if c in ("\x00", "\xe0"):
            getwch()  # tecla especial (setas, F1...): ignora
            continue
        if c == "\x08":
            if chars:
                chars.pop()
                escrever("\b \b")
            continue
        if c.isprintable():
            chars.append(c)
            escrever("*")


def ler_oculto(pergunta):
    if os.name == "nt":
        import msvcrt

        def escrever(t):
            sys.stdout.write(t)
            sys.stdout.flush()
        return ler_com_asteriscos(pergunta, msvcrt.getwch, escrever)
    return getpass(pergunta)


# --------------------------------------------------------------- interface

def ler_argumentos(argv):
    p = argparse.ArgumentParser(description=f"QT Radar {VERSAO} | Shopee e Mercado Livre")
    p.add_argument("--loja", choices=("shopee", "mercadolivre"), default="shopee")
    p.add_argument("--demo", action="store_true", help="Teste sem credenciais nem rede.")
    p.add_argument("--diagnostico", action="store_true", help="Shopee: testa a consulta por partes.")
    p.add_argument("--abrir", action="store_true", help="Abre o relatório no navegador.")
    p.add_argument("--tema", action="append", help="Palavra-chave (Shopee) ou título para achar a categoria (ML). Pode repetir.")
    p.add_argument("--categoria", action="append", help="ML: código MLB da categoria. Pode repetir.")
    p.add_argument("--item", action="append", help="Shopee: itemId. ML: anúncio MLB sem hífen. Pode repetir.")
    p.add_argument("--limite", type=int, default=20, help="Itens por tema (Shopee 1-50, ML 1-20).")
    p.add_argument("--ordem", choices=sorted(ORDENS), default="vendidos", help="Shopee: ordem da busca.")
    p.add_argument("--intervalo", type=int, default=0, help="Minutos entre rodadas (5-1440). Zero roda uma vez.")
    p.add_argument("--piso", default="50", help="Preço mínimo em reais. Padrão R$ 50.")
    p.add_argument("--nota", default="4.5", help="Shopee: nota mínima da loja/produto. Padrão 4,5.")
    p.add_argument("--vendas", type=int, default=50, help="Shopee: vendas mínimas. Padrão 50.")
    p.add_argument("--desconto", type=int, default=30, help="Desconto anunciado para 'Conferir'. Padrão 30.")
    p.add_argument("--bloquear", action="append", default=[], help="ID de vendedor (ML) ou item (Shopee) a excluir.")
    p.add_argument("--lideres", action="store_true", help="ML: inclui MercadoLíder Gold/Platinum.")
    p.add_argument("--historico", action="store_true", help="Guarda mínimas diárias locais (30 dias).")
    p.add_argument("--queda", type=int, default=10, help="Queda %% para priorizar. Padrão 10.")
    p.add_argument("--saida", type=Path, default=pasta_base() / "Resultados_QT", help="Pasta de resultados.")
    args = p.parse_args(argv)
    maximo = 50 if args.loja == "shopee" else 20
    if not 1 <= args.limite <= maximo:
        p.error(f"Use --limite de 1 a {maximo} para {args.loja}.")
    if not 1 <= args.queda <= 100 or not 1 <= args.desconto <= 99 or args.vendas < 0:
        p.error("Use --queda de 1 a 100, --desconto de 1 a 99 e --vendas a partir de 0.")
    if args.intervalo and not 5 <= args.intervalo <= 1440:
        p.error("Escolha de 5 a 1440 minutos, ou 0 para uma única rodada.")
    if args.loja == "mercadolivre":
        args.categoria = [str(v).upper() for v in (args.categoria or [])]
        args.item = [str(v).upper() for v in (args.item or [])]
        if any(not codigo(v) for v in args.categoria + args.item):
            p.error("Use IDs como MLB123456, sem hífen.")
    else:
        if args.categoria:
            p.error("--categoria é só para o Mercado Livre. Na Shopee use --tema.")
        if any(not numero(v) for v in (args.item or [])):
            p.error("Na Shopee, --item aceita só o número do itemId.")
    if any(not numero(v) for v in args.bloquear):
        p.error("Informe apenas números em --bloquear.")
    args.piso = piso_centavos(args.piso)
    if args.piso is None:
        p.error("Preço mínimo inválido. Use 50 ou 49,90.")
    args.nota = decimal(args.nota)
    if args.nota is None or not 0 <= args.nota <= 5:
        p.error("Nota mínima de 0 a 5.")
    if args.demo:
        args.categoria, args.item, args.tema, args.bloquear = [], [], ["Teste"], []
        args.piso, args.queda, args.intervalo, args.lideres = 5000, 10, 0, False
        args.nota, args.vendas, args.desconto = Decimal("4.5"), 50, 30
        if args.loja == "mercadolivre":
            args.piso = 0
    return args


def credencial(env, pergunta, oculto):
    v = os.environ.get(env, "").strip()
    if v:
        return v
    if not sys.stdin or not sys.stdin.isatty():
        raise Parar(f"Forneça {env} no ambiente ou use --demo.")
    return (ler_oculto(pergunta) if oculto else input(pergunta)).strip()


def criar_api(args):
    if args.demo:
        return shopee_simular if args.loja == "shopee" else ml_simular
    if args.loja == "shopee":
        app_id = os.environ.get("SHOPEE_APP_ID", "").strip()
        segredo = os.environ.get("SHOPEE_APP_SECRET", "").strip()
        origem = "ambiente"
        if not (app_id and segredo) and cofre_disponivel():
            salvo = cofre_ler()
            if salvo:
                app_id, segredo = salvo
                origem = "salvo"
                print("Usando o AppID e a senha salvos neste computador.")
        if not (app_id and segredo):
            origem = "digitado"
            print("\nCopie o AppID e a Senha em: painel de afiliados da Shopee > Open API.")
            print("Para colar aqui, clique com o botão direito dentro desta janela.\n")
            app_id = credencial("SHOPEE_APP_ID", "AppID: ", False)
            segredo = credencial("SHOPEE_APP_SECRET", "Senha (aparece como *****): ", True)
        api = Shopee(app_id, segredo)
        api.origem = origem
        if origem == "digitado" and cofre_disponivel() and sys.stdin.isatty():
            r = input("Guardar neste computador para não digitar de novo? (S/n): ").strip().lower()
            api.salvar = not r.startswith("n")
        return api
    token = credencial("ML_ACCESS_TOKEN", "Access token OAuth do Mercado Livre (oculto): ", True)
    return MercadoLivre(token)


def caminho_prefs():
    c = caminho_cofre()
    return c.with_name("preferencias.json") if c else pasta_base() / "Resultados_QT" / "preferencias.json"


def ler_prefs():
    try:
        d = json.loads(caminho_prefs().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def gravar_prefs(**k):
    d = ler_prefs()
    d.update(k)
    try:
        caminho_prefs().parent.mkdir(parents=True, exist_ok=True)
        caminho_prefs().write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def perguntar_temas(padrao):
    print("\nDigite os temas separados por vírgula (Enter mantém: " + ", ".join(padrao) + ")")
    return [texto(t)[:60] for t in input("Temas: ").split(",") if texto(t)][:10] or list(padrao)


def menu():
    """Poucas perguntas: Enter já busca na Shopee com os temas de sempre."""
    prefs = ler_prefs()
    temas = [texto(t) for t in lista(prefs.get("temas_shopee")) if texto(t)] or list(SHOPEE_TEMAS)
    print(f"QT Radar {VERSAO} | caçador de ofertas\n")
    print("  Enter) Buscar na Shopee: " + ", ".join(temas))
    print("  1) Mudar os temas e buscar na Shopee")
    print("  2) Buscar no Mercado Livre")
    print("  3) Ver demonstração (dados fictícios)")
    print("  4) Testar a conexão com a Shopee")
    if cofre_disponivel():
        print("  5) Apagar o AppID e a senha salvos")
    print("  0) Sair\n")
    escolha = input("Escolha e tecle Enter: ").strip()
    if escolha == "0":
        return None
    if escolha == "5":
        print("Credenciais apagadas." if cofre_apagar() else "Não havia credenciais salvas.")
        return None
    if escolha == "3":
        return ["--demo", "--loja", "shopee", "--abrir"]
    if escolha == "4":
        return ["--loja", "shopee", "--diagnostico"]
    if escolha == "2":
        temas_ml = [texto(t) for t in lista(prefs.get("temas_ml")) if texto(t)] or list(ML_TEMAS)
        temas_ml = perguntar_temas(temas_ml)
        gravar_prefs(temas_ml=temas_ml)
        hist = input("Guardar histórico de preços por 30 dias? (s/N): ").strip().lower()
        argv = ["--loja", "mercadolivre", "--abrir"] + (["--historico"] if hist.startswith("s") else [])
        return argv + [a for t in temas_ml for a in ("--tema", t)]
    if escolha == "1":
        temas = perguntar_temas(temas)
        gravar_prefs(temas_shopee=temas)
    elif escolha:
        print("Opção não reconhecida.")
        return None
    print("\nBuscando... se a Shopee estiver instável, pode levar cerca de 1 minuto.")
    return ["--loja", "shopee", "--abrir", "--historico"] + [a for t in temas for a in ("--tema", t)]


def configurar_saida():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def executar(argv):
    args = ler_argumentos(argv)
    if args.diagnostico and args.loja == "shopee" and not args.demo:
        diagnostico(criar_api(args))
        print(f"\nRelógio do computador (UTC): {datetime.now(timezone.utc):%H:%M:%S}. "
              "Se estiver errado, acerte a hora do Windows.")
        return
    api = criar_api(args)
    while True:
        try:
            painel = rodada(api, args)
            if args.abrir:
                webbrowser.open(painel.as_uri())
                args.abrir = False
        except Interromper as e:
            print("  " + str(e))
            if not args.intervalo:
                raise Parar("Rodada incompleta.")
        if not args.intervalo:
            return
        print(f"  Próxima consulta em {args.intervalo} minutos. Ctrl+C para parar.", flush=True)
        time.sleep(args.intervalo * 60)


def principal(argv=None):
    configurar_saida()
    argv = sys.argv[1:] if argv is None else argv
    interativo = not argv and sys.stdin is not None and sys.stdin.isatty()
    codigo_saida = 0
    try:
        if interativo:
            argv = menu()
        if argv is not None:
            executar(argv)
    except KeyboardInterrupt:
        print("\nConsulta interrompida.")
    except (Parar, EOFError, OSError, ValueError, csv.Error) as e:
        print("Consulta interrompida:", e, file=sys.stderr)
        print("Antes de usar resultados anteriores, confira a data do relatório.", file=sys.stderr)
        codigo_saida = 1
    if interativo:
        try:
            input("\nTecle Enter para fechar.")
        except (EOFError, KeyboardInterrupt):
            pass
    return codigo_saida


if __name__ == "__main__":
    sys.exit(principal())
