"""Conferência pontual de uma oferta. Não consulta lojas nem persiste informações.

No Python os valores monetários estão em centavos. Na linha de comando use reais.
O veredito considera só o preço. Estoque, vendedor e link exigem análise separada.
"""

import argparse
import re
from dataclasses import dataclass


def _valor(nome: str, valor: int, piso: int = 0) -> None:
    if not isinstance(valor, int) or isinstance(valor, bool) or valor < piso:
        raise ValueError(f"{nome} inválido. Use um inteiro a partir de {piso}.")


@dataclass(frozen=True)
class Cupom:
    """Use uma modalidade. Cada 100 pontos-base equivalem a 1%."""

    codigo: str
    percentual_bp: int | None = None
    fixo: int | None = None
    ja_aplicado: bool = False
    minimo: int = 0
    teto: int | None = None
    acima: bool = False

    def __post_init__(self):
        if not isinstance(self.codigo, str) or not self.codigo.strip():
            raise ValueError("Identifique o cupom.")
        if not isinstance(self.ja_aplicado, bool) or not isinstance(self.acima, bool):
            raise ValueError("Use valores booleanos nas opções do cupom.")
        if sum((self.percentual_bp is not None, self.fixo is not None, self.ja_aplicado)) != 1:
            raise ValueError("Escolha só uma modalidade de cupom. Use percentual, fixo ou já aplicado.")
        _valor("Mínimo", self.minimo)
        if self.acima and not self.minimo:
            raise ValueError("Indique o mínimo para a condição acima de.")
        if self.ja_aplicado and (self.minimo or self.teto is not None):
            raise ValueError("Para avaliar mínimo ou teto, informe o preço anterior ao cupom.")
        if self.teto is not None:
            _valor("Teto", self.teto, 1)
        if self.fixo is not None:
            _valor("Desconto fixo", self.fixo, 1)
        if self.percentual_bp is not None:
            _valor("Percentual", self.percentual_bp, 1)
            if self.percentual_bp > 10000:
                raise ValueError("O percentual máximo é 100%.")

    def desconto(self, base: int) -> int:
        """Aplica o mínimo ao item sem frete. Arredonda meio centavo para cima."""
        _valor("Preço", base, 1)
        if self.ja_aplicado or base < self.minimo or (self.acima and base == self.minimo):
            return 0
        valor = self.fixo if self.fixo is not None else (base * self.percentual_bp + 5000) // 10000
        return min(valor, self.teto) if self.teto is not None else valor


@dataclass(frozen=True)
class Resultado:
    estado: str
    desconto_extra: int
    estimado: int | None
    total: int | None
    referencia: int | None
    economia: int | None
    motivos: tuple[str, ...]


def conferir(
    *, preco: int, frete: int | None = None, fantasma: int = 0,
    cupom: Cupom | None = None, validado: bool = False, total: int | None = None,
    mediana: int | None = None, concorrente: int | None = None, comparavel: bool = False,
) -> Resultado:
    """Compare totais com entrega da mesma variante, quantidade, forma de pagamento e CEP.

    O ajuste fantasma desfaz um benefício pessoal antes de simular o cupom.
    O total confirmado já inclui frete e desconto e nunca é recalculado.
    """
    _valor("Preço", preco, 1)
    _valor("Ajuste fantasma", fantasma)
    if frete is not None:
        _valor("Frete", frete)
    for nome, v in (("Total", total), ("Histórico", mediana), ("Concorrente", concorrente)):
        if v is not None:
            _valor(nome, v, 1)
    if not isinstance(validado, bool) or not isinstance(comparavel, bool):
        raise ValueError("Confirme as condições com valores booleanos.")
    if validado and cupom is None:
        raise ValueError("Identifique o cupom validado.")

    pendencias = []
    base = preco + fantasma
    desconto = cupom.desconto(base) if cupom else 0
    if cupom:
        if not cupom.ja_aplicado and not desconto:
            pendencias.append("Confira o mínimo e o desconto do cupom. O frete não conta para o mínimo.")
        if not validado:
            pendencias.append("Confirme o cupom neste produto no carrinho.")
    if desconto >= base:
        pendencias.append("O desconto deixa o item sem valor positivo. Confira as regras.")
    if frete is None:
        pendencias.append("Informe o frete. Use 0 se a entrega for grátis.")
    estimado = base - desconto + frete if frete is not None and desconto < base else None
    if total is None:
        pendencias.append("Confirme o total no carrinho com frete e desconto.")
    elif estimado is not None and estimado != total:
        pendencias.append("O carrinho difere do cálculo. Confira variação, desconto já aplicado e frete.")
    if not comparavel:
        pendencias.append("Confirme a mesma variante, quantidade, forma de pagamento e CEP.")
    if mediana is None or concorrente is None:
        pendencias.append("Informe a mediana histórica e o preço concorrente, ambos com entrega.")
    referencia = min(mediana, concorrente) if comparavel and mediana and concorrente else None
    if pendencias:
        return Resultado("REVISAR", desconto, estimado, total, referencia, None, tuple(pendencias))

    economia = referencia - total
    if economia * 10 >= referencia:
        estado, motivo = "PREÇO COMPETITIVO", "Economia de pelo menos 10% sobre a menor referência."
    elif economia > 0:
        estado, motivo = "NÃO COMPENSA", "Economia inferior a 10% sobre a menor referência."
    else:
        estado, motivo = "NÃO COMPENSA", "Sem economia sobre a menor referência."
    return Resultado(estado, desconto, estimado, total, referencia, economia, (motivo,))


