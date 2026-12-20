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
import contextlib
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from getpass import getpass
import hashlib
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

import ganhos
import painel_web
import rotina
import verificacao

VERSAO = "2.3"
FUSO = timezone(timedelta(hours=-3))
COLUNAS = ["produto", "plataforma", "preco", "frete", "regiao", "mediana", "concorrente", "vendedor", "pagamento", "cupom", "ja_aplicado", "link", "condicoes"]

ML_API = "https://api.mercadolibre.com"
ML_TEMAS = ("Fritadeira elétrica sem óleo 5 L", "Smart TV 50 4K", "Fone de ouvido Bluetooth")

SHOPEE_API = "https://open-api.affiliate.shopee.com.br/graphql"
# Nichos prontos: o usuário não precisa digitar temas.
NICHOS = {
    "Tech": ("fone bluetooth", "smartwatch", "carregador turbo", "power bank", "caixa de som bluetooth",
             "mouse sem fio", "teclado mecânico", "ssd", "monitor", "webcam"),
    "Casa": ("air fryer", "aspirador robô", "cafeteira", "liquidificador", "panela elétrica",
             "lâmpada inteligente", "ventilador", "organizador", "jogo de panelas", "umidificador"),
}
SHOPEE_TEMAS = tuple(t for temas in NICHOS.values() for t in temas)
LIMITE_PADRAO_NICHOS = 12
# Campos confirmados em clientes públicos da Open API de afiliados (Brasil).
SHOPEE_CAMPOS_BASE = ("itemId productName priceMin priceMax priceDiscountRate "
                      "sales ratingStar shopName offerLink productLink imageUrl")
SHOPEE_CAMPOS = SHOPEE_CAMPOS_BASE + " commissionRate commission shopType"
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
                    raise Parar(ao_401) from None
                if ex.code == 429:
                    self.limite(tentativa, ex.headers.get("Retry-After") if ex.headers else None)
                    continue
                if ex.code not in (500, 502, 503, 504):
                    raise SemDados("HTTP " + str(ex.code)) from None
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
        req = Request(url, headers={"Authorization": "Bearer " + self.token,  # noqa: S310 (só https fixo)
                                    "Accept": "application/json",
                                    "User-Agent": "QT-Radar-BR/" + VERSAO})
        corpo = self._abrir(req, "Token recusado (HTTP 401). Gere um novo access token pelo OAuth.")
        try:
            return json.loads(corpo, parse_float=Decimal)
        except ValueError:
            raise SemDados("resposta inválida") from None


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
                raise SemDados("resposta inválida da Shopee") from None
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
                        preco=cent, afiliado=False, tipo_loja=1 if oficial else None)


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
    x.update(teto=teto, tipo_loja=n.get("shopType"),
             variantes=bool(teto and teto > preco),
             desconto=desconto if desconto is not None and 0 < desconto < 100 else None,
             comissao=pct, ganho=ganho, vendas=vendas, nota=nota)
    return x


def coletar_shopee(api, args, motivos, cache, produtos):
    estado = cache.setdefault("shopee", {})
    buscas = [("item " + i, [(f"itemId:{i}", SHOPEE_CAMPOS), (f"itemId:{i}", SHOPEE_CAMPOS_BASE)])
              for i in (args.item or [])]
    temas = args.tema or ([] if buscas else list(SHOPEE_TEMAS))
    if args.maior_comissao:
        buscas += [(tema, ganhos.variantes_maior_comissao(tema, args.limite) + variantes_busca(tema, args))
                   for tema in temas]
    else:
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
                x = shopee_avaliar(n, args)
                x["tema"] = None if rotulo.startswith("item ") else rotulo
                produtos.append(x)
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
            raise Parar(f"Histórico ilegível e não foi possível movê-lo: {caminho}") from None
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


