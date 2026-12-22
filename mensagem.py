"""Texto neutro do cartão e a marca de "Já postei". Sem Qt e sem rede.

O texto só diz o que a consulta trouxe: nome, preço, nota, vendas e link. Não afirma que a oferta
é boa nem cita o desconto anunciado pela loja. A conferência completa (total, frete, concorrente)
continua no painel HTML, o único que classifica uma oferta como POSTA.
"""

from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import time
from urllib.parse import unquote, urlsplit

import qt_radar as qt
from painel_web import AVISO

VALIDADE_MIN, ABERTURA_MIN, POSTADO_DIAS = 30, 15, 7
ARQUIVO_POSTADOS = "postados.json"
NIVEIS = ("verificada", "provavel")
_PROIBIDO_NO_LINK = re.compile(r"[\s\\<>\"'|]")
_LINK_SENSIVEL = re.compile(r"checkout|access_token|refresh_token|session_id|password|redirect_uri", re.I)
_URL_NO_NOME = re.compile(r"(?:https?://|www\.)\S*", re.I)
# "70% OFF", "50% de desconto", "queda de preço": promessa da loja, não característica do produto.
_PROMESSA_NO_NOME = re.compile(
    r"[\[(]?\s*(?:at[ée]\s+)?-?\s*\d{1,2}\s*%\s*(?:off\b|(?:de\s+)?desc(?:onto)?\b\.?)\s*[\])]?|\bqueda de pre[çc]o\b", re.I)

__all__ = ["ABERTURA_MIN", "AVISO", "POSTADO_DIAS", "VALIDADE_MIN", "assinatura", "gravados", "impedimento",
           "instante", "ler_postados", "marcar_postado", "recentes", "texto"]


# ------------------------------------------------------------ leitura do item

def _nivel(x):
    return str(qt.objeto(x.get("confianca")).get("nivel") or "")


def _preco(x):
    v = x.get("preco")
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def _nome(x):
    """O nome em uma linha, sem caracteres invisíveis, endereço ou promessa de desconto da loja."""
    limpo = "".join(c if c.isprintable() or c == "\u200d" else " " for c in str(x.get("nome") or ""))
    limpo = _PROMESSA_NO_NOME.sub(" ", _URL_NO_NOME.sub(" ", limpo))
    return re.sub(r"^[\s|\-–,!:]+|[\s|\-–,:]+$", "", " ".join(limpo.split()))


def _link(x):
    """O link de afiliado devolvido pela Shopee, ou vazio. Mesmas regras do painel HTML."""
    v = x.get("link")
    if x.get("afiliado") is not True or not isinstance(v, str) or len(v) > 2048:
        return ""
    if _PROIBIDO_NO_LINK.search(v) or not qt.link_shopee(v) or urlsplit(v).path in ("", "/"):
        return ""
    return "" if _LINK_SENSIVEL.search(unquote(v)) else v


def instante(v):
    """Data com fuso. Sem fuso: a de texto é de Brasília (motor), a do Python é a do computador."""
    if isinstance(v, datetime):
        return v if v.tzinfo else v.astimezone()
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=qt.FUSO)


def _vale(quando, agora, minutos):
    """Menos de `minutos` atrás. Data no futuro conta como vencida.

    Menos de 1 s à frente é a mesma hora lida em dois momentos, não relógio errado."""
    return quando is not None and timedelta(seconds=-1) < agora - quando < timedelta(minutes=minutos)


# ------------------------------------------------------------------- copiar

def assinatura(x: dict) -> str:
    """Identifica o que será copiado. Muda com id, preço, variação, link ou nível; não com a hora."""
    return json.dumps([str(x.get("id") or ""), x.get("preco"), bool(x.get("variantes")),
                       str(x.get("link") or ""), _nivel(x)], ensure_ascii=False, default=str)


def impedimento(x: dict, agora: datetime, abertura: dict | None = None) -> str:
    """Motivo para não copiar, pronto para a dica do botão. Vazio: pode copiar."""
    agora = instante(agora)
    nivel = _nivel(x)
    if nivel not in NIVEIS:
        return "Oferta suspeita. O texto não é liberado." if nivel == "suspeita" else "Oferta sem avaliação."
    if not _nome(x) or _preco(x) is None:
        return "Faltam o nome ou o preço."
    if not _link(x):
        return "Sem link de afiliado da Shopee."
    if x.get("vendedor_aprovado") is not True:
        return "Nota do vendedor pendente."
    if not _vale(instante(x.get("visto")), agora, VALIDADE_MIN):
        return f"Preço visto há mais de {VALIDADE_MIN} min. Clique em Abrir para atualizar."
    if not isinstance(abertura, dict) or not abertura.get("assinatura"):
        return "Abra a oferta antes de copiar."
    if abertura["assinatura"] != assinatura(x):
        return "O preço ou o link mudou. Abra a oferta de novo."
    if not _vale(instante(abertura.get("quando")), agora, ABERTURA_MIN):
        return f"Você abriu há mais de {ABERTURA_MIN} min. Abra a oferta de novo."
    return ""


