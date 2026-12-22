"""Operações do aplicativo. Rede e agendamentos rodam fora da interface.

Tarefa: uma ação pedida por ele (buscar, testar, agenda), uma por vez.
Vigia: o radar automático. Olha um tema por vez enquanto a janela está aberta.
"""

import contextlib
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Signal

import qt_radar as qt
import rotina

GRUPOS = {
    "Eletros": ("air fryer", "geladeira", "micro-ondas", "cafeteira", "liquidificador"),
    "Tecnologia": ("fone bluetooth", "smartwatch", "monitor", "ssd", "carregador turbo"),
    "Casa": ("aspirador robô", "ventilador", "jogo de panelas", "organizador"),
    "Games": ("controle ps5", "mouse gamer", "teclado mecânico"),
    "Beleza": ("secador de cabelo", "escova secadora", "perfume"),
}
CANAIS = {
    "Shopee": "Shopee",
    "MercadoLivre": "Mercado Livre",
    "MercadoLivreManual": "Mercado Livre • CSV",
    "Demonstracao/Shopee": "Demonstração",
}
ESPERA_TRAVA = 30          # segundos que uma busca dele espera a visita automática soltar a trava

# Ritmo do Vigia, em segundos. O intervalo entre temas é do motor (qt.espera_do_ciclo).
PAUSA_VISITAS = 5          # nunca menos que isto entre duas visitas, diga o que disser o motor
ESPERA_OCUPADO = 60        # outra janela ou a busca agendada está usando a Shopee
ESPERA_ERRO = 120          # exceção inesperada
ESPERA_LIMITE = 900        # a Shopee pediu para parar e o motor pode não ter conseguido gravar isso
ESPERA_CONTA = 30          # de quanto em quanto tempo procurar a conta cadastrada
PRAZO_CONFERIR = 60        # ele clicou em Abrir: resposta garantida neste prazo
TRAVA_CONFERIR = 20        # parte do prazo que pode ser gasta esperando a trava
FATIA = 5                  # acorda para notar que o computador voltou da suspensão


def temas(valor):
    lista = {}
    for item in re.split("[,;\n]", valor):
        nome = " ".join(item.split())
        if len(nome) > 60:
            raise ValueError("Cada tema pode ter até 60 caracteres. Separe os produtos com vírgulas.")
        if nome:
            lista.setdefault(nome.casefold(), nome)
    if not 1 <= len(lista) <= 20:
        raise ValueError("Informe de 1 a 20 termos, separados por vírgulas.")
    return list(lista.values())


def tem_shopee():
    return bool(
        (os.environ.get("SHOPEE_APP_ID") and os.environ.get("SHOPEE_APP_SECRET"))
        or (qt.cofre_disponivel() and qt.caminho_cofre().is_file())
    )


def local(pasta, canal):
    return Path(pasta) / canal / "Radar.html"


def ler_painel(pasta, canal):
    """Apenas dados já produzidos pelo próprio programa, sem carregar HTML na janela."""
    arquivo = local(pasta, canal)
    if not arquivo.is_file():
        return None
    try:
        s = arquivo.read_text(encoding="utf-8")
        conteudo = json.loads(s.split('id="dados">', 1)[1].split("</script>", 1)[0])
        itens = [
            x
            for x in conteudo["itens"]
            if isinstance(x, dict)
            and x.get("atual", True)
            and qt.objeto(x.get("confianca")).get("nivel") in ("verificada", "provavel")
        ]
        data = datetime.fromtimestamp(arquivo.stat().st_mtime, qt.FUSO)
        return {
            "nome": CANAIS[canal],
            "arquivo": arquivo,
            "itens": itens,
            "data": data,
            "verificadas": sum(x["confianca"]["nivel"] == "verificada" for x in itens),
        }
    except (OSError, KeyError, IndexError, ValueError, TypeError):
        return None