def dados_painel(produtos, hora, args, motivos, plataforma, parcial, diag=(), ganhos=None):
    return {"versao": VERSAO, "plataforma": plataforma, "demo": args.demo, "hora": hora,
            "parcial": parcial, "intervalo": args.intervalo, "queda_min": args.queda,
            "itens": [item_painel(x, args, i) for i, x in enumerate(produtos)],
            "motivos": [[k.split(" / ", 1)[-1], n] for k, n in motivos.items()],
            "descartados": sum(n for k, n in motivos.items() if k.startswith(("produtos /", "anúncios /"))),
            "diagnostico": [list(d) for d in diag], "ganhos": ganhos}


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
        "vendas": x["vendas"], "triagem": triagem(x, args), "tema": x.get("tema", ""),
        "confianca": x.get("confianca"), "nova": False,
        "hist": sorted([d, v] for d, v in (x.get("hist") or {}).items())}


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
    resumo_ganhos = None
    if shopee and not args.sem_ganhos and (args.demo or produtos):
        resumo_ganhos = relatorio_ganhos(api, args, pasta)
    demo_base = {"MLB300": 33900, "MLB301": 29900, "9001": 25990, "9002": 9290}
    for x in produtos:
        if args.demo:
            base = demo_base.get(x["id"])
            dias = {(hoje - timedelta(days=i)).isoformat(): base for i in range(1, 8)} if base else {}
            comparar(x, dias, hoje)
            x["hist"] = dict(dias)
        elif usar_hist:
            comparar(x, hist.setdefault(x["chave"], {}), hoje)
            x["hist"] = dict(hist[x["chave"]])
    for x in produtos:
        # Na demonstração o tema é fictício ("Teste"): não vale checar se o nome fala do tema.
        x["confianca"] = verificar(x, x.get("hist") or {}, hoje, None if args.demo else x.get("tema"))
    ordem = {"Priorizar": 0, "Conferir desconto": 1, "Observar": 2, "Sem base": 3}
    nivel = {"verificada": 0, "provavel": 1, "suspeita": 2}
    produtos.sort(key=lambda x: (nivel.get(x["confianca"]["nivel"], 1), ordem[triagem(x, args)],
                                 -(x["queda"] or 0), -(x["ganho"] or 0), x["preco"]))
    destaques = [x for x in produtos if x["queda"] is not None and x["queda"] >= args.queda
                 and x["confianca"]["nivel"] != "suspeita"]
    reais_ = [x for x in produtos if x["confianca"]["nivel"] != "suspeita"]
    if args.demo:
        verificar_demo(produtos, destaques, shopee)
    # Saídas primeiro; o histórico só avança se tudo foi gravado.
    try:
        for nome, lote in (("Revisar", reais_), ("Priorizar", destaques)):
            conteudo = csv_painel(lote, args.demo, plataforma)
            if not all(len(linha.split(";")) == 13 for linha in conteudo.splitlines()):
                raise Parar("Exportação inválida.")
            gravar(pasta / (nome + ".csv"), conteudo)
        painel = pasta / "Radar.html"
        dados = dados_painel(produtos, hora, args, motivos, plataforma, parcial, diag, resumo_ganhos)
        if not args.demo:
            dados["itens"], novas = acumular_do_dia(pasta / "ofertas_hoje.json", dados["itens"], agora)
            dados["titulo"] = "Ofertas de hoje"
            dados["atualizado"] = f"Atualizado às {agora:%H:%M}"
        else:
            novas = len(dados["itens"])
        gravar(painel, painel_web.pagina(dados))
        if usar_hist:
            gravar(caminho, json.dumps(hist, ensure_ascii=False))
    except PermissionError as e:
        raise Interromper(f"Não foi possível gravar {Path(e.filename or '').name or 'um arquivo'}. "
                          "Feche o CSV no Excel e rode de novo. O histórico não foi alterado.") from None
    args.resumo = {"total": len(produtos), "priorizar": len(destaques), "plataforma": plataforma,
                   "suspeitas": len(produtos) - len(reais_),
                   "conferir": sum(1 for x in reais_ if triagem(x, args) == "Conferir desconto"),
                   "motivos": [[k.split(" / ", 1)[-1], n] for k, n in motivos.items()],
                   "diagnostico": [list(d) for d in diag], "painel": None}
    print(f"  {len(produtos)} para revisar. {len(destaques)} com queda relevante.")
    for causa, n in motivos.items():
        print(f"  {n} | {causa}")
    args.resumo["painel"] = painel
    args.resumo["novas_verificadas"] = sum(
        1 for i in dados["itens"] if i.get("nova") and (i.get("confianca") or {}).get("nivel") == "verificada")
    args.resumo["novas"] = novas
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


