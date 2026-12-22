#!/usr/bin/env python3
"""QT Radar 2 | Caçador de ofertas para Shopee e Mercado Livre Brasil.

Dois cliques no QT_Radar.exe abrem um menu. Também aceita linha de comando:

Teste local:   QT_Radar.exe --demo --loja shopee --abrir
Shopee:        QT_Radar.exe --loja shopee --tema "air fryer" --tema "fone bluetooth" --abrir
Mercado Livre: QT_Radar.exe --loja mercadolivre --tema "Smart TV 50 4K" --abrir
Ajuda:         QT_Radar.exe --help

Somente leitura: o robô não posta, não compra e não envia mensagens.
Credenciais são pedidas na hora (entrada oculta) ou lidas de variáveis de
ambiente. A Shopee oferece o cofre local opcional do Windows.
"""
import argparse
import contextlib
import copy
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

import ciclo
import ganhos
import painel_web
import precificacao
import rotina
import verificacao

VERSAO = "2.7.0"
NOTA_VENDEDOR = Decimal("4.0")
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
LIMITE_PADRAO_NICHOS = 20
PAGINAS_PADRAO = 2
TEMPO_POR_TEMA = 60  # segundos; passado disso, o tema para de pedir páginas
SNAPSHOT_ARQUIVO = "snapshot_shopee.json"
CICLO_ARQUIVO = "ciclo.json"
HISTORICO_ARQUIVO = "minimas.json"
TEMAS_RECENTES = 6   # dos temas que ele buscou, quantos entram no radar automático
EM_ALTA = "Em alta na Shopee"  # só o nome da parada: nunca vai como palavra de busca nem como tema
EM_ALTA_LIGADA = True          # {"em_alta": false} em preferencias.json também desliga
LIMITE_EM_ALTA = 50            # máximo que a API aceita nesta lista
ESPERA_AUTO = 30     # segundos que a busca agendada espera a janela soltar a trava
LOTES_COM_ERRO = 3   # lotes de lojas seguidos sem resposta até desistir dos demais
# Campos confirmados em clientes públicos da Open API de afiliados (Brasil).
SHOPEE_CAMPOS_BASE = ("itemId productName priceMin priceMax priceDiscountRate "
                      "sales ratingStar shopName offerLink productLink imageUrl")
SHOPEE_CAMPOS_LOJA = SHOPEE_CAMPOS_BASE + " shopType shopId"
SHOPEE_CAMPOS = SHOPEE_CAMPOS_LOJA + " commissionRate commission"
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


class ErroArquivo(Parar):
    """Arquivo que não pôde ser lido agora. Nada foi movido nem alterado."""


class Interromper(Exception):
    """Para esta rodada, mas mantém o que já foi coletado."""


class LimiteAtingido(Interromper):
    """A Shopee pediu para reduzir o ritmo (10030 ou HTTP 429)."""

    def __init__(self, mensagem, codigo="10030", espera=None):
        super().__init__(mensagem)
        self.codigo, self.espera = codigo, espera


class TetoDaVisita(Interromper):
    """A visita gastou o que ainda cabia no teto por hora do radar automático."""
    codigo = "orcamento"


class SemDados(Exception):
    """Uma consulta individual não está disponível; o item é pulado."""


class SemResultados(SemDados):
    """A Shopee respondeu, e não há produto para esta busca."""


class RespostaSemLista(SemDados):
    """A Shopee respondeu sem erro, mas sem a lista de produtos."""


class PaginaRecusada(SemDados):
    """Só uma página adicional falhou. A primeira página do tema continua valendo."""


class Cancelada(Exception):
    """Cancelamento cooperativo antes de iniciar outra consulta."""


def progresso(args, mensagem):
    if observador := getattr(args, "progresso", None):
        observador(mensagem)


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
        for espera in (0.05, 0.1, 0.2, 0.4, None):
            try:
                tmp.replace(caminho)
                break
            except PermissionError:  # no Windows, alguém está lendo o arquivo neste instante
                if espera is None:
                    raise
                time.sleep(espera)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def ler_json(caminho, tentativas=3):
    """Conteúdo de um arquivo JSON. Erro passageiro de leitura tenta de novo antes de subir.

    No Windows, ler enquanto o arquivo é trocado pode falhar por um instante. Isso (OSError)
    não é arquivo corrompido (ValueError), e quem chama precisa saber a diferença.
    """
    for tentativa in range(1, tentativas + 1):
        try:
            return json.loads(caminho.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except OSError:
            if tentativa == tentativas:
                raise
            time.sleep(0.05 * tentativa)


# ------------------------------------------------------------------ rede

class Cliente:
    """Requisições com pausa mínima, repetição em falhas temporárias e 429 com espera."""
    pausa = 0.4

    def __init__(self):
        try:
            self.http = build_opener(SemRedirecionar())
        except FileNotFoundError:
            raise Parar(
                "Falta um arquivo local para iniciar a conexão HTTPS. "
                "Confira a instalação do QT Radar com --teste-local. "
                "As credenciais ainda não foram enviadas."
            ) from None
        self.proxima = 0
        self.falhas_seguidas = 0
        self.cancelamento = None
        self.informar = None
        self.requisicoes = 0   # tudo o que saiu para a rede, com ou sem resposta
        self.teto = None       # valor de requisicoes que não pode ser ultrapassado
        self.insistir = True   # no radar automático, melhor voltar depois do que insistir

    def esperar(self, segundos):
        if self.cancelamento is None:
            time.sleep(segundos)
        elif self.cancelamento.wait(segundos):
            raise Cancelada()

    def _abrir(self, req, ao_401):
        ultima = 3 if self.insistir else 1
        for tentativa in range(ultima + 1):
            self.esperar(max(0, self.proxima - time.monotonic()))
            if self.teto is not None and self.requisicoes >= self.teto:
                raise TetoDaVisita("O radar chegou ao máximo de consultas por hora e continua sozinho depois.")
            self.proxima = time.monotonic() + self.pausa
            self.requisicoes += 1
            try:
                with self.http.open(req, timeout=20) as f:
                    corpo = f.read()
                self.falhas_seguidas = 0
                return corpo
            except err.HTTPError as ex:
                if ex.code == 401:
                    raise Parar(ao_401) from None
                if ex.code == 429:
                    self.limite(tentativa, ex.headers.get("Retry-After") if ex.headers else None, "HTTP 429")
                    continue
                if ex.code not in (500, 502, 503, 504):
                    raise SemDados("HTTP " + str(ex.code)) from None
            except (err.URLError, TimeoutError, ConnectionError, OSError):
                pass
            if tentativa < ultima:
                self.esperar(2 ** tentativa)
        self.falhas_seguidas += 1
        if self.falhas_seguidas >= 3:
            raise Interromper("Sem conexão estável. Verifique a internet e tente depois.")
        raise SemDados("falha de conexão")

    def limite(self, tentativa, espera=None, codigo="10030"):
        pedido = int(espera) if re.fullmatch(r"[0-9]{1,9}", str(espera or "").strip()) else None
        if tentativa >= 3 or not self.insistir:
            raise LimiteAtingido("Limite de consultas atingido. Aumente o intervalo e tente depois.",
                                 codigo, pedido)
        segundos = 15 * (tentativa + 1) if pedido is None else pedido
        segundos = min(max(segundos, 5), 120)
        print(f"  Limite de consultas. Aguardando {segundos} s...", flush=True)
        if self.informar:
            self.informar(f"Limite temporário de consultas. Nova tentativa em {segundos} s.")
        self.esperar(segundos)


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


class TemaIndisponivel(Interromper):
    """Foram esgotadas as tentativas para uma consulta específica."""


class AcessoRecusado(Interromper):
    """A Shopee recusou o acesso (10020, 10035...). Para a rodada; o parcial é salvo."""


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
            if not erros:
                data = objeto(objeto(dados).get("data"))
                if not data or not any(v is not None for v in data.values()) or objeto(dados).get("errors"):
                    raise RespostaSemLista("resposta sem dados válidos da Shopee")
                if self.salvar:
                    self.guardar()
                return data
            msg = texto(primeiro.get("message"))[:160]
            if cod == "10030" or "rate limit" in msg.lower():
                self.limite(tentativa)
                continue
            if cod in SHOPEE_ACESSO:
                # Interrompe a rodada, mas o que já foi coletado é salvo como parcial.
                dica = (" Se você redefiniu a senha, use a opção 5 do menu para apagar a antiga."
                        if self.origem == "salvo" else "")
                raise AcessoRecusado(f"A Shopee recusou o acesso (código {cod}). Confira AppID e senha "
                                     "e o relógio do computador." + dica)
            if cod == "10000" and tentativa < (1 if self.informar or not self.insistir else 2):
                if self.informar:
                    self.informar("A Shopee respondeu com o código 10000. Tentando novamente…")
                self.esperar((3, 8)[tentativa])
                continue
            if cod == "10000":
                raise ErroInterno("erro interno da Shopee (10000)")
            if cod in ("10010", "11001") or "cannot query field" in msg.lower():
                raise ErroCampos(f"consulta recusada ({cod or 'sem código'}), revise os campos")
            raise SemDados(f"Shopee {cod if cod.isdigit() else 'erro de consulta'}")
        raise LimiteAtingido("Limite de consultas da Shopee. Tente mais tarde.")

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
                        preco=cent, afiliado=False, loja_id=sid, tipo_loja=1 if oficial else None)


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
    for posicao, iid in enumerate(ids, 1):
        progresso(args, f"Mercado Livre  ·  conferindo anúncio {posicao} de {len(ids)}")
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
    ordem = "comissao" if args.maior_comissao else args.ordem
    com_ordem = f"{k},sortType:{ORDENS[ordem]},page:1,limit:{args.limite}"
    sem_ordem = f"{k},page:1,limit:{args.limite}"
    # Se só a comissão falhar, ainda queremos saber o tipo de loja. Sem o
    # campo na resposta, a avaliação nunca presume que a loja seja oficial.
    opcoes = [(com_ordem, SHOPEE_CAMPOS), (com_ordem, SHOPEE_CAMPOS_LOJA),
              (sem_ordem, SHOPEE_CAMPOS_BASE + " shopType"),
              (f"{k},limit:{min(args.limite, 10)}", SHOPEE_CAMPOS_BASE)]
    if args.maior_comissao:
        detalhada = ganhos.variantes_maior_comissao(tema, args.limite, SHOPEE_CAMPOS_LOJA)
        opcoes.insert(0, detalhada[0])
    return opcoes


def _reduzida(filtro):
    """Mesma busca por palavra, com até 5 itens, sem ordenação e com os campos da loja."""
    termo, fim = json.JSONDecoder().raw_decode(filtro[len("keyword:"):])
    limite = re.search(r"limit:(\d+)$", filtro[len("keyword:") + fim:])
    qtd = min(5, int(limite[1])) if limite else 5
    return f"keyword:{json.dumps(termo)},page:1,limit:{qtd}", SHOPEE_CAMPOS_LOJA