def mensagem_fim(r):
    qtd = r["total"] - r["suspeitas"]
    n = r["priorizar"]
    texto = f"{qtd} para revisar   ·   {n} com queda verificada   ·   {r['suspeitas']} suspeitas"
    if r.get("parcial"):
        codigo = any("10000" in m for m, _ in r["motivos"])
        d = r.get("diagnostico", [])
        if codigo and d and all(ok for _, ok, _ in d):
            return (
                "Busca incompleta  ·  Shopee 10000",
                f"Os {len(d)} testes básicos passaram. Tente um produto específico, como air fryer ou geladeira.",
                "aviso",
            )
        if qtd:
            return "Resultado parcial", texto, "aviso"
        return (
            "A busca foi interrompida",
            next((m for m, _ in r["motivos"] if "10000" in m), "Confira os detalhes e tente novamente."),
            "aviso",
        )
    if not qtd:
        return (
            "Nenhuma oferta passou pelos filtros",
            "Ajuste o tema ou confira os motivos em Detalhes.",
            "aviso",
        )
    if r.get("compacta"):
        return (
            "Consulta reduzida concluída",
            texto + ". A ordenação por comissão pode estar indisponível.",
            "ok",
        )
    return "Busca concluída", texto, "ok"


def criar_cliente(loja, credenciais=None):
    if loja == "shopee":
        if credenciais:
            usuario, segredo, guardar = credenciais
            origem = "digitado"
        else:
            guardar = False
            usuario, segredo = os.getenv("SHOPEE_APP_ID", ""), os.getenv("SHOPEE_APP_SECRET", "")
            origem = "ambiente"
            if not (usuario and segredo):
                usuario, segredo = qt.cofre_ler() or ("", "")
                origem = "salvo"
            if not usuario or not segredo:
                raise qt.Parar("Abra Conexões e cadastre o AppID e a senha da Shopee.")
        rotina.registrar_segredo(usuario)
        rotina.registrar_segredo(segredo)
        api = qt.Shopee(usuario, segredo)
        api.salvar = guardar and qt.cofre_disponivel()
        api.origem = origem
        return api
    token = (credenciais or [""])[0] or os.getenv("ML_ACCESS_TOKEN", "")
    rotina.registrar_segredo(token)
    return qt.MercadoLivre(token)