def verificar(x, hist, hoje, tema):
    """Selo de oferta real. Um erro aqui nunca derruba a rodada."""
    try:
        return verificacao.avaliar(x, hist, tema, hoje)
    except Exception as e:  # noqa: BLE001
        rotina.log().warning("verificação falhou para %s: %s", x.get("id"), e)
        return {"nivel": "provavel", "motivos": [], "pontos": 0}


def acumular_do_dia(caminho, itens, agora, horas=10):
    """Junta as rodadas do dia num só painel. Marca as novas; descarta o que sumiu há muitas horas."""
    hoje = agora.date().isoformat()
    try:
        antes = json.loads(caminho.read_text(encoding="utf-8"))
        if not isinstance(antes, dict) or antes.get("data") != hoje:
            antes = {}
    except (OSError, ValueError):
        antes = {}
    vistos = objeto(antes.get("itens"))
    limite = (agora - timedelta(hours=horas)).isoformat()
    atuais = {}
    for i in itens:
        chave = str(i["id"])
        i = dict(i, nova=chave not in vistos, visto=agora.isoformat(timespec="minutes"),
                 primeira=objeto(vistos.get(chave)).get("primeira") or agora.isoformat(timespec="minutes"))
        atuais[chave] = i
    for chave, i in vistos.items():
        i = objeto(i)
        if chave not in atuais and str(i.get("visto", "")) >= limite:
            atuais[chave] = dict(i, nova=False)
    gravar(caminho, json.dumps({"data": hoje, "itens": atuais}, ensure_ascii=False))
    lista_final = sorted(atuais.values(), key=lambda i: (not i.get("visto", "").startswith(
        agora.isoformat(timespec="minutes")), i.get("pos", 0)))
    for pos, i in enumerate(lista_final):
        i["pos"] = pos
    return lista_final, sum(1 for i in lista_final if i.get("nova"))