def shopee_nodes(api, opcoes, estado, prazo=None):
    """Tenta as formas da busca, da mais completa à mais simples.

    O estado é da rodada inteira e guarda só o que se aprendeu:
    - sem_ordem: uma forma com ordenação deu 10000. As próximas formas com ordenação são puladas.
    - recusados: campos que a Shopee recusou (10010 e outros). Essas formas não se repetem.
    - compacta: uma forma reduzida funcionou depois de 10000 (aviso para quem usa o resultado).
    - variante e forma: a forma que funcionou nesta chamada, para a paginação do mesmo tema.
    Cada tema começa pela primeira forma que a rodada ainda não descartou. Assim, uma falha
    passageira não rebaixa os temas seguintes. Dois 10000 no mesmo tema encerram o tema.
    Depois do prazo, não começa nova forma.
    """
    ultimo, internos, tentou = None, 0, False
    for i, (filtro, campos) in enumerate(opcoes):
        ordenada = ",sortType:" in filtro
        if ordenada and estado.get("sem_ordem"):
            continue
        if prazo is not None and tentou and time.monotonic() >= prazo:
            raise SemDados("tempo esgotado neste tema")
        # Depois de 10000, reduzir a página e retirar a ordenação. Manter o sinal
        # de loja e nunca misturar consultas por ID com palavras.
        reduzida = internos > 0 and filtro.startswith("keyword:")
        if reduzida:
            filtro, campos = _reduzida(filtro)
            ordenada = False  # a forma reduzida não tem ordenação: não desliga nada se falhar
        if campos in estado.get("recusados", ()):
            continue
        tentou = True
        try:
            dados = api(shopee_query(filtro, campos))
        except ErroCampos as e:
            ultimo = e
            if isinstance(e, ErroInterno):
                internos += 1
                if ordenada:
                    estado["sem_ordem"] = True
                if internos >= 2:
                    break
            else:
                estado.setdefault("recusados", set()).add(campos)
            if i + 1 < len(opcoes):
                print("  Consulta sem sucesso. Tentando uma forma mais simples...", flush=True)
            continue
        nodes = objeto(objeto(dados).get("productOfferV2")).get("nodes")
        if not isinstance(nodes, list):
            raise RespostaSemLista("resposta de produtos inválida")
        if reduzida:
            estado["compacta"] = True
            if isinstance(api, Cliente) and api.informar:
                api.informar("Consulta reduzida  ·  até 5 itens por tema, sem ordenação")
        estado["variante"] = i
        estado["forma"] = (filtro, campos)
        return [objeto(n) for n in nodes]
    if isinstance(ultimo, ErroInterno):
        raise TemaIndisponivel("Erro 10000 persistente na Shopee. Esse erro não confirma a autenticação. "
                          "Confira o diagnóstico e se o aplicativo está ativo na Open API.")
    raise ultimo or SemDados("consulta recusada")


def _listagem(filtro):
    """Nome curto da listagem consultada (ordem e página), para saber se ela já foi lida antes."""
    m = re.search(r"(?:,sortType:(\d+))?(?:,page:(\d+))?,limit:\d+$", filtro)
    return f"{m[1] or 'livre'}:{m[2] or 1}" if m else "item"


def _pagina_extra(api, filtro, campos, isolada=False):
    """isolada: uma recusa de acesso nesta página também não vai além dela."""
    try:
        return shopee_nodes(api, [(filtro, campos)], {})
    except TemaIndisponivel:
        raise PaginaRecusada("página seguinte recusada (erro 10000)") from None
    except (AcessoRecusado, Parar) as e:
        if not isolada:
            raise
        raise PaginaRecusada(str(e)) from None
    except SemDados as e:
        raise PaginaRecusada(str(e)) from None


def _paginas_shopee(api, opcoes, estado, paginas, limite, prazo=None, complemento=None):
    """(listagem, produtos) da página 1, pela melhor forma que funcionar, e das demais.

    As demais mantêm filtros e ordem. Com complemento (radar automático), a segunda página é a
    primeira de outra ordem ou, na parada "em alta", a de número indicado. Um erro numa página seguinte encerra só a paginação do tema: as
    páginas já recebidas continuam válidas e os outros temas seguem.
    """
    nodes = shopee_nodes(api, opcoes, estado, prazo)
    if not nodes:
        raise SemResultados("busca sem resultados")
    filtro, campos = estado["forma"]
    yield _listagem(filtro), nodes
    prefixo, separador, tamanho = filtro.rpartition(",page:1,limit:")
    if not separador or tamanho != str(limite):
        return  # consulta por item ou alternativa sem paginação
    vistos = {numero(n.get("itemId")) for n in nodes} - {""}
    for pagina in range(2, min(paginas, 5) + 1):
        if len(nodes) < limite or not vistos:
            return
        if prazo is not None and time.monotonic() >= prazo:
            raise PaginaRecusada("tempo esgotado neste tema")
        proximo = f"{prefixo},page:{pagina},limit:{limite}"
        if complemento in ORDENS and complemento != "vendidos" and ",sortType:" in prefixo:
            outra = re.sub(r",sortType:\d+$", f",sortType:{ORDENS[complemento]}", prefixo)
            proximo = f"{outra},page:1,limit:{limite}"
        em_alta = type(complemento) is int
        if em_alta:
            proximo = f"{prefixo},page:{complemento},limit:{limite}"
        nodes = _pagina_extra(api, proximo, campos, em_alta)
        if not nodes:
            return
        novos = {numero(n.get("itemId")) for n in nodes} - vistos - {""}
        # Ainda conferimos os preços da página repetida antes de encerrar.
        yield _listagem(proximo), nodes
        if not novos:
            return
        vistos.update(novos)


def _id_loja_shopee(n, iid):
    """Identificação auxiliar, nunca usada como prova de reputação."""
    if sid := numero(n.get("shopId")):
        return sid
    link = link_shopee(n.get("productLink"))
    if not link:
        return ""
    url = urlsplit(link)
    if url.hostname not in ("shopee.com.br", "www.shopee.com.br"):
        return ""
    padrao = r"(?:/product/([1-9][0-9]{0,19})/|/[^/]+-i\.([1-9][0-9]{0,19})\.)" + iid + "/?"
    m = re.fullmatch(padrao, url.path)
    return (m[1] or m[2]) if m else ""


def comissao_pct(v):
    """Aceita fração (0.08) ou percentual (8) e devolve percentual. Formato não documentado."""
    n = decimal(v)
    if n is None or not 0 <= n <= 100:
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
    if teto is not None and teto < preco:
        raise SemDados("faixa de preço incoerente")
    if preco < args.piso:
        raise SemDados("abaixo do piso")
    # productOfferV2 informa a nota do item. A loja é avaliada após a coleta.
    nota = decimal(n.get("ratingStar"))
    if nota is not None and not 0 <= nota <= 5:
        raise SemDados("nota do produto inválida")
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
    x.update(teto=teto, tipo_loja=n.get("shopType"), loja_id=_id_loja_shopee(n, iid),
             variantes=teto != preco,
             desconto=desconto if desconto is not None and 0 < desconto < 100 else None,
             comissao=pct, ganho=ganho, vendas=vendas, nota=nota or None, origem="shopee")
    return x


def coletar_shopee(api, args, motivos, cache, produtos):
    """Coleta os itens e temas pedidos. Além dos produtos, anota no cache, para a fusão no snapshot:

    - temas_ok: temas cuja página 1 veio (mesmo vazia); temas_incompletos: destes, os que
      perderam alguma página seguinte; falhas: [(tema, erro)] dos que não vieram.
    - listas: {tema: listagens lidas}; recebidos: {listagem: produtos}, da última busca;
      reprovados: ids que voltaram e não passaram nos filtros.
    Na parada "em alta" (args.em_alta) não há palavra: o tema é "".
    """
    estado = cache.setdefault("shopee", {})
    temas_ok, incompletos = cache.setdefault("temas_ok", set()), cache.setdefault("temas_incompletos", set())
    falhas, listas = cache.setdefault("falhas", []), cache.setdefault("listas", {})
    reprovados, recebidos = cache.setdefault("reprovados", set()), cache.setdefault("recebidos", {})
    loja = numero(getattr(args, "loja_do_item", ""))
    buscas = [(i, None, [(f"itemId:{i}" + (f",shopId:{loja}" if loja else ""), campos)
                         for campos in (SHOPEE_CAMPOS, SHOPEE_CAMPOS_LOJA, SHOPEE_CAMPOS_BASE)])
              for i in dict.fromkeys(args.item or [])]
    temas = args.tema or ([] if buscas else list(SHOPEE_TEMAS))
    unicos = {}
    for tema in temas:
        normal = " ".join(tema.split())
        if normal:
            unicos.setdefault(normal.casefold(), normal)
    buscas.extend((None, tema, variantes_busca(tema, args)) for tema in unicos.values())
    if getattr(args, "em_alta", False):
        buscas = [(None, "", [(f"listType:2,page:1,limit:{args.limite}", SHOPEE_CAMPOS)])]
    vistos, conflitos = {}, set()
    falhas_seguidas = 0
    for etapa, (item, tema, opcoes) in enumerate(buscas, 1):
        rotulo = f"item {item}" if item else texto(tema) or "em alta"
        progresso(args, f"Buscando {rotulo}  ·  {etapa} de {len(buscas)}")
        paginas = 1 if item else getattr(args, "paginas", 1)
        prazo = time.monotonic() + TEMPO_POR_TEMA
        try:
            lotes = _paginas_shopee(api, opcoes, {} if item else estado, paginas, args.limite, prazo,
                                    getattr(args, "complemento", None))
            for pagina, (listagem, nodes) in enumerate(lotes, 1):
                progresso(args, f"{rotulo}  ·  página {pagina}  ·  {len(nodes)} produtos recebidos")
                print(f"  {rotulo}, página {pagina}: {len(nodes)} produtos", flush=True)
                for n in nodes:
                    try:
                        x = shopee_avaliar(n, args)
                    except SemDados as e:
                        motivos["produtos / " + str(e)] += 1
                        reprovados.add(numero(n.get("itemId")))
                        continue
                    iid = x["id"]
                    if item and item != iid:
                        motivos["produtos / item diferente do solicitado"] += 1
                        continue
                    if iid in conflitos:
                        continue
                    anterior = vistos.get(iid)
                    if anterior:
                        # Mudou de preço ou vendedor durante a mesma coleta.
                        # Não selecionar o valor mais baixo por conveniência.
                        if (x["preco"] != anterior["preco"] or x["teto"] != anterior["teto"]
                                or (x["loja_id"] and anterior["loja_id"] and x["loja_id"] != anterior["loja_id"])):
                            conflitos.add(iid)
                            produtos.remove(anterior)
                            motivos["produtos / preço ou vendedor divergente na rodada"] += 1
                        elif tema not in anterior["temas"]:
                            # Mesmo item em outro tema: vale pelo tema que o nome confirma.
                            anterior["temas"].append(tema)
                        continue
                    x["tema"] = tema
                    x["temas"] = [tema]
                    x["listagem"] = listagem
                    vistos[iid] = x
                    produtos.append(x)
                listas.setdefault(tema or "", set()).add(listagem)
                recebidos[listagem] = len(nodes)
            falhas_seguidas = 0
            temas_ok.add(tema or "")
        except TemaIndisponivel as e:
            falhas_seguidas += 1
            falhas.append((tema or "", e))
            # Com ou sem janela, pula o tema. Para após 2 falhas seguidas, ou no último tema se
            # nada foi coletado: com produtos na mão, a rodada termina como parcial.
            if falhas_seguidas >= 2 or (etapa == len(buscas) and not produtos):
                raise
            cache["tema_indisponivel"] = True
            motivos[f"busca / Shopee 10000 em {rotulo}"] += 1
            progresso(args, "Um tema falhou. Continuando a busca pelo próximo produto…")
        except SemDados as e:
            falhas_seguidas = 0
            motivos["busca / " + str(e)] += 1
            if isinstance(e, (SemResultados, PaginaRecusada)):
                temas_ok.add(tema or "")
            else:
                falhas.append((tema or "", e))
            if isinstance(e, PaginaRecusada):
                incompletos.add(tema or "")
        finally:
            reprovados.update(conflitos)