class Tarefa(QThread):
    progresso = Signal(str)

    def __init__(self, dados, acesso=None, parent=None):
        super().__init__(parent)
        self.dados = dados
        self.acesso = acesso
        self.parar = threading.Event()
        self.resultado = {}

    def informar(self, msg):
        if self.parar.is_set():
            raise qt.Cancelada()
        self.progresso.emit(rotina.limpar(msg, True))

    def run(self):
        # O escopo mantém a máscara desta tarefa e, no fim, só esquece os segredos dela.
        with rotina.escopo_segredos():
            try:
                self.resultado = self.executar()
            except qt.Cancelada:
                self.resultado = self._cancelada()
            except (qt.Parar, qt.SemDados, qt.Interromper, OSError, ValueError, RuntimeError) as e:
                if isinstance(e, rotina.JaEmExecucao) and self.parar.is_set():
                    self.resultado = self._cancelada()  # desistiu enquanto esperava a trava
                    return
                msg = rotina.limpar(str(e), True).replace("use a opção 5 do menu", "abra Conexões")
                rotina.log().warning("Operação interrompida (%s) %s", self.dados["modo"], msg)
                self.resultado = {"status": ("Não foi possível concluir", msg[:350], "aviso")}
            except (Exception, SystemExit) as e:
                rotina.log().error("Falha da interface em %s (%s)", self.dados["modo"], type(e).__name__)
                self.resultado = {
                    "status": ("A operação foi interrompida", "Confira os dados e tente novamente.", "aviso")
                }
            finally:
                self.acesso = None

    @staticmethod
    def _cancelada():
        return {"status": ("Busca cancelada", "Escolha outro tema quando quiser.", "normal")}

    def executar(self):
        d = self.dados
        modo = d["modo"]
        if modo.startswith("agenda"):
            if modo == "agenda_salvar":
                exe, extra = rotina.programa_atual()
                rotina.agendar(
                    exe,
                    d["horas"],
                    [*extra, "--auto", "--loja", "shopee", "--historico", "--limite", "20", "--paginas", "2"],
                )
            elif modo == "agenda_remover":
                rotina.desagendar()
            lista = [a["horario"] for a in rotina.listar_agendamentos() if a.get("horario")]
            return {
                "agenda": lista,
                "status": (
                    "Horários consultados" if modo == "agenda" else "Agenda atualizada",
                    ", ".join(lista) if lista else "Nenhum horário cadastrado.",
                    "ok",
                ),
            }
        self.informar("Preparando a consulta…")
        with rotina.trava(rotina.pasta_dados(), espera=ESPERA_TRAVA, cancelar=self.parar):
            api = None
            if modo not in ("demo", "csv"):
                api = criar_cliente(d["loja"], self.acesso)
                api.cancelamento = self.parar
                api.informar = self.informar
            if modo == "diagnostico":
                diag = qt.diagnostico(api, mostrar=False)
                self.informar("Concluindo diagnóstico…")
                ok = sum(bool(v) for _, v, _ in diag)
                bom = ok == len(qt.SONDAS)
                aviso = f"{ok} de {len(qt.SONDAS)} testes passaram. " + (
                    "Agora você pode pesquisar produtos." if bom else "Confira cada etapa em Detalhes."
                )
                if self.acesso and self.acesso[2] and not api.salvar and not tem_shopee():
                    aviso += " Não foi possível salvar o acesso."
                return {
                    "status": (
                        "Shopee respondeu" if bom else "Verifique a conexão",
                        aviso,
                        "ok" if bom else "aviso",
                    ),
                    "detalhes": [
                        f"{'OK' if v else 'Erro'} • {nome} — {rotina.limpar(detalhe)}"
                        for nome, v, detalhe in diag
                    ],
                }
            argv = ["--saida", str(d["saida"])]
            if modo == "csv":
                argv.extend(["--lista-ml", d["csv"]])
                canal = "MercadoLivreManual"
            elif modo == "demo":
                argv.append("--demo")
                api = qt.shopee_simular
                canal = "Demonstracao/Shopee"
            else:
                shopee = d["loja"] == "shopee"
                canal = "Shopee" if shopee else "MercadoLivre"
                argv.extend(["--loja", d["loja"], "--historico", "--piso", str(d["piso"])])
                if shopee:
                    argv.extend(
                        [
                            "--nota",
                            str(d["nota"]),
                            "--vendas",
                            str(d["vendas"]),
                            "--paginas",
                            str(d["paginas"]),
                            "--limite",
                            "20",
                        ]
                    )
                    if d["comissao"]:
                        argv.append("--maior-comissao")
                for palavra in d["temas"]:
                    argv.extend(["--tema", palavra])
            args = qt.ler_argumentos(argv)
            args.progresso = self.informar
            qt.rodada(api, args)
            r = args.resumo
            detalhes = [f"{n} × {rotina.limpar(m)}" for m, n in r["motivos"]]
            detalhes += [
                f"{'OK' if v else 'Erro'} • {nome} — {rotina.limpar(t)}" for nome, v, t in r["diagnostico"]
            ]
            status = (
                mensagem_fim(r)
                if modo != "demo"
                else ("Demonstração pronta", "3 exemplos fictícios. Nenhum link de compra está ativo.", "ok")
            )
            return {"status": status, "detalhes": detalhes, "canal": canal}


def _sem_resposta(motivo):
    return {"resultado": "sem_resposta", "preco_antes": None, "preco": None, "item": None, "motivo": motivo}