def _centavos(entrada: str) -> int:
    # Rejeita precisão ambígua, notação científica e valores não finitos.
    s = entrada.strip()
    if re.fullmatch(r"[1-9][0-9]{0,2}(?:\.[0-9]{3})+,[0-9]{1,2}", s):
        s = s.replace(".", "")
    if not re.fullmatch(r"[0-9]{1,12}(?:[.,][0-9]{1,2})?", s):
        raise argparse.ArgumentTypeError("use um valor como 249,90")
    inteiro, _, fracao = s.replace(",", ".").partition(".")
    return int(inteiro) * 100 + int(fracao.ljust(2, "0"))


def _brl(v: int) -> str:
    reais, centavos = divmod(abs(v), 100)
    return ("-" if v < 0 else "") + "R$ " + f"{reais:,}".replace(",", ".") + f",{centavos:02d}"


def main(argv=None, *, prog: str | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Confira uma oferta por vez. Use valores em reais, como 249,90.",
        allow_abbrev=False, add_help=False,
    )
    parser.add_argument("-h", "--help", "--ajuda", action="help", help="mostrar esta ajuda")
    parser.add_argument("--preco", type=_centavos, required=True, help="preço do item antes do cupom")
    parser.add_argument("--fantasma", type=_centavos, default=0, help="valor pessoal a somar ao preço")
    parser.add_argument("--frete", type=_centavos, help="frete real, inclusive se for zero")
    parser.add_argument("--total", type=_centavos, help="total atual do carrinho com frete e descontos")
    parser.add_argument("--mediana", type=_centavos, help="mediana histórica com entrega")
    parser.add_argument("--concorrente", type=_centavos, help="menor concorrente confiável com entrega")
    parser.add_argument("--comparavel", action="store_true", help="mesma variante, quantidade, pagamento e CEP")
    parser.add_argument("--cupom", help="código para esta oferta")
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument("--percentual", type=_centavos, help="use 10 para dez por cento")
    modos.add_argument("--fixo", type=_centavos, help="desconto fixo")
    modos.add_argument("--ja-aplicado", action="store_true", help="o preço já inclui o cupom")
    parser.add_argument("--minimo", type=_centavos, default=0, help="mínimo sem frete, inclusive")
    parser.add_argument("--acima", action="store_true", help="exigir valor superior ao mínimo")
    parser.add_argument("--teto", type=_centavos, help="limite do desconto em reais")
    parser.add_argument("--validado", action="store_true", help="cupom confirmado no carrinho")
    a = parser.parse_args(argv)
    cupom = None
    try:
        if a.cupom is not None:
            cupom = Cupom(a.cupom, percentual_bp=a.percentual, fixo=a.fixo, ja_aplicado=a.ja_aplicado,
                          minimo=a.minimo, teto=a.teto, acima=a.acima)
        elif (a.percentual is not None or a.fixo is not None or a.ja_aplicado
              or a.minimo or a.teto is not None or a.acima):
            parser.error("Informe --cupom com o código.")
        r = conferir(preco=a.preco, frete=a.frete, fantasma=a.fantasma, total=a.total,
                     mediana=a.mediana, concorrente=a.concorrente, comparavel=a.comparavel,
                     cupom=cupom, validado=a.validado)
    except ValueError as e:
        parser.error(str(e))
    print(r.estado)
    for titulo, valor in (("Desconto adicional estimado", r.desconto_extra),
                          ("Projeção com entrega", r.estimado), ("Carrinho informado", r.total),
                          ("Menor referência", r.referencia), ("Economia", r.economia)):
        if valor is not None:
            print(titulo, _brl(valor))
    for motivo in r.motivos:
        print("-", motivo)
    print("Avaliação só de preço. Confira vendedor, estoque e link antes de divulgar.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