def _consultar_lojas(api, ids, incluir_tipo):
    """Valida a identidade de cada resposta, mesmo quando o servidor reordena o lote."""
    campos = "shopId ratingStar" + (" shopType" if incluir_tipo else "")
    consultas = []
    for i, sid in enumerate(ids):
        if not numero(sid):
            raise ValueError("Identificador da loja inválido.")
        alias = f"loja{i}:" if len(ids) > 1 else ""
        consultas.append(f"{alias}shopOfferV2(shopId:{sid},page:1,limit:1){{nodes{{{campos}}}}}")
    dados = objeto(api("{" + " ".join(consultas) + "}"))
    resultado = {}
    for i, sid in enumerate(ids):
        chave = f"loja{i}" if len(ids) > 1 else "shopOfferV2"
        nodes = lista(objeto(dados.get(chave)).get("nodes"))
        if len(nodes) == 1 and numero(objeto(nodes[0]).get("shopId")) == sid:
            resultado[sid] = nodes[0]
    return resultado


def _dados_vendedores(api, ids, args, lojas):
    """Um cadastro por loja e por rodada. Não reaproveita uma nota de outra busca.

    Preenche lojas e devolve o primeiro erro de lote, ou None. Um lote sem resposta fica
    pendente e não cancela os seguintes; vários seguidos encerram a consulta.
    """
    inicio, tamanho, incluir_tipo = 0, 8, True
    erro, seguidos = None, 0
    while inicio < len(ids) and seguidos < LOTES_COM_ERRO:
        lote = ids[inicio:inicio + tamanho]
        progresso(args, f"Conferindo vendedores  ·  {inicio + len(lote)} de {len(ids)}")
        try:
            lojas.update(_consultar_lojas(api, lote, incluir_tipo))
            seguidos = 0
        except SemDados as e:
            if isinstance(e, ErroCampos) and not isinstance(e, ErroInterno):
                # Algumas contas só permitem a consulta simples ou menos campos.
                if len(lote) > 1:
                    tamanho = 1
                    continue
                if incluir_tipo:
                    incluir_tipo = False
                    continue
                return e
            erro, seguidos = erro or e, seguidos + 1
        inicio += len(lote)
    return erro


def filtrar_vendedores(api, args, produtos, motivos, reprovados=None):
    """A nota do item não substitui a da loja. Pendências não liberam cópia.

    Devolve o erro que deixou lojas sem resposta, ou None. reprovados recebe os ids retirados.
    """
    ids = list(dict.fromkeys(x["loja_id"] for x in produtos if x.get("loja_id")
                            and selo_loja(x.get("tipo_loja")) != "Oficial"))
    lojas, erro = {}, None
    if api is not None:
        try:
            erro = _dados_vendedores(api, ids, args, lojas)
        except Interromper as e:
            erro = e
        if erro is not None:
            motivos["lojas / consulta de vendedores incompleta"] += 1
    manter = []
    for x in produtos:
        loja = lojas.get(x.get("loja_id"), {})
        if selo_loja(loja.get("shopType")) == "Oficial":
            x["tipo_loja"] = loja["shopType"]
        oficial = selo_loja(x.get("tipo_loja")) == "Oficial"
        nota = decimal(loja.get("ratingStar")) if not oficial else None
        x["nota_vendedor"] = nota if nota is not None and 0 < nota <= 5 else None
        if oficial:
            x["vendedor_txt"] = "Oficial · nota dispensada"
        elif x["nota_vendedor"] is None:
            x["vendedor_txt"] = "Nota do vendedor pendente"
            motivos["lojas / itens sem nota confirmada do vendedor"] += 1
        elif nota < args.nota:
            motivos["produtos / nota do vendedor abaixo do mínimo"] += 1
            if reprovados is not None:
                reprovados.add(x["id"])
            continue
        else:
            valor_txt = f"{nota:.2f}".removesuffix("0").replace(".", ",")
            x["vendedor_txt"] = f"Vendedor {valor_txt} ★"
        x["vendedor_aprovado"] = oficial or x["nota_vendedor"] is not None
        manter.append(x)
    produtos[:] = manter
    return erro


def _vendedores_apos(api, erro):
    """A API para consultar as lojas depois da coleta, ou None para não insistir.

    Um tema com 10000 não impede: as lojas dos outros temas ainda podem responder. Recusa de
    acesso, limite e falta de conexão impedem.
    """
    return api if erro is None or isinstance(erro, TemaIndisponivel) else None