def _linha_preco(x, preco):
    if x.get("variantes"):
        return "💰 a partir de R$ " + _reais(preco)
    base = x.get("base")
    if _nivel(x) == "verificada" and isinstance(base, int) and base > preco:
        return f"💰 R$ {_reais(preco)} · costuma sair R$ {_reais(base)}"
    return "💰 R$ " + _reais(preco)


def _reais(n):
    return f"{n // 100:,}".replace(",", ".") + f",{n % 100:02d}"


def _linha_avaliacao(x):
    nota = str(x.get("nota_txt") or "").strip()
    nota = nota if re.fullmatch(r"[1-5](?:[.,][0-9])?", nota) else ""
    vendas = x.get("vendas")
    n = vendas if isinstance(vendas, int) and not isinstance(vendas, bool) and vendas > 0 else 0
    vendidos = f"{n:,}".replace(",", ".") + (" vendido" if n == 1 else " vendidos") if n else ""
    if nota:
        return "⭐ " + " · ".join(filter(None, (nota.replace(".", ","), vendidos)))
    return "📦 " + vendidos if vendidos else ""


def texto(x: dict) -> str:
    """Mensagem pronta para colar. ValueError se faltar nome, preço, link válido ou nível permitido."""
    nome, preco, link = _nome(x), _preco(x), _link(x)
    if _nivel(x) not in NIVEIS:
        raise ValueError("Oferta fora dos níveis permitidos.")
    if not nome or preco is None:
        raise ValueError("Faltam o nome ou o preço da oferta.")
    if not link:
        raise ValueError("Sem link de afiliado da Shopee.")
    linhas = ["🛍️ " + nome, _linha_preco(x, preco), _linha_avaliacao(x), "🛒 " + link]
    return "\n".join([linha for linha in linhas if linha] + ["", AVISO])


# ---------------------------------------------------------------- Já postei

def _carregar(caminho):
    """Itens gravados. {} se o arquivo não existe ou está ruim; OSError se não deu para ler agora."""
    for tentativa in range(3):
        try:
            itens = qt.objeto(json.loads(caminho.read_text(encoding="utf-8"))).get("itens")
            return qt.objeto(itens)
        except FileNotFoundError:
            return {}
        except OSError:
            if tentativa == 2:
                raise
            time.sleep(0.05)
        except ValueError:
            return {}


def recentes(itens, agora):
    """Os dos últimos 7 dias. Um dia de folga para relógio que foi atrasado depois da marca."""
    limite, folga = timedelta(days=POSTADO_DIAS), timedelta(days=-1)
    validos = {}
    for chave, v in itens.items():
        quando = instante(v)
        if quando is not None and folga <= agora - quando < limite:
            validos[str(chave)] = str(v)
    return validos


def gravados(pasta: Path, agora: datetime | None = None) -> dict[str, str]:
    """{id: data ISO} do que ele marcou nos últimos 7 dias. OSError se o arquivo estiver preso agora."""
    return recentes(_carregar(Path(pasta) / ARQUIVO_POSTADOS), instante(agora or datetime.now(qt.FUSO)))


def ler_postados(pasta: Path, agora: datetime | None = None) -> dict[str, str]:
    """O mesmo de gravados, para a tela: arquivo preso vale como vazio. pasta é <saida>/Shopee."""
    try:
        return gravados(pasta, agora)
    except OSError:
        return {}


def marcar_postado(pasta: Path, item_id: str, agora: datetime | None = None, desfazer: bool = False) -> bool:
    """Marca (ou desmarca) um item. True se ficou gravado. Nada é enviado: é só uma anotação local."""
    item_id = str(item_id or "").strip()
    if not item_id:
        return False
    agora = instante(agora or datetime.now(qt.FUSO))
    caminho = Path(pasta) / ARQUIVO_POSTADOS
    try:
        itens = recentes(_carregar(caminho), agora)
        if desfazer:
            itens.pop(item_id, None)
        else:
            itens[item_id] = agora.isoformat(timespec="seconds")
        caminho.parent.mkdir(parents=True, exist_ok=True)
        qt.gravar(caminho, json.dumps({"versao": 1, "itens": itens}, ensure_ascii=False))
        return True
    except OSError:
        return False
