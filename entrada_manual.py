"""Lista de anúncios conferidos no Mercado Livre, sem conta de desenvolvedor.

Copie docs/Modelo_ML.csv e salve a cópia em CSV UTF-8 separado por ponto e vírgula.
Preencha uma linha por anúncio novo, com o ID MLB do anúncio e o ID numérico do
vendedor. Escolha uma variante, como 220V-preta, e mantenha o mesmo texto nas
próximas conferências. Use unica se o anúncio só tem uma opção.

Informe o preço em reais antes do cupom e sem frete, como 249,90. Escreva sim em
estoque e loja_oficial_conferida somente após verificar ambos na página. Copie o
link HTTPS direto do anúncio, sem parâmetros ou fragmentos. Em conferido_em use a
hora de Brasília em DD/MM/AAAA HH:MM, por exemplo 20/12/2026 15:20. A conferência
vale por 30 minutos. Esta leitura local depende dos dados informados pelo operador.
O link do anúncio ainda precisa de conversão no programa de afiliados.
"""

import csv
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

COLUNAS = (
    "id", "variante", "loja_id", "loja", "nome", "preco_sem_cupom",
    "estoque", "loja_oficial_conferida", "link", "conferido_em",
)
BRT = timezone(timedelta(hours=-3))
VALIDADE = timedelta(minutes=30)
DOMINIOS = {"produto.mercadolivre.com.br", "www.mercadolivre.com.br", "mercadolivre.com.br"}


def _link(url, codigo):
    try:
        partes = urlsplit(url)
    except ValueError:
        raise ValueError("link de anúncio inválido.") from None
    if (partes.scheme != "https" or partes.netloc.lower() not in DOMINIOS
            or "?" in url or "#" in url or len(url) > 1024
            or not re.fullmatch(rf"/MLB-?{codigo}(?:-[\w-]+)?/?", partes.path)
            or re.search(r"(?i)(checkout|access_token|refresh_token|session_id)", partes.path)):
        raise ValueError("use o link HTTPS do mesmo anúncio MLB, sem parâmetros, login ou página de catálogo.")
    return url


def _centavos(valor):
    if not re.fullmatch(r"(?:[0-9]{1,7}(?:[.,][0-9]{1,2})?|[0-9]{1,3}(?:\.[0-9]{3}){1,2},[0-9]{2})", valor):
        raise ValueError("preco_sem_cupom deve estar em reais, como 249,90 ou 1.249,90.")
    if "," in valor:
        valor = valor.replace(".", "").replace(",", ".")
    reais, _, centavos = valor.partition(".")
    preco = int(reais) * 100 + int(centavos.ljust(2, "0"))
    if not 1 <= preco <= 999_999_999:
        raise ValueError("preco_sem_cupom fora do intervalo de R$ 0,01 a R$ 9.999.999,99.")
    return preco


def _horario(texto, agora):
    formato = "%d/%m/%Y %H:%M"
    try:
        quando = datetime.strptime(texto, formato).replace(tzinfo=BRT)
    except ValueError:
        raise ValueError("informe conferido_em em DD/MM/AAAA HH:MM, horário de Brasília.") from None
    if quando.strftime(formato) != texto:
        raise ValueError("use dois dígitos para dia, mês, hora e minuto em conferido_em.")
    if quando > agora:
        raise ValueError("conferido_em está no futuro. Confira o relógio e o horário de Brasília.")
    if agora - quando > VALIDADE:
        raise ValueError("conferência vencida. Confira a oferta de novo e atualize conferido_em.")
    return quando.isoformat(timespec="minutes")


def _produto(linha, agora):
    if len(linha) != len(COLUNAS):
        raise ValueError("a quantidade de colunas diverge do modelo.")
    if any(not campo.isprintable() for campo in linha):
        raise ValueError("remova quebras de linha, tabulações e caracteres invisíveis.")
    dados = dict(zip(COLUNAS, (campo.strip() for campo in linha), strict=True))
    for nome, valor in dados.items():
        if not valor:
            raise ValueError(f"preencha {nome}.")
        if valor.startswith(("=", "+", "-", "@")) or ";" in valor:
            raise ValueError(f"use texto simples em {nome}.")
    codigo = re.fullmatch(r"MLB-?([1-9][0-9]{0,19})", dados["id"].upper())
    if not codigo:
        raise ValueError("informe o ID do anúncio com o prefixo MLB.")
    iid = "MLB" + codigo[1]
    sid = dados["loja_id"]
    if not re.fullmatch(r"[1-9][0-9]{0,19}", sid):
        raise ValueError("loja_id deve conter o ID numérico do vendedor.")
    variante = " ".join(dados["variante"].split())
    if not re.fullmatch(r"[\w][\w .+/-]{0,79}", variante):
        raise ValueError("informe a opção exata em variante ou escreva unica.")
    if len(dados["nome"]) > 300 or len(dados["loja"]) > 120:
        raise ValueError("use até 300 caracteres em nome e 120 em loja.")
    for campo in ("estoque", "loja_oficial_conferida"):
        if dados[campo].casefold() != "sim":
            raise ValueError(f"{campo} exige confirmação com sim. Remova a oferta se não puder confirmar.")
    return {
        "id": iid, "chave": f"manual:{iid}:{sid}:{variante.casefold()}",
        "nome": dados["nome"], "variante": variante, "preco": _centavos(dados["preco_sem_cupom"]),
        "loja": dados["loja"], "loja_id": sid, "tipo_loja": 1,
        "link": _link(dados["link"], codigo[1]), "afiliado": False,
        "origem_manual": True, "manual_em": _horario(dados["conferido_em"], agora),
    }


def ler_ml(caminho, agora=None):
    """Valida o lote inteiro. Retorna os argumentos de novo_produto ou levanta ValueError."""
    if agora is None:
        agora = datetime.now(BRT)
    elif not isinstance(agora, datetime) or agora.utcoffset() is None:
        raise ValueError("informe uma data com fuso horário em agora.")
    agora = agora.astimezone(BRT)
    arquivo = Path(caminho)
    itens, vistos = [], set()
    try:
        if not arquivo.is_file() or arquivo.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("selecione um arquivo CSV existente de até 4 MB.")
        with arquivo.open(encoding="utf-8-sig", newline="") as entrada:
            leitor = csv.reader(entrada, delimiter=";", strict=True)
            if tuple(next(leitor, [])) != COLUNAS:
                raise ValueError("use o cabeçalho de docs/Modelo_ML.csv, com ponto e vírgula.")
            for linha in leitor:
                if not linha:
                    continue
                try:
                    produto = _produto(linha, agora)
                    if produto["id"] in vistos:
                        raise ValueError("anúncio repetido. Mantenha somente a variante escolhida.")
                except ValueError as erro:
                    raise ValueError(f"Linha {leitor.line_num} — {erro}") from None
                vistos.add(produto["id"])
                itens.append(produto)
    except (OSError, UnicodeError, csv.Error):
        raise ValueError("não consegui ler a lista. Confira o acesso e salve como CSV UTF-8.") from None
    if not itens:
        raise ValueError("a lista está vazia. Adicione pelo menos um anúncio conferido.")
    return itens