def _sem_segredos(r):
    """Retorno do motor com os textos de erro já mascarados, enquanto os segredos estão registrados."""
    if not isinstance(r, dict):
        raise TypeError("retorno inesperado do motor")
    if isinstance(r.get("erro"), dict):
        r = {**r, "erro": {**r["erro"], "mensagem": rotina.limpar(r["erro"].get("mensagem"), True)}}
    if r.get("motivo"):
        r = {**r, "motivo": rotina.limpar(r["motivo"], True)}
    return r


class Vigia(QThread):
    """Radar automático: um tema por vez, sem tocar na janela.

    Os métodos públicos são chamados pela janela, só anotam o pedido e voltam na hora. Quem
    trabalha é run(). Uma visita só começa com a trava do programa na mão, e nenhum erro encerra
    a thread: só encerrar().
    """

    estado = Signal(dict)         # toda mudança de fase
    visitou = Signal(dict)        # retorno de qt.visitar_proximo, depois de gravar
    conferiu = Signal(str, dict)  # item_id, retorno de qt.conferir_item

    def __init__(self, saida: Path, filtros: dict, parent=None):
        super().__init__(parent)
        self.saida = Path(saida)
        self.pasta = self.saida / "Shopee"
        self.relogio = lambda: datetime.now(qt.FUSO)
        self._filtros = {"piso": 50, "nota": 4.0, "vendas": 50, **(filtros or {})}
        self._aviso = threading.Condition()
        self._mudou = False       # algum método foi chamado: a thread relê tudo antes de dormir
        self._fim = False
        self._pausado = False
        self._rajada = False
        self._pedidos = {}        # item_id: prazo (monotonic), na ordem dos cliques
        self._conferindo = ""
        self._cancelar = None     # Event da consulta em curso
        self._livre_em = 0.0      # piso local entre visitas
        self._porque = ""         # motivo do piso local
        self._ultimo = {}
        self._fiscal = QTimer(self)  # responde no prazo mesmo com a thread presa numa consulta
        self._fiscal.setInterval(1000)
        self._fiscal.timeout.connect(self._fiscalizar)

    # ------------------------------------------------------ chamados da janela

    def configurar(self, filtros: dict) -> None:
        with self._aviso:
            self._filtros = {**self._filtros, **(filtros or {})}
            self._acordar()

    def agora(self) -> None:
        """Cinco visitas seguidas. Não passa por cima de uma pausa pedida pela Shopee (limite)."""
        with self._aviso:
            self._rajada = True
            if self._porque != "limite":
                self._livre_em, self._porque = 0.0, ""
            self._acordar()

    def conferir(self, item_id: str) -> None:
        """Consulta um produto antes da próxima visita. Sempre termina em `conferiu`."""
        item_id = str(item_id)
        with self._aviso:
            encerrado = self._fim
            if not encerrado:
                self._pedidos.setdefault(item_id, time.monotonic() + PRAZO_CONFERIR)
                self._acordar()
        if encerrado:
            self.conferiu.emit(item_id, _sem_resposta("O radar está sendo encerrado."))
        elif not self._fiscal.isActive():
            self._fiscal.start()

    def pausar(self) -> None:
        with self._aviso:
            self._pausado = True
            self._interromper()
            self._acordar()

    def retomar(self) -> None:
        with self._aviso:
            self._pausado = False
            self._acordar()

    def encerrar(self) -> None:
        with self._aviso:
            self._fim = True
            self._interromper()
            self._acordar()

    def _acordar(self):
        self._mudou = True
        self._ultimo = {}         # a janela chamou: a fase atual é avisada de novo, mesmo repetida
        self._aviso.notify_all()

    def _interromper(self):
        if self._cancelar is not None:
            self._cancelar.set()

    def _fiscalizar(self):
        """Roda na janela. Quem passou do prazo recebe sem_resposta agora."""
        agora = time.monotonic()
        with self._aviso:
            vencidos = [i for i, prazo in self._pedidos.items() if agora >= prazo]
            if self._conferindo in vencidos:
                self._interromper()
        for item_id in vencidos:
            self._responder(item_id, _sem_resposta("A Shopee demorou para responder."))
        with self._aviso:
            if not self._pedidos:
                self._fiscal.stop()

    # ------------------------------------------------------------- na thread

    def run(self):
        while True:
            try:
                if not self._passo():
                    break
            except (Exception, SystemExit) as e:
                rotina.log().error("Falha no radar automático (%s)", type(e).__name__)
                self._segurar(ESPERA_ERRO, "falhas")
                self._informar("esperando", "falhas", segundos=ESPERA_ERRO)
                self._dormir(ESPERA_ERRO)
        self._responder_todos("O radar está sendo encerrado.")

    def _passo(self):
        """Uma decisão: responder um clique, visitar um tema ou dormir até algo mudar."""
        with self._aviso:
            self._mudou = False
            if self._fim:
                return False
            pausado, rajada, porque = self._pausado, self._rajada, self._porque
            pedido = next(iter(self._pedidos), None)
            resta = self._livre_em - time.monotonic()
        if pausado:
            self._responder_todos("Há uma busca em andamento.")
            self._informar("pausado")
            self._dormir(None)
        elif not tem_shopee():
            self._sem_conta("Conecte a Shopee para o radar começar.")
        elif pedido is not None:
            self._conferir(pedido)
        elif rajada and (resta <= 0 or porque == "limite"):
            self._pedir_rajada()
        else:
            self._seguir_ciclo(resta, porque)
        return True

    def _seguir_ciclo(self, resta, porque):
        espera = qt.espera_do_ciclo(self.pasta)
        tema = str(espera.get("tema") or "")
        segundos, motivo = float(espera.get("segundos") or 0), str(espera.get("motivo") or "")
        if resta > segundos:
            segundos, motivo = resta, porque or motivo or "rajada"
        if segundos <= 0:
            self._visitar(tema)
            return
        fase = "ocupado" if motivo == "ocupado" else "esperando"
        self._informar(fase, "" if fase == "ocupado" else motivo, tema, segundos)
        self._dormir(segundos)

    def _visitar(self, tema):
        def visita(api, args):
            self._informar("visitando", tema=tema)
            return qt.visitar_proximo(api, args, self.pasta)

        situacao, r = self._consultar(visita)
        if situacao != "ok":
            self._nao_consultou(situacao, r)
            return
        if r.get("estado") == "limite":
            self._segurar(ESPERA_LIMITE, "limite")
        elif qt.objeto(r.get("erro")).get("codigo") == "arquivo":
            self._segurar(ESPERA_ERRO, "falhas")  # sem gravar, o motor não sabe que já visitou
        else:
            self._segurar(PAUSA_VISITAS, "")
        rotina.log().info(
            "visita %r: %s, %s novas, %s na lista, %s requisições, erro %s", r.get("tema"), r.get("estado"),
            r.get("novas"), r.get("total"), r.get("requisicoes"), qt.objeto(r.get("erro")).get("codigo"),
        )
        self.visitou.emit(r)

    def _conferir(self, item_id):
        r = _sem_resposta("Não consegui consultar agora.")
        try:
            situacao, lido = self._consultar(
                lambda api, args: qt.conferir_item(api, args, self.pasta, item_id), item_id
            )
            if situacao == "ok" and lido.get("resultado") in ("igual", "mudou", "saiu", "sem_resposta"):
                r = lido
        finally:
            self._responder(item_id, r)

    def _pedir_rajada(self):
        with self._aviso:
            self._rajada = False
        situacao, r = self._consultar(lambda api, args: qt.pedir_rajada(self.pasta, 5) or {})
        if situacao != "ok":
            with self._aviso:
                self._rajada = True  # o pedido continua valendo
            self._nao_consultou(situacao, r)

    def _nao_consultou(self, situacao, motivo):
        if situacao == "ocupado":
            self._segurar(ESPERA_OCUPADO, "ocupado")
        elif situacao == "sem_conta":
            self._sem_conta(motivo)
        elif situacao == "cancelado":
            self._segurar(PAUSA_VISITAS, "")

    def _consultar(self, chamada, item_id=""):
        """(situação, retorno) de chamada(cliente, argumentos), feita com a trava na mão.

        Situação: ok, cancelado, ocupado ou sem_conta. Fora do ok, o retorno é o motivo."""
        with self._aviso:
            if self._fim or self._pausado:
                return "cancelado", ""
            cancelar = self._cancelar = threading.Event()
            self._conferindo = item_id
        dentro = False
        try:
            with rotina.escopo_segredos():
                try:
                    api = criar_cliente("shopee")
                except qt.Parar as e:
                    return "sem_conta", rotina.limpar(str(e), True)
                api.cancelamento = cancelar
                api.informar = lambda msg: None  # sem tela para avisar; o motor insiste menos
                args = self._argumentos()
                espera = TRAVA_CONFERIR if item_id else 0
                with rotina.trava(rotina.pasta_dados(), espera=espera, cancelar=cancelar):
                    dentro = True
                    if cancelar.is_set():
                        raise qt.Cancelada()
                    self.pasta.mkdir(parents=True, exist_ok=True)
                    return "ok", _sem_segredos(chamada(api, args))
        except qt.Cancelada:
            return "cancelado", ""
        except (rotina.JaEmExecucao, PermissionError):
            if dentro:
                raise
            return ("cancelado" if cancelar.is_set() else "ocupado"), ""
        finally:
            with self._aviso:
                self._cancelar, self._conferindo = None, ""

    def _argumentos(self):
        with self._aviso:
            f = dict(self._filtros)
        argv = ["--saida", str(self.saida), "--loja", "shopee", "--historico", "--limite", "20", "--paginas", "2",
                "--piso", str(f["piso"]), "--nota", str(f["nota"]), "--vendas", str(f["vendas"])]
        if f.get("comissao"):
            argv.append("--maior-comissao")
        return qt.ler_argumentos(argv)

    def _segurar(self, segundos, porque):
        with self._aviso:
            self._livre_em, self._porque = time.monotonic() + segundos, porque

    def _sem_conta(self, mensagem):
        self._responder_todos("Conecte a Shopee para consultar o preço.")
        self._informar("sem_conta", mensagem=mensagem)
        self._dormir(ESPERA_CONTA)

    def _responder(self, item_id, r):
        """Uma resposta por clique: quem tira o pedido da lista é quem emite."""
        with self._aviso:
            meu = self._pedidos.pop(item_id, None) is not None
        if meu:
            self.conferiu.emit(item_id, r)

    def _responder_todos(self, motivo):
        with self._aviso:
            pedidos = list(self._pedidos)
        for item_id in pedidos:
            self._responder(item_id, _sem_resposta(motivo))

    def _informar(self, fase, motivo="", tema="", segundos=None, mensagem=""):
        proxima = ""
        if segundos is not None:
            proxima = (self.relogio() + timedelta(seconds=segundos)).isoformat(timespec="seconds")
        dados = {"fase": fase, "motivo": motivo, "tema": tema, "proxima": proxima, "mensagem": mensagem}
        if dados != self._ultimo:
            self._ultimo = dados
            self.estado.emit(dict(dados))

    def _dormir(self, segundos):
        """Até o prazo ou até a janela chamar algo. None: só acorda com a janela.

        Confere também o relógio de parede: na suspensão do Windows a espera da thread congela."""
        fim = None if segundos is None else time.monotonic() + segundos
        fim_parede = None if segundos is None else self.relogio() + timedelta(seconds=segundos)
        with self._aviso:
            while not self._mudou:
                if fim is None:
                    self._aviso.wait()
                    continue
                resta = fim - time.monotonic()
                if resta <= 0 or self.relogio() >= fim_parede:
                    return
                self._aviso.wait(min(resta, FATIA))


def preparar_log():
    with contextlib.suppress(OSError):
        rotina.configurar_log(rotina.pasta_dados())