def shopee_simular(query):
    """Respostas fictícias da Open API, sem rede."""
    if "shopOfferV2" in query:
        return {"shopOfferV2": {"nodes": [{"shopId": 556, "ratingStar": "3.9", "shopType": [2]}]}}
    base = {"shopName": "Loja de demonstração", "ratingStar": "4.8", "sales": 1200,
            "priceDiscountRate": 0, "commissionRate": "0.08", "shopType": [1], "shopId": 555}
    nodes = [
        # Desconto anunciado compatível com a queda real do histórico (≈15%). Com 35%
        # anunciados, a regra do desconto descolado impediria o selo, como deve ser.
        dict(base, itemId=9001, productName="Air fryer fictícia 4 L", priceMin="219.90",
             priceMax="219.90", priceDiscountRate=15, commissionRate="0.1",
             offerLink="https://s.shopee.com.br/demo1"),
        dict(base, itemId=9002, productName="Fone Bluetooth fictício", priceMin="89.90",
             priceMax="99.90", offerLink="https://s.shopee.com.br/demo2"),
        dict(base, itemId=9003, productName="Smartwatch fictício", priceMin="159.00",
             priceMax="159.00", priceDiscountRate=40, offerLink="https://s.shopee.com.br/demo3"),
        dict(base, itemId=9004, productName="Excluído: nota baixa", priceMin="120.00",
             priceMax="120.00", shopId=556, shopType=[2], offerLink="https://s.shopee.com.br/demo4"),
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
    """Mínimas diárias dos últimos 30 dias.

    Só JSON inválido vai para a reserva. Um arquivo que não abriu agora (em troca, antivírus)
    está inteiro: movê-lo custaria todos os dias já contados para o selo.
    """
    try:
        original = ler_json(caminho)
        if not isinstance(original, dict):
            raise ValueError("formato inesperado")
    except FileNotFoundError:
        return {}
    except OSError:
        raise ErroArquivo(f"Não foi possível ler {caminho.name} agora. O histórico não foi alterado. "
                          "Tente de novo em instantes.") from None
    except ValueError as e:
        reserva = caminho.with_name(f"minimas.corrompido-{datetime.now(FUSO):%Y%m%d-%H%M%S}.json")
        try:
            caminho.replace(reserva)
            print(f"  Aviso: histórico ilegível ({texto(e)[:60]}). Guardado em {reserva.name}; "
                  "recomeçando do zero.")
        except OSError:
            raise ErroArquivo(f"Histórico ilegível e não foi possível movê-lo: {caminho}") from None
        return {}
    return _dias_validos(original, hoje)


def _dias_validos(original, hoje):
    corte, fim = (hoje - timedelta(days=30)).isoformat(), hoje.isoformat()
    dados = {}
    for chave, dias in original.items():
        destino = dados.setdefault(chave_v1(str(chave)), {})
        for d, v in objeto(dias).items():
            if corte <= str(d) <= fim and type(v) is int and v > 0:
                destino[d] = min(v, destino.get(d, v))
    return {k: v for k, v in dados.items() if v}


def caminho_copia_historico():
    c = caminho_cofre()
    return c.with_name("minimas_shopee.json") if c else None


def _historicos_vizinhos(pasta):
    """minimas.json das outras pastas do programa (QT_Radar_2.4, QT_Radar_2.5...), ao lado desta."""
    resultados = pasta.resolve().parent
    if resultados.name != "Resultados_QT":
        return []
    achados = resultados.parent.parent.glob(f"QT_Radar*/Resultados_QT/Shopee/{HISTORICO_ARQUIVO}")
    return sorted(a for a in achados if a.parent != pasta.resolve())


def _juntar_minimas(hist, outro):
    for item, dias in outro.items():
        destino = hist.setdefault(item, {})
        for d, v in dias.items():
            destino[d] = min(v, destino.get(d, v))


def ler_historico_shopee(pasta, hoje):
    """(histórico, a cópia pode ser regravada?). Junta o da pasta com a cópia do perfil do Windows.

    O histórico mora ao lado do .exe. Sem a cópia, abrir o programa em outra pasta zeraria os
    7 dias do selo. Na primeira vez, sem nenhum dos dois, aproveita o das pastas vizinhas.
    """
    local, copia = pasta / HISTORICO_ARQUIVO, caminho_copia_historico()
    primeira_vez = not local.exists() and not (copia and copia.exists())
    hist, copiar = ler_historico(local, hoje), copia is not None
    if copia:
        try:
            _juntar_minimas(hist, ler_historico(copia, hoje))
        except Parar:
            copiar = False  # não se troca por uma versão que pode ter menos dias
            rotina.log().warning("cópia do histórico não pôde ser lida agora")
    if primeira_vez:
        with contextlib.suppress(OSError):
            for vizinho in _historicos_vizinhos(pasta):
                with contextlib.suppress(OSError, ValueError):
                    _juntar_minimas(hist, _dias_validos(objeto(ler_json(vizinho)), hoje))
    return hist, copiar


def gravar_historico_shopee(pasta, hist, copiar):
    conteudo = json.dumps(hist, ensure_ascii=False)
    gravar(pasta / HISTORICO_ARQUIVO, conteudo)
    if copiar and (copia := caminho_copia_historico()):
        try:
            copia.parent.mkdir(parents=True, exist_ok=True)
            gravar(copia, conteudo)
        except OSError as e:
            rotina.log().warning("cópia do histórico não foi gravada: %s", type(e).__name__)


# ------------------------------------------------------------------ saídas

def triagem(x, args):
    q = x["queda"]
    if q is not None and q >= args.queda and (x.get("confianca") or {}).get("nivel") == "verificada":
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
        "ref": x["chave"], "loja_id": x.get("loja_id", ""), "afiliado": bool(x.get("afiliado")),
        "origem_manual": bool(x.get("origem_manual")), "manual_em": x.get("manual_em"),
        "base": x["base"], "selo_loja": selo_loja(x.get("tipo_loja")),
        "vendedor_aprovado": x.get("vendedor_aprovado"), "vendedor_txt": x.get("vendedor_txt", ""),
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

def selo_loja(v):
    tipos = {str(t) for t in v} if isinstance(v, (list, tuple)) else {str(v)}
    return next((s for t, s in (("1", "Oficial"), ("4", "Preferida+"), ("2", "Preferida"))
                 if t in tipos), "")


def preparar_historico(x, hist, hoje, shopee):
    """Não misture a opção mais barata de um anúncio com o preço de um item único."""
    if shopee:
        if x.get("variantes") or x.get("teto") != x.get("preco"):
            x["hist"] = {}
            return
        loja = x.get("loja_id") or hashlib.sha256(str(x.get("loja")).encode()).hexdigest()[:16]
        x["chave"] = f"shopee24:{loja}:{x['id']}"
    dias = hist.setdefault(x["chave"], {})
    comparar(x, dias, hoje)
    x["hist"] = dict(dias)


NIVEL_ORDEM = {"verificada": 0, "provavel": 1, "suspeita": 2}


def chave_ranking(x, args):
    """Ordem da lista: queda histórica verificada no topo; depois confiança, nota, vendas e comissão.

    Só sobe para o topo quem é Priorizar (selo verificada e queda mínima). Os cortes de
    verificacao.py continuam valendo; nada aqui relaxa um deles.
    """
    prioritaria = triagem(x, args) == "Priorizar"
    return (
        not prioritaria,
        -(x["queda"] or 0) if prioritaria else 0,  # dentro do topo, a queda vem antes da pontuação
        NIVEL_ORDEM.get(x["confianca"]["nivel"], 1),
        -x["confianca"]["pontos"],
        not x.get("nova"),  # só desempata: mesmo nível e mesma pontuação
        -(x["nota"] or 0),
        -(x["vendas"] or 0),
        -(x["comissao"] or 0),
        -(x["queda"] or 0),
        x["preco"],
    )


def _tema_da_oferta(x):
    """Primeiro tema que a oferta encontrou e cujo nome ela confirma; senão, o primeiro."""
    temas = [t for t in x.get("temas") or [] if t] or [x.get("tema")]
    return next((t for t in temas if verificacao.tema_confere(x.get("nome"), t)), x.get("tema"))


def avaliar_ofertas(produtos, hist, hoje, args, shopee, usar_hist):
    """Histórico, confiança e ordem final. Altera a lista e o histórico no lugar.

    Usado pela rodada e pelo modo contínuo, para que os dois critérios não divirjam.
    """
    demo_base = {"MLB300": 33900, "MLB301": 29900, "9001": 25990, "9002": 9290}
    for x in produtos:
        if args.demo:
            base = demo_base.get(x["id"])
            dias = {(hoje - timedelta(days=i)).isoformat(): base for i in range(1, 8)} if base else {}
            comparar(x, dias, hoje)
            x["hist"] = dict(dias)
        elif usar_hist:
            preparar_historico(x, hist, hoje, shopee)
    for x in produtos:
        # Na demonstração o tema é fictício ("Teste"): não vale checar se o nome fala do tema.
        resultado = verificar(x, x.get("hist") or {}, hoje, None if args.demo else _tema_da_oferta(x))
        if shopee and not x.get("vendedor_aprovado") and resultado["nivel"] != "suspeita":
            resultado = {"nivel": "provavel", "pontos": 0,
                         "motivos": ["Nota do vendedor pendente. Cópia bloqueada.", *resultado["motivos"]]}
        x["confianca"] = resultado
    produtos.sort(key=lambda x: chave_ranking(x, args))
    return produtos


def rodada(api, args):
    """Uma busca completa. O que ela gastar entra na conta do radar, mesmo que pare no meio."""
    antes, cancelada = _requisicoes(api), False
    try:
        return _rodada(api, args)
    except Cancelada:
        cancelada = True
        raise
    finally:
        if args.loja == "shopee" and not args.demo:
            _somar_gasto(args.saida.resolve() / "Shopee", _requisicoes(api) - antes, gravando=not cancelada)


def _rodada(api, args):
    agora = datetime.now(FUSO)
    hoje, hora = agora.date(), agora.strftime("%d/%m/%Y às %H:%M")
    shopee = args.loja == "shopee"
    plataforma = "Shopee" if shopee else "Mercado Livre"
    print(f"\nQT Radar {VERSAO} | {hora} | {plataforma}{' | TESTE' if args.demo else ''}")
    canal = "MercadoLivreManual" if args.lista_ml else ("Shopee" if shopee else "MercadoLivre")
    pasta = args.saida.resolve() / ("Demonstracao" if args.demo else "") / canal
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / HISTORICO_ARQUIVO
    usar_hist = args.historico and not args.demo
    hist, copiar = {}, False
    if usar_hist:
        hist, copiar = ler_historico_shopee(pasta, hoje) if shopee else (ler_historico(caminho, hoje), False)
    motivos, cache, produtos, parcial = Counter(), {}, [], False
    erro = erro_lojas = None
    try:
        if args.lista_ml:
            from entrada_manual import ler_ml
            for item in ler_ml(args.lista_ml):
                item["nome"] += " · " + item["variante"]
                produtos.append(novo_produto(**item))
        else:
            (coletar_shopee if shopee else coletar_ml)(api, args, motivos, cache, produtos)
    except Interromper as e:
        parcial, erro = True, e
        motivos["interrompido / " + str(e)] += 1
        print("  " + str(e))
    if shopee and produtos:
        erro_lojas = filtrar_vendedores(_vendedores_apos(api, erro), args, produtos, motivos,
                                        cache["reprovados"])
        parcial = parcial or erro_lojas is not None
    parcial = parcial or bool(cache.get("tema_indisponivel"))
    diag = []
    if shopee and not args.demo and not produtos and callable(api) and not isinstance(
            erro, LimiteAtingido) and not motivos.get("produtos / nota do vendedor abaixo do mínimo"):
        progresso(args, "Verificando a conexão com a Shopee…")
        print("  Nada encontrado. Testando a conexão por partes...", flush=True)
        diag = diagnostico(api, mostrar=False)
    resumo_ganhos = None
    if shopee and not parcial and not args.sem_ganhos and (args.demo or produtos):
        progresso(args, "Conferindo o relatório de comissões…")
        resumo_ganhos = relatorio_ganhos(api, args, pasta)
    progresso(args, "Conferindo preços e vendedores…")
    avaliar_ofertas(produtos, hist, hoje, args, shopee, usar_hist)
    destaques =[x for x in produtos if x["queda"] is not None and x["queda"] >= args.queda
                 and x["confianca"]["nivel"] == "verificada"]
    reais_ = [x for x in produtos if x["confianca"]["nivel"] != "suspeita"]
    if args.demo:
        verificar_demo(produtos, destaques, shopee)
    # Saídas primeiro; o histórico só avança se tudo foi gravado.
    progresso(args, "Preparando o painel de ofertas…")
    try:
        revisaveis = [x for x in reais_ if not shopee or x.get("vendedor_aprovado")]
        for nome, lote in (("Revisar", revisaveis), ("Priorizar", destaques)):
            conteudo = csv_painel(lote, args.demo, plataforma)
            if not all(len(linha.split(";")) == 13 for linha in conteudo.splitlines()):
                raise Parar("Exportação inválida.")
            gravar(pasta / (nome + ".csv"), conteudo)
        painel = pasta / "Radar.html"
        dados = dados_painel(produtos, hora, args, motivos, plataforma, parcial, diag, resumo_ganhos)
        if not args.demo:
            consultados = cache.get("temas_ok", set()) - cache.get("temas_incompletos", set())
            dados["itens"], novas = acumular_do_dia(
                pasta / "ofertas_hoje.json", dados["itens"], agora,
                temas=consultados if shopee else None, reprovados=cache.get("reprovados", ()))
            dados["titulo"] = "Conferência manual · ML" if args.lista_ml else "Ofertas de hoje"
            dados["reler"] = True
            dados["atualizado"] = f"Atualizado às {agora:%H:%M}"
        else:
            novas = len(dados["itens"])
        gravar(painel, painel_web.pagina(dados))
        if usar_hist and shopee:
            gravar_historico_shopee(pasta, hist, copiar)
        elif usar_hist:
            gravar(caminho, json.dumps(hist, ensure_ascii=False))
        if shopee and not args.demo:
            _levar_ao_radar(pasta, args, agora, _consulta(motivos, cache, produtos, erro, erro_lojas))
    except PermissionError as e:
        raise Interromper(f"Não foi possível gravar {Path(e.filename or '').name or 'um arquivo'}. "
                          "Feche o CSV no Excel e rode de novo. O histórico não foi alterado.") from None
    args.resumo = {"total": len(produtos), "priorizar": len(destaques), "plataforma": plataforma,
                   "parcial": parcial, "compacta": bool(cache.get("shopee", {}).get("compacta")),
                   "suspeitas": len(produtos) - len(reais_),
                   "conferir": sum(1 for x in reais_ if triagem(x, args) == "Conferir desconto"),
                   "motivos": [[k.split(" / ", 1)[-1], n] for k, n in motivos.items()],
                   "diagnostico": [list(d) for d in diag], "painel": None}
    print(f"  {len(produtos)} para revisar. {len(destaques)} com queda relevante.")
    for causa, n in motivos.items():
        print(f"  {n} | {causa}")
    args.resumo["painel"] = painel
    args.resumo["novas_verificadas"] = sum(
        1 for i in dados["itens"] if i.get("nova") and i.get("atual") and i["triagem"] == "Priorizar")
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


def _sem_repetir(temas):
    unicos = {}
    for t in lista(temas):
        if nome := texto(t):
            unicos.setdefault(nome.casefold(), nome)
    return list(unicos.values())


def temas_shopee_salvos(prefs=None):
    """Temas da última busca na Shopee, para preencher o campo, ou os nichos prontos."""
    prefs = ler_prefs() if prefs is None else prefs
    return [texto(t) for t in lista(prefs.get("temas_shopee")) if texto(t)] or list(SHOPEE_TEMAS)


def temas_do_radar(prefs=None):
    """O que o radar visita sozinho: os últimos temas que ele buscou e os 20 nichos prontos.

    Quem vem da 2.5 ainda não tem temas_recentes: vale a última busca.
    """
    prefs = ler_prefs() if prefs is None else prefs
    recentes = _sem_repetir(prefs.get("temas_recentes")) or _sem_repetir(prefs.get("temas_shopee"))
    return _sem_repetir([*recentes[:TEMAS_RECENTES], *SHOPEE_TEMAS])


def registrar_busca(temas):
    """Guarda a busca dele: preenche o campo na próxima vez e entra no radar automático."""
    temas = _sem_repetir(list(temas))
    prefs = ler_prefs()
    antes = _sem_repetir(prefs.get("temas_recentes")) or _sem_repetir(prefs.get("temas_shopee"))
    gravar_prefs(temas_shopee=temas, temas_recentes=_sem_repetir([*temas, *antes])[:TEMAS_RECENTES])


def _codigo(mensagem):
    """Código da Open API citado numa mensagem, ou a causa provável."""
    msg = str(mensagem)
    if m := re.search(r"\b(1[01][0-9]{3})\b", msg):
        return m[1]
    if "Limite de consultas" in msg:
        return "10030"
    if m := re.search(r"HTTP (\d{3})", msg):
        return f"HTTP {m[1]}"
    if "conex" in msg.lower():
        return "conexão"
    return "sem código"


def ler_snapshot(caminho):
    """Snapshot gravado, ou None. Tenta de novo se o arquivo estiver sendo trocado agora."""
    try:
        dados = ler_json(caminho)
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


# --------------------------------------------------------- radar automático

# Gasto que ainda não foi para o ciclo.json (consulta cancelada ou disco com problema).
_gasto_sem_registro = {}


def _relogio(agora):
    if agora is None:
        return datetime.now(FUSO)
    return agora.astimezone(FUSO) if agora.tzinfo else agora.replace(tzinfo=FUSO)


def _requisicoes(api):
    n = getattr(api, "requisicoes", 0)
    return n if type(n) is int else 0


def _chave_da_pasta(pasta):
    """No Windows a mesma pasta tem dois nomes (C:\\Users\\BRUNOS~1 e o completo): a conta é uma só."""
    return str(Path(pasta).resolve())


def _ler_ciclo(pasta, t):
    try:
        dados = ler_json(pasta / CICLO_ARQUIVO)
    except (FileNotFoundError, ValueError):
        dados = None
    except OSError:
        raise ErroArquivo("Não foi possível ler o andamento do radar agora.") from None
    estado = ciclo.carregar(dados, t)
    for quando, n in _gasto_sem_registro.get(_chave_da_pasta(pasta), ()):
        if t - quando < ciclo.HORA:
            ciclo.anotar_gasto(estado, n, min(quando, t))
            estado["ultima"] = max(estado["ultima"] or 0, min(quando, t))
    return estado


def _gravar_ciclo(pasta, estado):
    pasta.mkdir(parents=True, exist_ok=True)
    gravar(pasta / CICLO_ARQUIVO, json.dumps(estado, ensure_ascii=False, separators=(",", ":")))
    _gasto_sem_registro.pop(_chave_da_pasta(pasta), None)


def _lembrar_gasto(pasta, requisicoes, t):
    if requisicoes > 0:
        _gasto_sem_registro.setdefault(_chave_da_pasta(pasta), []).append((t, requisicoes))


def _somar_gasto(pasta, requisicoes, gravando=True):
    """Gasto de uma busca comum. Nunca atrapalha o resultado dela."""
    if requisicoes <= 0:
        return
    t = datetime.now(FUSO).timestamp()
    try:
        if not gravando:
            raise OSError("consulta cancelada: nada é gravado")
        estado = _ler_ciclo(pasta, t)
        ciclo.anotar_gasto(estado, requisicoes, t)
        _gravar_ciclo(pasta, estado)
    except (ErroArquivo, OSError):
        _lembrar_gasto(pasta, requisicoes, t)


@contextlib.contextmanager
def _sem_insistir(api, cabem=None):
    """No radar, uma recusa encerra a visita na hora: o tema volta depois. cabem limita o gasto."""
    if not isinstance(api, Cliente):
        yield
        return
    antes = api.insistir, api.teto
    api.insistir, api.teto = False, None if cabem is None else api.requisicoes + cabem
    try:
        yield
    finally:
        api.insistir, api.teto = antes


def espera_do_ciclo(pasta, agora=None):
    """Quanto falta para a próxima visita. Só lê: {"segundos", "motivo", "tema"}."""
    t, prefs = _relogio(agora).timestamp(), ler_prefs()
    try:
        return ciclo.espera(_ler_ciclo(Path(pasta), t), temas_do_radar(prefs), t, _parada_em_alta(prefs))
    except ErroArquivo:
        return {"segundos": float(ciclo.RAJADA), "motivo": "intervalo", "tema": ""}


def _parada_em_alta(prefs=None):
    """Nome da parada, ou "" se foi desligada no código ou nas preferências."""
    prefs = ler_prefs() if prefs is None else prefs
    return EM_ALTA if EM_ALTA_LIGADA and prefs.get("em_alta") is not False else ""


def pedir_rajada(pasta, visitas=5):
    """As próximas visitas sem intervalo. Limpa a pausa de acesso, nunca a pedida pela Shopee."""
    pasta = Path(pasta)
    try:
        estado = _ler_ciclo(pasta, _relogio(None).timestamp())
        ciclo.anotar_rajada(estado, visitas)
        _gravar_ciclo(pasta, estado)
    except (ErroArquivo, OSError) as e:
        rotina.log().warning("pedido de atualização não foi gravado: %s", type(e).__name__)


def _consulta(motivos, cache, produtos, erro=None, erro_lojas=None):
    """Uma consulta à Shopee, já avaliada, com o que a fusão e o ciclo precisam saber dela."""
    temas_ok = set(cache.get("temas_ok", ()))
    if erro_lojas is not None or (erro is not None and not isinstance(erro, TemaIndisponivel)):
        # Tema com produto à espera da nota da loja não foi lido por inteiro.
        temas_ok -= {t for x in produtos if not x.get("vendedor_aprovado") for t in x.get("temas") or ()}
    resultado, cod, mensagem = _situacao(erro, erro_lojas, cache, produtos)
    causa = erro or erro_lojas
    return argparse.Namespace(
        motivos=motivos, cache=cache, produtos=produtos, erro=erro, erro_lojas=erro_lojas,
        consultados=temas_ok, resultado=resultado, codigo=cod, mensagem=mensagem, recentes=0,
        pausa=getattr(causa, "espera", None), busca=None, fora=[])


def _situacao(erro, erro_lojas, cache, produtos):
    """(resultado, código, mensagem): ok, parcial, falhou, limite ou acesso."""
    causa = erro or erro_lojas
    if isinstance(causa, LimiteAtingido):
        resultado = "limite"
    elif isinstance(causa, (AcessoRecusado, Parar)):
        resultado = "acesso"
    elif erro is not None:
        resultado = "parcial" if produtos else "falhou"
    elif falhas := cache.get("falhas"):
        causa, resultado = falhas[0][1], "parcial" if produtos or cache.get("temas_ok") else "falhou"
        if isinstance(causa, TemaIndisponivel):
            return resultado, "10000", "Alguns temas não tiveram resposta da Shopee (erro 10000)."
    elif erro_lojas is not None:
        resultado = "parcial"
    else:
        return "ok", None, ""
    mensagem = rotina.limpar(texto(causa), True)[:200]
    return resultado, getattr(causa, "codigo", None) or _codigo(causa), mensagem


def _coletar_radar(api, rod):
    motivos, cache, produtos, erro, erro_lojas = Counter(), {}, [], None, None
    try:
        coletar_shopee(api, rod, motivos, cache, produtos)
    except (Interromper, Parar) as e:
        erro = e
    if produtos:
        try:
            erro_lojas = filtrar_vendedores(_vendedores_apos(api, erro), rod, produtos, motivos,
                                            cache["reprovados"])
        except Parar as e:
            erro_lojas = e
    return motivos, cache, produtos, erro, erro_lojas


def _snapshot_anterior(pasta):
    """Diferente de ler_snapshot: se o arquivo existe e não abriu, para, em vez de trocar a lista boa."""
    try:
        return objeto(ler_json(pasta / SNAPSHOT_ARQUIVO))
    except (FileNotFoundError, ValueError):
        return {}
    except OSError:
        raise ErroArquivo("Não foi possível ler a lista de ofertas agora.") from None


def _pelo_tema_do_nome(x, antigo, hoje):
    """Tema que vale para o item na lista.

    Um mouse bom, achado na visita de "mouse gamer", também aparece na de "fone bluetooth".
    Fora do tema nesta, ele continua valendo pelo tema em que já estava na lista.
    """
    tema = str((antigo or {}).get("tema") or "")
    if not tema or not verificacao.tema_confere(x["nome"], tema):
        return dict(x, tema=_tema_da_oferta(x))
    if any(t and verificacao.tema_confere(x["nome"], t) for t in x.get("temas") or ()):
        return dict(x, tema=tema)
    return dict(x, tema=tema, confianca=verificar(x, x.get("hist") or {}, hoje, tema))


def _tema_sem_busca(x, radar, hoje):
    """Tema para avaliar um produto que não veio de uma palavra. "" se nenhum serve; None se é acessório.

    Sem tema, a regra de acessório de verificacao.py não roda, e "Filtro para air fryer" passaria.
    Esta barreira fica no lugar dela e é mais dura: na dúvida, o produto fica de fora.
    """
    nome = x["nome"]
    # Tema sem palavra que sirva de prova ("tv") confirmaria qualquer nome.
    temas = [t for t in radar if not verificacao.tema_confere("", t)]
    for t in temas:
        if verificacao.tema_confere(nome, t):
            return t
    for t in temas:
        if any(str(m).startswith("Parece acessório") for m in verificar(x, {}, hoje, t)["motivos"]):
            return t
    primeira = next((p for p in verificacao._tokens(nome)
                     if not p.isdigit() and p not in verificacao.INICIO_NEUTRO), "")
    return None if verificacao._formas(primeira) & verificacao.ACESSORIOS else ""


def _dar_tema(produtos, antigos, radar, hoje, motivos, reprovados):
    """Aplica _tema_sem_busca. Quem já estava na lista por um tema do radar continua com ele."""
    no_radar, manter = set(map(ciclo.chave, radar)), []
    for x in produtos:
        tema = str(objeto(antigos.get(x["id"])).get("tema") or "")
        if not tema or ciclo.chave(tema) not in no_radar or not verificacao.tema_confere(x["nome"], tema):
            tema = _tema_sem_busca(x, radar, hoje)
        if tema is None:
            motivos["produtos / acessório ou peça"] += 1
            reprovados.add(x["id"])
            continue
        x.update(tema=tema or None, temas=[tema] if tema else [])
        manter.append(x)
    produtos[:] = manter


def _chave_do_item(i, args):
    """chave_ranking para um item que já está no formato do painel."""
    return chave_ranking(dict(
        i, queda=decimal(i.get("queda")), desconto=decimal(i.get("desconto")), nota=decimal(i.get("nota_txt")),
        comissao=decimal(str(i.get("comissao_txt") or "").rstrip("%"))), args)


def _passa_nos_filtros(i, args):
    """Item que já estava na lista, diante dos filtros de agora. O dado que falta não reprova."""
    vendas = i.get("vendas")
    if i["preco"] < args.piso or (type(vendas) is int and vendas < args.vendas):
        return False
    nota = re.fullmatch(r"Vendedor ([0-5],\d{1,2}) ★", str(i.get("vendedor_txt") or ""))
    return not nota or decimal(nota[1]) >= args.nota


def _juntar_lista(args, agora, estado, consulta, radar, anterior):
    """Lista nova, pronta para mostrar: só aprovados, em ordem e com variedade no topo."""
    t = int(agora.timestamp())
    antigos = ciclo.normalizar(anterior.get("itens"), anterior.get("gerado_em"), t)
    no_radar = set(map(ciclo.chave, radar))
    por_id = {i["id"]: i for i in antigos if ciclo.chave(i.get("tema")) in no_radar}
    sem_tema = {i["id"] for i in antigos if not i.get("tema") and i["id"] in estado["alta"]["vistos"]}
    voltaram, pendentes, novos = set(consulta.cache.get("reprovados", ())), {}, []
    for x in consulta.produtos:
        voltaram.add(x["id"])
        busca = (x.get("temas") or [""])[0] if consulta.busca is None else consulta.busca
        x = _pelo_tema_do_nome(x, por_id.get(x["id"]), agora.date())
        if x["confianca"]["nivel"] == "suspeita" and x["id"] in sem_tema and consulta.busca is None:
            # Item "em alta" que apareceu na busca de um tema que não é o dele.
            tema = _tema_sem_busca(x, radar, agora.date())
            if tema is not None:
                x = dict(x, tema=tema, confianca=verificar(x, x.get("hist") or {}, agora.date(), tema or None))
        if x["confianca"]["nivel"] == "suspeita":
            continue
        if not x.get("vendedor_aprovado"):
            pendentes[x["id"]] = (x["preco"], bool(x["variantes"]))
            continue
        conhecida = ciclo.lista_conhecida(estado, busca, x.get("listagem"), t)
        novos.append((dict(item_painel(x, args, 0), tema=x.get("tema") or ""), conhecida))
    # Parada desligada conta como tema fora do radar: os itens dela saem ao passar da validade.
    parada = [""] if _parada_em_alta() and not ciclo.alta_desligada(estado, t) else []
    consulta.aprovados = {i["id"] for i, _ in novos}
    if not args.auto:  # a agendada roda com os filtros padrão, que podem não ser os dele
        consulta.fora = [i for i in antigos if i["id"] not in consulta.aprovados and not _passa_nos_filtros(i, args)]
        saem = {i["id"] for i in consulta.fora}
        antigos = [i for i in antigos if i["id"] not in saem]
    itens, consulta.recentes = ciclo.fundir(estado, antigos, novos, voltaram, pendentes,
                                            consulta.consultados, [*radar, *parada], t)
    itens.sort(key=lambda i: _chave_do_item(i, args))
    itens = ciclo.variar(itens, lambda i: i.get("triagem") == "Priorizar")
    for pos, i in enumerate(itens):
        i["pos"] = pos
    return itens


def _atualizar_snapshot(pasta, args, agora, estado, consulta, temas, radar, anterior):
    """Funde a consulta no snapshot e grava. O que não foi procurado agora continua na lista."""
    itens = _juntar_lista(args, agora, estado, consulta, radar, anterior)
    agora_txt = agora.isoformat(timespec="seconds")
    veio = bool(consulta.produtos) or consulta.resultado == "ok"
    dados = {
        "versao": VERSAO, "plataforma": "Shopee", "temas": radar, "estado": consulta.resultado,
        "tentativa": {"quando": agora_txt, "hora": agora.strftime("%H:%M:%S"), "estado": consulta.resultado,
                      "tema": temas[0] if len(temas) == 1 else "",
                      "erro": None if consulta.codigo is None else
                      {"codigo": consulta.codigo, "mensagem": consulta.mensagem}},
        "gerado_em": agora_txt if veio else anterior.get("gerado_em"),
        "hora": f"{agora:%d/%m/%Y às %H:%M}" if veio else anterior.get("hora"),
        "novas": sum(1 for i in itens if i["nova"]),
        "descartadas": len(consulta.produtos) - len(consulta.aprovados) if veio else anterior.get("descartadas", 0),
        "total": len(itens), "motivos": [[k.split(" / ", 1)[-1], n] for k, n in consulta.motivos.items()],
        "itens": itens}
    gravar(pasta / SNAPSHOT_ARQUIVO, json.dumps(dados, ensure_ascii=False))
    return dados


def _abrir_arquivos(pasta, hoje, usar_hist):
    """(histórico, a cópia pode ser regravada?, snapshot anterior). Antes de gastar qualquer consulta."""
    return (*(ler_historico_shopee(pasta, hoje) if usar_hist else ({}, False)), _snapshot_anterior(pasta))


def _avaliar_e_gravar(partes, arquivos, rod, pasta, agora, estado, radar, em_alta=False):
    """Avalia o que foi coletado, atualiza histórico e snapshot. Devolve (consulta, snapshot)."""
    (hist, copiar, anterior), usar_hist = arquivos, bool(rod.historico) and not rod.demo
    avaliar_ofertas(partes[2], hist, agora.date(), rod, True, usar_hist)
    consulta = _consulta(*partes)
    if em_alta:
        lida = consulta.erro is None and consulta.erro_lojas is None
        consulta.busca, consulta.consultados = "", {""} if lida else set()
        if consulta.resultado != "limite":  # falta de loja ou de página não é assunto para a tela
            consulta.resultado, consulta.codigo, consulta.mensagem = "ok", None, ""
    if usar_hist and consulta.produtos:
        gravar_historico_shopee(pasta, hist, copiar)
    temas = [EM_ALTA] if em_alta else rod.tema
    return consulta, _atualizar_snapshot(pasta, rod, agora, estado, consulta, temas, radar, anterior)


def _consultar_e_fundir(api, rod, pasta, agora, estado, radar):
    """Consulta os temas de rod e leva o resultado aos arquivos. Devolve (consulta, snapshot)."""
    arquivos = _abrir_arquivos(pasta, agora.date(), bool(rod.historico) and not rod.demo)
    return _avaliar_e_gravar(_coletar_radar(api, rod), arquivos, rod, pasta, agora, estado, radar)


def _anotar_produtos(estado, consulta, t):
    """Memória do NOVO: quem já foi visto e quais listagens já foram lidas."""
    for x in consulta.produtos:
        ciclo.anotar_visto(estado, x["id"], x["preco"], x["variantes"], t, x["id"] in consulta.aprovados)
    for i in consulta.fora:
        ciclo.anotar_saida(estado, i, t)
    ciclo.anotar_listas(estado, consulta.cache.get("listas", {}), t)


def _levar_ao_radar(pasta, args, agora, consulta):
    """A busca dele e a agendada também alimentam a lista única do topo."""
    t, radar = agora.timestamp(), temas_do_radar()
    try:
        estado = _ler_ciclo(pasta, t)
        _atualizar_snapshot(pasta, args, agora, estado, consulta, args.tema or [], radar, _snapshot_anterior(pasta))
        _anotar_produtos(estado, consulta, int(t))
        ciclo.anotar_busca(estado, consulta.consultados - {""}, consulta.resultado, t,
                           max(t, datetime.now(FUSO).timestamp()), consulta.pausa)
        _gravar_ciclo(pasta, estado)
    except (ErroArquivo, OSError) as e:
        # O painel e o histórico da busca já foram gravados; a próxima visita atualiza o topo.
        rotina.log().warning("a busca não entrou na lista do radar: %s", type(e).__name__)


def snapshot_shopee(api, args, pasta=None, temas=None, agora=None):
    """Consulta vários temas da Shopee e funde no snapshot. Devolve e grava snapshot_shopee.json.

    Usa as mesmas regras da rodada (coleta, vendedor, histórico, verificação e ordem). Não
    inventa oferta. Se a API falhar, "itens" continua com a lista anterior e "tentativa" traz o
    código do erro e a hora. Ofertas suspeitas e vendedores sem nota confirmada ficam fora da
    lista e aparecem em "descartadas". Não publica nada.
    """
    agora, comeco, antes = _relogio(agora), time.monotonic(), _requisicoes(api)
    pasta = Path(pasta) if pasta else args.saida.resolve() / "Shopee"
    pasta.mkdir(parents=True, exist_ok=True)
    t, radar = agora.timestamp(), temas_do_radar()
    rod = copy.copy(args)
    rod.tema, rod.item = list(temas) if temas else radar, []
    estado = _ler_ciclo(pasta, t)
    try:
        consulta, dados = _consultar_e_fundir(api, rod, pasta, agora, estado, _sem_repetir([*rod.tema, *radar]))
        fim = t + time.monotonic() - comeco
        _anotar_produtos(estado, consulta, int(t))
        ciclo.anotar_busca(estado, consulta.consultados, consulta.resultado, t, fim, consulta.pausa)
        ciclo.anotar_gasto(estado, _requisicoes(api) - antes, fim)
        _gravar_ciclo(pasta, estado)
    except PermissionError:
        raise Interromper("Não foi possível gravar o snapshot. Feche o arquivo e tente de novo.") from None
    return dados


def _falha_local(codigo_, mensagem):
    """Visita que não terminou por um problema deste computador."""
    return argparse.Namespace(motivos=Counter(), cache={}, produtos=[], consultados=set(), resultado="falhou",
                              codigo=codigo_, mensagem=mensagem, recentes=0, aprovados=set(), pausa=None, fora=[])


BLOQUEIOS = {
    "limite": ("limite", "10030", "A Shopee pediu uma pausa nas consultas."),
    "acesso": ("acesso", "acesso", "A Shopee recusou o acesso na última consulta. Confira a conta em Conexões."),
    "orcamento": ("limite", "orcamento", "O radar chegou ao máximo de consultas por hora e continua sozinho depois."),
}


def _desfecho_em_alta(cache, erro, erro_lojas):
    """(desfecho, código) da coleta da parada. Só ok e limite chegam à lista."""
    causa = erro or erro_lojas
    if isinstance(causa, LimiteAtingido):
        return "limite", causa.codigo
    if "livre:1" in cache["recebidos"]:
        # Recusa ao consultar as lojas também fica aqui: se o acesso caiu, o próximo tema descobre.
        recusada = isinstance(erro_lojas, (AcessoRecusado, Parar))
        return ("desligar", _codigo(erro_lojas)) if recusada else ("ok", "")
    if erro is None and not cache["falhas"]:
        return "desligar", "lista vazia"
    causa = erro or cache["falhas"][0][1]
    if isinstance(causa, RespostaSemLista):
        return "desligar", "resposta sem lista"
    recusa = isinstance(causa, ErroCampos) and not isinstance(causa, ErroInterno)
    if recusa or isinstance(causa, (AcessoRecusado, Parar)):
        return "desligar", _codigo(causa)
    cod = _codigo(causa)
    return ("adiada" if cod == "conexão" else "falhou"), cod


def visitar_em_alta(api, args, pasta, agora=None):
    """Lê a lista "em alta" da Shopee (listType 2). Mesmo retorno de visitar_proximo, ou None.

    None: desligada, recusada, vazia ou sem resposta. Nesse caso a lista, o histórico e o ritmo dos
    temas ficam como estavam, e quem chamou visita o próximo. A única falha que sai daqui é o
    limite de consultas, que é da conta inteira. Só Cancelada sobe.
    """
    pasta, agora = Path(pasta), _relogio(agora)
    t, comeco, antes = agora.timestamp(), time.monotonic(), _requisicoes(api)
    log, consulta, dados, sobra = rotina.log(), None, None, {}

    def fim():
        return t + time.monotonic() - comeco

    try:
        estado = _ler_ciclo(pasta, t)
        cabem = ciclo.disponivel(estado, t) - ciclo.RESERVA  # o que sobra garante o tema seguinte
        if (not _parada_em_alta() or ciclo.alta_em_espera(estado, t) or ciclo.bloqueio(estado, t)
                or cabem < ciclo.CUSTO_ALTA):
            return None
        radar, pagina = temas_do_radar(), estado["alta"]["pagina"]
        rod = copy.copy(args)
        rod.tema, rod.item, rod.em_alta, rod.historico = [], [], True, True
        rod.limite, rod.paginas, rod.complemento = LIMITE_EM_ALTA, 2, pagina
        arquivos = _abrir_arquivos(pasta, agora.date(), True)
        with _sem_insistir(api, cabem):
            partes = _coletar_radar(api, rod)
        motivos, cache, produtos, erro, erro_lojas = partes
        desfecho, cod = _desfecho_em_alta(cache, erro, erro_lojas)
        if desfecho in ("ok", "limite"):
            antigos = {str(objeto(i).get("id")): i for i in lista(arquivos[2].get("itens"))}
            ids = {x["id"] for x in produtos} | (cache["reprovados"] - {""})
            _dar_tema(produtos, antigos, radar, agora.date(), motivos, cache["reprovados"])
            estado["alta"]["vistos"].update(dict.fromkeys(ids, int(t)))
            consulta, dados = _avaliar_e_gravar(partes, arquivos, rod, pasta, agora, estado, radar, em_alta=True)
            recebidos = cache["recebidos"]
            cheia = recebidos.get(f"livre:{pagina}", LIMITE_EM_ALTA if cache["temas_incompletos"] else 0)
            sobra = {"lida": bool(consulta.consultados), "aprovados": len(consulta.aprovados), "ids": ids,
                     "listas": recebidos, "pagina": pagina + 1 if cheia >= LIMITE_EM_ALTA and pagina < 4 else 2}
            log.info("em alta: %s recebidos, %s aprovados", sum(recebidos.values()), len(consulta.aprovados))
    except Cancelada:
        _lembrar_gasto(pasta, _requisicoes(api) - antes, fim())
        raise
    except Exception as e:  # noqa: BLE001
        log.warning("em alta não foi concluída: %s", type(e).__name__)
        # Arquivo ocupado é problema deste computador: não conta contra a parada.
        desfecho, cod, dados = "adiada" if isinstance(e, (ErroArquivo, OSError)) else "falhou", type(e).__name__, None

    gasto = _requisicoes(api) - antes
    try:
        estado = _ler_ciclo(pasta, t)
        if dados:
            _anotar_produtos(estado, consulta, int(t))
        ciclo.anotar_alta(estado, desfecho, t, fim(), **sobra)
        if desfecho == "limite":
            ciclo.anotar_pausa(estado, "limite", fim(), consulta.pausa)
        ciclo.anotar_gasto(estado, gasto, fim(), "gastos" if dados else "avulsos")
        _gravar_ciclo(pasta, estado)
        if ciclo.alta_desligada(estado, fim()):
            log.info("em alta desligada por 24 h (%s)", cod or "sem ofertas aprovadas")
        elif not dados:
            log.info("em alta sem resposta (%s)", cod)
    except (ErroArquivo, OSError):
        _lembrar_gasto(pasta, gasto, fim())
    if not dados:
        return None
    return {"estado": consulta.resultado, "tema": EM_ALTA, "quando": agora.isoformat(timespec="seconds"),
            "novas": consulta.recentes, "total": dados["total"], "requisicoes": gasto,
            "erro": dados["tentativa"]["erro"]}


def visitar_proximo(api, args, pasta, agora=None):
    """Visita um tema, ou a parada "em alta": o próximo da fila. Grava histórico, snapshot e ciclo.json.

    Quem chama já tem a trava e esperou espera_do_ciclo. Só Cancelada sobe, e nesse caso nada foi
    gravado; qualquer outro problema vira "estado". Não publica nada.
    """
    pasta, agora = Path(pasta), _relogio(agora)
    t, comeco, antes = agora.timestamp(), time.monotonic(), _requisicoes(api)
    dia, tema, total = agora.date().isoformat(), "", 0

    def retorno(resultado, codigo_, mensagem, novas=0):
        return {"estado": resultado, "tema": tema, "quando": agora.isoformat(timespec="seconds"), "novas": novas,
                "total": total, "requisicoes": _requisicoes(api) - antes,
                "erro": None if codigo_ is None else {"codigo": codigo_, "mensagem": mensagem}}

    try:
        radar = temas_do_radar()
        estado = _ler_ciclo(pasta, t)
        tema, _ = ciclo.escolher(estado, radar, t, _parada_em_alta())
        if motivo := ciclo.bloqueio(estado, t):  # outra janela pode ter gastado ou recebido a recusa
            total = len(lista((ler_snapshot(pasta / SNAPSHOT_ARQUIVO) or {}).get("itens")))
            return retorno(*BLOQUEIOS[motivo])
        pasta.mkdir(parents=True, exist_ok=True)
        if tema == EM_ALTA:
            if feita := visitar_em_alta(api, args, pasta, agora):
                return feita
            # Não deu: a vez passa ao próximo tema, nesta mesma chamada. O gasto dela já foi anotado.
            antes = _requisicoes(api)
            estado = _ler_ciclo(pasta, t)
            tema, _ = ciclo.escolher(estado, radar, t)
        rod = copy.copy(args)
        rod.tema, rod.item, rod.paginas, rod.ordem = [tema], [], 2, "vendidos"
        rod.maior_comissao, rod.historico = False, True
        rod.complemento = ciclo.complemento(estado, tema, dia)
        with _sem_insistir(api, ciclo.disponivel(estado, t)):
            consulta, dados = _consultar_e_fundir(api, rod, pasta, agora, estado, radar)
        total = dados["total"]
    except Cancelada:
        _lembrar_gasto(pasta, _requisicoes(api) - antes, t + time.monotonic() - comeco)
        raise
    except (ErroArquivo, OSError) as e:
        rotina.log().warning("visita do radar não foi gravada: %s", type(e).__name__)
        consulta = _falha_local("arquivo", "Não foi possível ler ou gravar os arquivos do radar.")
    except Exception as e:  # noqa: BLE001
        rotina.log().error("visita do radar falhou: %s", type(e).__name__)
        consulta = _falha_local("interno", "A visita foi interrompida por um erro inesperado.")

    fim, gasto = t + time.monotonic() - comeco, _requisicoes(api) - antes
    try:
        estado = _ler_ciclo(pasta, t)  # de novo: um pedido dele pode ter chegado durante a visita
        _anotar_produtos(estado, consulta, int(t))
        ciclo.anotar_visita(estado, tema, consulta.resultado, tema in consulta.consultados, t, fim, dia,
                            consulta.pausa)
        ciclo.anotar_gasto(estado, gasto, fim)
        _gravar_ciclo(pasta, estado)
    except (ErroArquivo, OSError):
        _lembrar_gasto(pasta, gasto, fim)
        consulta = _falha_local("arquivo", "Não foi possível gravar o andamento do radar.")
    return retorno(consulta.resultado, consulta.codigo, consulta.mensagem, consulta.recentes)


def conferir_item(api, args, pasta, item_id, agora=None):
    """Consulta um produto da lista agora: preço, link e loja. É o clique dele em Abrir.

    Passa do teto por hora, mas respeita a pausa pedida pela Shopee. Só Cancelada sobe.
    """
    pasta, agora, item_id = Path(pasta), _relogio(agora), str(item_id)
    t, comeco, antes = agora.timestamp(), time.monotonic(), _requisicoes(api)
    r = {"resultado": "sem_resposta", "preco_antes": None, "preco": None, "item": None, "motivo": ""}
    try:
        estado = _ler_ciclo(pasta, t)
        anterior = _snapshot_anterior(pasta)
        antigo = next((i for i in lista(anterior.get("itens")) if str(objeto(i).get("id")) == item_id), None)
        r["preco_antes"] = objeto(antigo).get("preco")
        if not numero(item_id):
            return dict(r, motivo="Este produto não tem um número válido.")
        if ciclo.bloqueio(estado, t) == "limite":
            return dict(r, motivo=BLOQUEIOS["limite"][2])
        hoje = agora.date()
        hist, copiar = ler_historico_shopee(pasta, hoje) if not args.demo else ({}, False)
        with _sem_insistir(api):
            partes = _coletar_item(api, args, item_id, objeto(antigo), hoje)
        avaliar_ofertas(partes[2], hist, hoje, args, True, not args.demo)
        consulta = _consulta(*partes)
        consulta.consultados = set()  # um item não diz nada sobre o resto do tema
        r["resultado"], r["motivo"] = _veredito_do_item(consulta, item_id, objeto(antigo))
        if r["resultado"] != "sem_resposta":
            consulta.cache["reprovados"].add(item_id)  # se não voltou aprovado, sai da lista
            itens = _juntar_lista(args, agora, estado, consulta, temas_do_radar(), anterior)
            r["item"] = next((i for i in itens if i["id"] == item_id), None)
            r["preco"] = objeto(r["item"]).get("preco")
            if consulta.produtos and not args.demo:
                gravar_historico_shopee(pasta, hist, copiar)
            if antigo:
                gravar(pasta / SNAPSHOT_ARQUIVO, json.dumps(dict(
                    anterior, itens=itens, total=len(itens), novas=sum(1 for i in itens if i["nova"])),
                    ensure_ascii=False))
            _anotar_produtos(estado, consulta, int(t))
            estado["acesso"] = None
        if consulta.resultado in ("limite", "acesso"):
            ciclo.anotar_pausa(estado, consulta.resultado, t, consulta.pausa)
        fim = t + time.monotonic() - comeco
        try:
            ciclo.anotar_gasto(estado, _requisicoes(api) - antes, fim)
            _gravar_ciclo(pasta, estado)
        except OSError:  # a resposta dele vale mesmo sem o registro do gasto
            _lembrar_gasto(pasta, _requisicoes(api) - antes, fim)
        return r
    except Cancelada:
        _lembrar_gasto(pasta, _requisicoes(api) - antes, t + time.monotonic() - comeco)
        raise
    except Exception as e:  # noqa: BLE001
        rotina.log().warning("conferência de item falhou: %s", type(e).__name__)
        _lembrar_gasto(pasta, _requisicoes(api) - antes, t + time.monotonic() - comeco)
        return dict(r, resultado="sem_resposta", preco=None, item=None, motivo="Não consegui conferir este produto agora.")


def _coletar_item(api, args, item_id, antigo, hoje):
    """Pede o item com a loja, que é o uso mais comum na API; se não vier, só pelo número dele."""
    rod = copy.copy(args)
    rod.tema, rod.item, rod.loja_do_item = [], [item_id], antigo.get("loja_id")
    partes = _coletar_radar(api, rod)
    _, cache, produtos, erro, _ = partes
    recusada = any(isinstance(e, ErroCampos) for _, e in cache["falhas"])
    if (numero(rod.loja_do_item) and erro is None and not produtos and item_id not in cache["reprovados"]
            and (cache["temas_ok"] or recusada)):
        rod.loja_do_item = ""
        partes = _coletar_radar(api, rod)
    if tema := antigo.get("tema"):
        for x in partes[2]:  # sem o tema original, a checagem de tema deixaria de rodar
            x.update(tema=tema, temas=[tema])
    elif antigo:
        _dar_tema(partes[2], {}, temas_do_radar(), hoje, partes[0], partes[1]["reprovados"])
    return partes


def _veredito_do_item(consulta, item_id, antigo):
    """(resultado, motivo) da conferência de um item. Na dúvida, sem_resposta: nada muda na lista."""
    if not consulta.produtos:
        if item_id in consulta.cache["reprovados"]:
            return "saiu", next((k.split(" / ", 1)[1] for k in consulta.motivos if k.startswith("produtos / ")),
                                "Não passou nos filtros.").capitalize()
        if consulta.erro or consulta.cache["falhas"] or not consulta.cache["temas_ok"]:
            return "sem_resposta", consulta.mensagem or "A Shopee não respondeu."
        if consulta.motivos.get("produtos / item diferente do solicitado"):
            return "sem_resposta", "A Shopee não localizou este produto pelo número."
        return "saiu", "O produto não voltou na consulta da Shopee."
    x = consulta.produtos[0]
    if x["confianca"]["nivel"] == "suspeita":
        return "saiu", x["confianca"]["motivos"][0]
    mesmo_preco = (x["preco"], bool(x["variantes"])) == (antigo.get("preco"), bool(antigo.get("variantes")))
    if not x.get("vendedor_aprovado"):
        if mesmo_preco:
            return "sem_resposta", "A nota do vendedor não veio agora."
        return "saiu", "O preço mudou e a nota do vendedor não pôde ser conferida."
    mesmo_nivel = x["confianca"]["nivel"] == objeto(antigo.get("confianca")).get("nivel")
    return ("igual" if mesmo_preco and mesmo_nivel else "mudou"), ""


def diagnostico(api, mostrar=True):
    """Testa a consulta em partes. Devolve [(nome, ok, detalhe)]."""
    resultado = []
    agora = datetime.now(timezone.utc)
    if mostrar:
        print(f"\nDiagnóstico da Shopee | relógio do computador: {agora:%d/%m/%Y %H:%M:%S} UTC\n")
    for pos, (nome, query) in enumerate(SONDAS, 1):
        if isinstance(api, Cliente) and api.informar:
            api.informar(f"Teste {pos} de {len(SONDAS)}  ·  {nome}")
        try:
            dados = api(query)
            nodes = objeto(dados.get("productOfferV2")).get("nodes")
            if not isinstance(nodes, list):
                raise SemDados("resposta inesperada, sem lista de produtos")
            n = len(nodes)
            resultado.append((nome, True, f"{n} item(ns)"))
        except (Parar, AcessoRecusado) as e:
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
        rotina.log().warning("verificação falhou para %s: %s", x.get("id"), type(e).__name__)
        return {"nivel": "suspeita", "motivos": ["Verificação indisponível. Aguarde nova consulta."],
                "pontos": 0}


def acumular_do_dia(caminho, itens, agora, horas=10, temas=None, reprovados=()):
    """Junta as rodadas do dia num só painel. Marca as novas; descarta o que sumiu há muitas horas.

    temas (Shopee): os que esta rodada consultou por inteiro. Só vira ausente o item de um deles,
    ou o que voltou reprovado. Os de outros temas ficam como estavam: não foram procurados.
    """
    hoje = agora.date().isoformat()
    try:
        antes = json.loads(caminho.read_text(encoding="utf-8"))
        if not isinstance(antes, dict) or antes.get("data") != hoje:
            antes = {}
    except (OSError, ValueError):
        antes = {}
    vistos = objeto(antes.get("itens"))
    limite = (agora - timedelta(hours=horas)).isoformat()
    # Na Shopee o ref muda quando o anúncio ganha variação; o itemId é o mesmo.
    por_id = {} if temas is None else {str(objeto(i).get("id")): objeto(i) for i in vistos.values()}
    consultados = None if temas is None else {ciclo.chave(t) for t in temas if t}
    atuais, nesta = {}, {str(i["id"]) for i in itens}
    for i in itens:
        chave = str(i.get("ref") or i["id"])
        antigo = objeto(vistos.get(chave)) or por_id.get(str(i["id"]), {})
        caiu = (type(antigo.get("preco")) is int and type(i.get("preco")) is int
                and i["preco"] < antigo["preco"])
        ganhou_selo = (objeto(i.get("confianca")).get("nivel") == "verificada"
                       and objeto(antigo.get("confianca")).get("nivel") != "verificada")
        i = dict(i, atual=True, nova=not antigo or caiu or ganhou_selo,
                 visto=i.get("manual_em") or agora.isoformat(timespec="seconds"),
                 primeira=antigo.get("primeira") or agora.isoformat(timespec="minutes"))
        atuais[chave] = i
    exigir_ref = any("ref" in a for a in itens)
    for chave, i in vistos.items():
        i = objeto(i)
        if (chave not in atuais and str(i.get("visto", "")) >= limite and "id" in i
                and ("ref" in i or not exigir_ref)):
            if consultados is not None:
                if str(i["id"]) in nesta:
                    continue
                if ciclo.chave(i.get("tema")) not in consultados and str(i["id"]) not in reprovados:
                    atuais[chave] = dict(i, nova=False)
                    continue
            atuais[chave] = dict(i, nova=False, atual=False, triagem="Observar", link="", afiliado=False,
                                 confianca={"nivel": "suspeita", "pontos": 0,
                                            "motivos": ["Ausente na última consulta. Cópia bloqueada."]})
    gravar(caminho, json.dumps({"data": hoje, "itens": atuais}, ensure_ascii=False))
    lista_final = sorted(atuais.values(), key=lambda i: (not i.get("atual"), str(i.get("id")) not in nesta,
                                                        i.get("pos", 0)))
    for pos, i in enumerate(lista_final):
        i["pos"] = pos
    return lista_final, sum(1 for i in lista_final if i.get("nova"))


def relatorio_ganhos(api, args, pasta=None, horas=6):
    """Comissões dos últimos 30 dias, guardadas por algumas horas. Nunca derruba a rodada."""
    if args.demo:
        return ganhos.ganhos_do_periodo(api, 30, demo=True)
    conta = hashlib.sha256(str(getattr(api, "app_id", "local")).encode()).hexdigest()[:24]
    cache = (pasta / "ganhos.json") if pasta else None
    agora = datetime.now(FUSO)
    if cache and cache.exists():
        try:
            guardado = json.loads(cache.read_text(encoding="utf-8"))
            quando = datetime.fromisoformat(guardado["quando"])
            if (timedelta(0) <= agora - quando < timedelta(hours=horas) and guardado.get("conta") == conta
                    and isinstance(guardado.get("resumo"), dict) and not guardado["resumo"].get("parcial")):
                return guardado["resumo"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    print("  Lendo suas comissões dos últimos 30 dias...", flush=True)
    resumo = ganhos.ganhos_do_periodo(api, 30, mostrar=print)
    if cache and resumo.get("disponivel") and not resumo.get("parcial"):
        with contextlib.suppress(OSError):
            gravar(cache, json.dumps({"quando": agora.isoformat(), "conta": conta, "resumo": resumo}, ensure_ascii=False))
    return resumo


def verificar_demo(produtos, destaques, shopee):
    if shopee:
        ok = ([p["id"] for p in produtos] == ["9001", "9002", "9003"]
              and produtos[0]["base"] == 25990 and [x["id"] for x in destaques] == ["9001"]
              and produtos[0]["ganho"] == 2199 and produtos[1]["variantes"])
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
    p.add_argument("--teste-local", action="store_true", help="Verifica o suporte HTTPS sem ler a conta nem usar a rede.")
    p.add_argument("--paginas", type=int, choices=range(1, 6), default=1, help="Shopee, páginas por tema (1 a 5).")
    p.add_argument("--lista-ml", type=Path, help="CSV manual de anúncios verificados, sem API.")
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
    p.add_argument("--nota", default=str(NOTA_VENDEDOR), help="Nota mínima do vendedor na Shopee. "
                   "Padrão 4,0. Lojas oficiais dispensam nota.")
    p.add_argument("--vendas", type=int, default=50, help="Shopee: vendas mínimas. Padrão 50.")
    p.add_argument("--desconto", type=int, default=30, help="Desconto anunciado para 'Conferir'. Padrão 30.")
    p.add_argument("--bloquear", action="append", default=[], help="ID de vendedor (ML) ou item (Shopee) a excluir.")
    p.add_argument("--lideres", action="store_true", help="ML: inclui MercadoLíder Gold/Platinum.")
    p.add_argument("--historico", action="store_true", help="Guarda mínimas diárias locais (30 dias).")
    p.add_argument("--queda", type=int, default=10, help="Queda %% para priorizar. Padrão 10.")
    p.add_argument("--saida", type=Path, default=pasta_base() / "Resultados_QT", help="Pasta de resultados.")
    args = p.parse_args(argv)
    if args.lista_ml:
        if args.item or args.tema or args.categoria or args.demo or args.auto or args.intervalo or args.diagnostico:
            p.error("Use --lista-ml com um arquivo e, se desejar, --abrir.")
        args.loja, args.historico = "mercadolivre", True
    if args.loja == "mercadolivre" and args.paginas != 1:
        p.error("A paginação está disponível apenas na Shopee.")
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
    if args.nota is None or not NOTA_VENDEDOR <= args.nota <= 5:
        p.error("Nota mínima do vendedor de 4,0 a 5,0.")
    if args.demo:
        args.categoria, args.item, args.tema, args.bloquear = [], [], ["Teste"], []
        args.piso, args.queda, args.intervalo, args.lideres = 5000, 10, 0, False
        args.nota, args.vendas, args.desconto = NOTA_VENDEDOR, 50, 30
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
    if args.lista_ml:
        return None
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
        rotina.registrar_segredo(app_id)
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
        return objeto(ler_json(caminho_prefs()))
    except (OSError, ValueError):
        return {}


def gravar_prefs(**k):
    caminho = caminho_prefs()
    try:
        d = objeto(ler_json(caminho))
    except (FileNotFoundError, ValueError):
        d = {}
    except OSError:
        return  # não abriu agora: gravar só a chave nova apagaria as outras
    d.update(k)
    with contextlib.suppress(OSError):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        gravar(caminho, json.dumps(d, ensure_ascii=False))


def perguntar_temas(padrao):
    print("\nDigite os temas separados por vírgula (Enter mantém: " + ", ".join(padrao) + ")")
    return [texto(t)[:60] for t in input("Temas: ").split(",") if texto(t)][:10] or list(padrao)


def menu():
    """Poucas perguntas: Enter já busca na Shopee com os temas de sempre."""
    prefs = ler_prefs()
    temas = temas_shopee_salvos(prefs)
    print(f"QT Radar {VERSAO} | caçador de ofertas\n")
    resumo_temas = ("nichos Tech e Casa (" + str(len(temas)) + " temas)" if tuple(temas) == SHOPEE_TEMAS
                    else ", ".join(temas))
    print("  Enter) Atualizar as ofertas de hoje: " + resumo_temas)
    print("  1) Mudar os temas e buscar na Shopee")
    print("  2) Buscar no Mercado Livre com token autorizado")
    print("  3) Ver demonstração (dados fictícios)")
    print("  4) Testar a conexão com a Shopee")
    if cofre_disponivel():
        print("  5) Apagar o AppID e a senha salvos")
    print("  6) Agendar buscas da Shopee")
    print("  7) Buscar por comissão, mantendo os filtros de qualidade")
    print("  8) Importar lista manual do Mercado Livre, sem token")
    print("  0) Sair\n")
    escolha = input("Escolha e tecle Enter: ").strip()
    if escolha == "0":
        return []
    if escolha == "8":
        caminho = input("Arraste o CSV para cá e tecle Enter: ").strip().strip(chr(34))
        return ["--lista-ml", caminho, "--abrir"] if caminho else None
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
        hist = input("Guardar histórico de preços por 30 dias? (S/n): ").strip().lower()
        argv = ["--loja", "mercadolivre", "--abrir"] + (["--historico"] if not hist.startswith("n") else [])
        return argv + [a for t in temas_ml for a in ("--tema", t)]
    if escolha == "1":
        temas = perguntar_temas(temas)
        registrar_busca(temas)
    elif escolha and escolha != "7":
        print("Opção não reconhecida.")
        return None
    print("\nBuscando... pode levar de 1 a 2 minutos.")
    extra = ["--maior-comissao"] if escolha == "7" else []
    return (["--loja", "shopee", "--abrir", "--historico", "--limite", str(LIMITE_PADRAO_NICHOS), "--paginas", str(PAGINAS_PADRAO)] + extra
            + [a for t in temas for a in ("--tema", t)])


def configurar_saida():
    for s in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            s.reconfigure(errors="replace")


def executar(argv, interativo=False):
    args = ler_argumentos(argv)
    if args.teste_local:
        # A demonstração usa respostas estáticas e não inicializa o cliente HTTP real.
        # Este teste também roda no executável empacotado, sem abrir conexão.
        import ssl
        Shopee("1234", "teste-local")
        MercadoLivre("teste-local")
        contexto = ssl.create_default_context()
        if contexto.verify_mode != ssl.CERT_REQUIRED or not contexto.check_hostname:
            raise Parar("A verificação de certificados HTTPS está indisponível.")
        print(f"QT Radar {VERSAO} | HTTPS local OK para Shopee e Mercado Livre. Sem consulta às lojas.")
        return
    log = rotina.log()
    log.info("início, loja %s, demonstração %s, agendado %s", args.loja, args.demo, args.auto)
    if args.diagnostico and args.loja == "shopee" and not args.demo:
        diagnostico(criar_api(args))
        print(f"\nRelógio do computador (UTC): {datetime.now(timezone.utc):%H:%M:%S}. "
              "Se estiver errado, acerte a hora do Windows.")
        return
    if args.auto:
        esconder_janela()
        args.abrir, args.intervalo = False, 0
        if args.loja == "shopee" and not args.tema and not args.item:
            args.tema = temas_do_radar()
        try:
            with rotina.trava(rotina.pasta_dados(), espera=ESPERA_AUTO):
                rodada_automatica(args, log)
        except rotina.JaEmExecucao:
            # A janela aberta já mantém a lista em dia: não é um erro para avisar.
            log.info("busca agendada dispensada: outra busca em andamento há mais de %s s", ESPERA_AUTO)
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
                                                    "--limite", str(LIMITE_PADRAO_NICHOS), "--paginas", str(PAGINAS_PADRAO)])
    print(f"Pronto: {len(criadas)} atualização(ões) por dia. As ofertas aparecem sozinhas no painel e um "
          "aviso surge no canto da tela quando houver oferta verificada nova. Nada é postado. "
          "O computador precisa estar ligado nesses horários.")


def principal(argv=None):
    configurar_saida()
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--conferir":
        return precificacao.main(argv[1:], prog="QT_Radar.exe --conferir")
    interativo = not argv and sys.stdin is not None and sys.stdin.isatty()
    codigo_saida = 0
    with contextlib.suppress(OSError):  # sem registro em arquivo, o programa segue
        rotina.configurar_log(rotina.pasta_dados())
    while True:
        try:
            acao = menu() if interativo else argv
            if interativo and acao == []:
                return 0
            if acao is not None:
                executar(acao, interativo)
        except EOFError:
            return 1
        except (KeyboardInterrupt, Cancelada):
            print("\nConsulta interrompida.")
            codigo_saida = 1
        except (Parar, OSError, ValueError, csv.Error) as e:
            rotina.log().error("interrompido: %s", e)
            print("Consulta interrompida:", rotina.limpar(str(e)), file=sys.stderr)
            print("Antes de usar resultados anteriores, confira a data do relatório.", file=sys.stderr)
            codigo_saida = 1
        finally:
            rotina.esquecer_segredos()
        if not interativo:
            return codigo_saida
        print("\nVoltando ao menu. Use 0 para sair.\n")


if __name__ == "__main__":
    sys.exit(principal())