def relatorio_ganhos(api, args, pasta=None, horas=6):
    """Comissões dos últimos 30 dias, guardadas por algumas horas. Nunca derruba a rodada."""
    if args.demo:
        return ganhos.ganhos_do_periodo(api, 30, demo=True)
    cache = (pasta / "ganhos.json") if pasta else None
    agora = datetime.now(FUSO)
    if cache and cache.exists():
        try:
            guardado = json.loads(cache.read_text(encoding="utf-8"))
            quando = datetime.fromisoformat(guardado["quando"])
            if agora - quando < timedelta(hours=horas) and isinstance(guardado.get("resumo"), dict):
                return guardado["resumo"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    print("  Lendo suas comissões dos últimos 30 dias...", flush=True)
    resumo = ganhos.ganhos_do_periodo(api, 30, mostrar=print)
    if cache and resumo.get("disponivel"):
        with contextlib.suppress(OSError):
            gravar(cache, json.dumps({"quando": agora.isoformat(), "resumo": resumo}, ensure_ascii=False))
    return resumo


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
    p.add_argument("--auto", action="store_true", help="Modo agendado: sem perguntas, avisa no Windows.")
    p.add_argument("--maior-comissao", action="store_true", help="Shopee: prioriza o que paga mais comissão.")
    p.add_argument("--sem-ganhos", action="store_true", help="Shopee: não consulta o relatório de ganhos.")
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
        if not (app_id and segredo) and args.auto:
            raise Parar("Sem AppID e senha guardados. Abra o QT Radar e faça uma busca para guardá-los.")
        if not (app_id and segredo):
            origem = "digitado"
            print("\nCopie o AppID e a Senha em: painel de afiliados da Shopee > Open API.")
            print("Para colar aqui, clique com o botão direito dentro desta janela.\n")
            app_id = credencial("SHOPEE_APP_ID", "AppID: ", False)
            segredo = credencial("SHOPEE_APP_SECRET", "Senha (aparece como *****): ", True)
        api = Shopee(app_id, segredo)
        rotina.registrar_segredo(segredo)
        api.origem = origem
        if origem == "digitado" and cofre_disponivel() and sys.stdin.isatty():
            r = input("Guardar neste computador para não digitar de novo? (S/n): ").strip().lower()
            api.salvar = not r.startswith("n")
        return api
    if args.auto and not os.environ.get("ML_ACCESS_TOKEN"):
        raise Parar("O modo automático do Mercado Livre precisa de ML_ACCESS_TOKEN no ambiente.")
    token = credencial("ML_ACCESS_TOKEN", "Access token OAuth do Mercado Livre (oculto): ", True)
    rotina.registrar_segredo(token)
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
    resumo_temas = ("nichos Tech e Casa (" + str(len(temas)) + " temas)" if tuple(temas) == SHOPEE_TEMAS
                    else ", ".join(temas))
    print("  Enter) Atualizar as ofertas de hoje: " + resumo_temas)
    print("  1) Mudar os temas e buscar na Shopee")
    print("  2) Buscar no Mercado Livre")
    print("  3) Ver demonstração (dados fictícios)")
    print("  4) Testar a conexão com a Shopee")
    if cofre_disponivel():
        print("  5) Apagar o AppID e a senha salvos")
    print("  6) Agendar buscas automáticas")
    print("  7) Buscar o que paga mais comissão")
    print("  0) Sair\n")
    escolha = input("Escolha e tecle Enter: ").strip()
    if escolha == "0":
        return None
    if escolha == "6":
        agendar_menu()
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
    elif escolha and escolha != "7":
        print("Opção não reconhecida.")
        return None
    print("\nBuscando... pode levar de 1 a 2 minutos.")
    extra = ["--maior-comissao"] if escolha == "7" else []
    return (["--loja", "shopee", "--abrir", "--historico", "--limite", str(LIMITE_PADRAO_NICHOS)] + extra
            + [a for t in temas for a in ("--tema", t)])


def configurar_saida():
    for s in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            s.reconfigure(errors="replace")


def executar(argv, interativo=False):
    args = ler_argumentos(argv)
    log = rotina.log()
    log.info("início: %s", " ".join(a for a in argv if a))
    if args.diagnostico and args.loja == "shopee" and not args.demo:
        diagnostico(criar_api(args))
        print(f"\nRelógio do computador (UTC): {datetime.now(timezone.utc):%H:%M:%S}. "
              "Se estiver errado, acerte a hora do Windows.")
        return
    if args.auto:
        esconder_janela()
        args.abrir, args.intervalo = False, 0
        if args.loja == "shopee" and not args.tema and not args.item:
            args.tema = [texto(t) for t in lista(ler_prefs().get("temas_shopee")) if texto(t)] or None
        with rotina.trava(rotina.pasta_dados()):
            rodada_automatica(args, log)
        return
    api = criar_api(args)
    while True:
        try:
            with rotina.trava(rotina.pasta_dados()):
                painel = rodada(api, args)
            log.info("rodada: %s", {k: v for k, v in args.resumo.items() if k != "diagnostico"})
            if args.abrir:
                webbrowser.open(painel.as_uri())
                args.abrir = False
            if interativo and not args.demo and not args.resumo["total"]:
                oferecer_diagnostico(args)
        except Interromper as e:
            log.warning("rodada interrompida: %s", e)
            print("  " + str(e))
            if not args.intervalo:
                raise Parar("Rodada incompleta.") from None
        if not args.intervalo:
            return
        print(f"  Próxima consulta em {args.intervalo} minutos. Ctrl+C para parar.", flush=True)
        time.sleep(args.intervalo * 60)


def esconder_janela():
    """No modo agendado, a janela preta do console some logo ao abrir (Windows)."""
    if os.name != "nt":
        return
    with contextlib.suppress(Exception):
        import ctypes
        janela = ctypes.windll.kernel32.GetConsoleWindow()
        if janela:
            ctypes.windll.user32.ShowWindow(janela, 0)


def rodada_automatica(args, log):
    """Busca agendada: sem perguntas, avisa no Windows só quando há algo a fazer."""
    try:
        api = criar_api(args)
        painel = rodada(api, args)
    except (Parar, Interromper) as e:
        log.error("busca automática falhou: %s", e)
        rotina.notificar("QT Radar não conseguiu buscar", str(e)[:180])
        raise
    r = args.resumo
    log.info("busca automática: %s", {k: v for k, v in r.items() if k != "diagnostico"})
    if r.get("novas_verificadas"):
        rotina.notificar(f"QT Radar: {r['novas_verificadas']} oferta(s) verificada(s) nova(s)",
                         "Preço caiu de verdade em relação ao histórico. Abra o painel para conferir.",
                         arquivo_para_abrir=painel)
    elif r.get("novas"):
        rotina.log().info("%s ofertas novas sem selo de verificada: sem aviso", r["novas"])


def oferecer_diagnostico(args):
    r = args.resumo
    texto_diag = rotina.texto_diagnostico(VERSAO, r["plataforma"], r["motivos"], r["diagnostico"])
    if rotina.copiar_area_transferencia(texto_diag):
        print("\n  Nada encontrado. O diagnóstico (sem senhas) foi copiado: é só colar no chat de suporte.")


def agendar_menu():
    atuais = rotina.listar_agendamentos()
    if atuais:
        print("Buscas agendadas: " + ", ".join(a.get("horario") or a.get("nome", "?") for a in atuais))
    print("\nHorários separados por vírgula, por exemplo 09:00, 13:00, 19:00.")
    print("Enter usa 09:00, 13:00 e 19:00. Digite R para remover os agendamentos.")
    resposta = input("Horários: ").strip()
    if resposta.lower() == "r":
        print(f"{rotina.desagendar()} agendamento(s) removido(s).")
        return
    horarios = [h.strip() for h in resposta.split(",") if h.strip()] or ["09:00", "13:00", "19:00"]
    exe, extra = rotina.programa_atual()
    # Os temas não vão no comando (limite de tamanho do Agendador): o modo automático lê as preferências.
    criadas = rotina.agendar(exe, horarios, extra + ["--auto", "--loja", "shopee", "--historico",
                                                    "--limite", str(LIMITE_PADRAO_NICHOS)])
    print(f"Pronto: {len(criadas)} atualização(ões) por dia. As ofertas aparecem sozinhas no painel e um "
          "aviso surge no canto da tela quando houver oferta verificada nova. Nada é postado. "
          "O computador precisa estar ligado nesses horários.")


def principal(argv=None):
    configurar_saida()
    argv = sys.argv[1:] if argv is None else argv
    interativo = not argv and sys.stdin is not None and sys.stdin.isatty()
    codigo_saida = 0
    with contextlib.suppress(OSError):  # sem registro em arquivo, o programa segue
        rotina.configurar_log(rotina.pasta_dados())
    try:
        if interativo:
            argv = menu()
        if argv is not None:
            executar(argv, interativo)
    except KeyboardInterrupt:
        print("\nConsulta interrompida.")
    except (Parar, EOFError, OSError, ValueError, csv.Error) as e:
        rotina.log().error("interrompido: %s", e)
        print("Consulta interrompida:", e, file=sys.stderr)
        print("Antes de usar resultados anteriores, confira a data do relatório.", file=sys.stderr)
        codigo_saida = 1
    if interativo:
        with contextlib.suppress(EOFError, KeyboardInterrupt):
            input("\nTecle Enter para fechar.")
    return codigo_saida


if __name__ == "__main__":
    sys.exit(principal())
