"""Testes de rotina.py. Rodar com: python -m unittest tests.test_rotina -v

Tudo que chamaria programas do Windows usa subprocess.run simulado: os testes passam
no Linux e no Windows sem criar tarefas nem mostrar avisos. Os testes contra o Windows
de verdade (classe WindowsReal) só rodam com QT_RADAR_TESTE_REAL=1 num Windows.
"""
import base64
import codecs
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import ntpath
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rotina  # noqa: E402

EXE = r"C:\Program Files\QT Radar\QT_Radar.exe"
SEGREDO = "s3gr3d0/Sup3r+X"


def concluido(stdout=b"", stderr=b"", codigo=0):
    return subprocess.CompletedProcess([], codigo, stdout, stderr)


def script_de(cmd):
    """Decodifica o -EncodedCommand (UTF-16LE em base64) de uma chamada ao PowerShell."""
    return base64.b64decode(cmd[cmd.index("-EncodedCommand") + 1]).decode("utf-16-le")


def programa(cmd):
    return ntpath.basename(cmd[0]).lower()


CSV_TAREFAS = (
    '"\\QT Radar 18h00","21/12/2026 18:00:00","Pronto"\r\n'
    '"\\QT Radar 09h30","N/D","Em execução"\r\n'
    '"\\QT Radar 18h00","22/12/2026 18:00:00","Pronto"\r\n'
    '"\\Microsoft\\Windows\\Defrag\\ScheduledDefrag","N/D","Pronto"\r\n'
    '"\\Atualização do Zé","22/12/2026 10:00:00","Desabilitado"\r\n'
    '"\\QT Radar\\Outra pasta","N/D","Pronto"\r\n'
    "\r\n"
    "INFO: linha solta sem aspas\r\n"
)


class ComWindowsSimulado(unittest.TestCase):
    """Finge estar (ou não) no Windows e grava cada chamada a subprocess.run."""
    windows = True

    def setUp(self):
        self.chamadas = []
        self.responder = lambda cmd, kw: concluido()
        for p in (mock.patch.object(rotina, "_e_windows", return_value=self.windows),
                  mock.patch.object(rotina.subprocess, "run", side_effect=self._run)):
            p.start()
            self.addCleanup(p.stop)
        rotina.esquecer_segredos()
        self.addCleanup(rotina.esquecer_segredos)

    def _run(self, cmd, **kw):
        self.assertIsInstance(cmd, list, "comando deve ser lista de argumentos")
        self.assertFalse(kw.get("shell", False), "nunca usar shell=True")
        self.assertIn("timeout", kw)
        self.assertLessEqual(kw["timeout"], 30)
        self.chamadas.append((cmd, kw))
        return self.responder(cmd, kw)

    def comandos(self):
        return [c for c, _ in self.chamadas]


# ------------------------------------------------------------------ log

class Registro(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name)
        self.addCleanup(self.fechar)
        rotina.esquecer_segredos()

    def fechar(self):
        logger = logging.getLogger(rotina.NOME_LOGGER)
        for h in [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]:
            logger.removeHandler(h)
            h.close()
        logger.propagate = True
        logger.setLevel(logging.NOTSET)
        rotina.esquecer_segredos()

    def ler(self, nome=rotina.NOME_LOG):
        self.fechar_arquivos()
        return (self.pasta / nome).read_text(encoding="utf-8")

    def fechar_arquivos(self):
        for h in logging.getLogger(rotina.NOME_LOGGER).handlers:
            h.flush()
            if isinstance(h, RotatingFileHandler):
                h.close()

    def test_segredos_nunca_vao_para_o_arquivo(self):
        logger = rotina.configurar_log(self.pasta)
        rotina.registrar_segredo(SEGREDO)
        rotina.registrar_segredo("ab")  # curto demais: ignorado
        logger.info("senha digitada: %s", SEGREDO)
        logging.getLogger("qt_radar.shopee").warning("url https://x/?k=%s", "s3gr3d0%2FSup3r%2BX")
        logger.info("json {\"segredo\": %s}", json.dumps(SEGREDO))
        try:
            raise ValueError(f"falhou com {SEGREDO}")
        except ValueError:
            logger.exception("Erro na consulta")
        logger.info("Configuração: ação concluída, ab")
        logger.info("Signature=abcdef1234 Bearer abcdefghijkl APP_USR-1234567890-abcdef")
        texto = self.ler()
        for vazado in (SEGREDO, "s3gr3d0%2FSup3r%2BX", "s3gr3d0\\/Sup3r", "abcdef1234",
                       "abcdefghijkl", "APP_USR-1234567890"):
            self.assertNotIn(vazado, texto)
        self.assertIn("senha digitada: ****", texto)
        self.assertIn("ValueError: falhou com ****", texto)
        self.assertIn("Configuração: ação concluída, ab", texto)  # UTF-8 e segredo curto ignorado
        primeira = texto.splitlines()[0]
        self.assertRegex(primeira, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \[\d+\] INFO senha")

    def test_filtro_sozinho_mascara_mensagem_e_excecao(self):
        rotina.registrar_segredo(SEGREDO)
        try:
            raise RuntimeError(SEGREDO)
        except RuntimeError:
            info = sys.exc_info()
        reg = logging.LogRecord("qt_radar.x", logging.ERROR, __file__, 1, "valor %s e %d", (SEGREDO, 7), info)
        self.assertTrue(rotina.FiltroSegredos().filter(reg))
        self.assertEqual((reg.msg, reg.args), ("valor **** e 7", None))
        self.assertNotIn(SEGREDO, reg.exc_text)
        self.assertIn("RuntimeError: ****", reg.exc_text)
        ruim = logging.LogRecord("qt_radar.x", logging.INFO, __file__, 1, "%d %s", ("x",), None)
        self.assertTrue(rotina.FiltroSegredos().filter(ruim))  # formato errado não derruba
        logger = rotina.configurar_log(self.pasta)
        arquivo = next(h for h in logger.handlers if isinstance(h, RotatingFileHandler))
        self.assertTrue(any(isinstance(f, rotina.FiltroSegredos) for f in arquivo.filters))

    def test_configuracao_do_rodizio_e_sem_linhas_repetidas(self):
        rotina.configurar_log(self.pasta)
        logger = rotina.configurar_log(self.pasta)  # segunda chamada não duplica
        arquivos = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
        self.assertEqual(len(arquivos), 1)
        h = arquivos[0]
        self.assertEqual((h.maxBytes, h.backupCount, h.encoding), (512 * 1024, 3, "utf-8"))
        self.assertEqual(Path(h.baseFilename).name, "qt_radar.log")
        logger.info("uma vez")
        self.assertEqual(self.ler().count("uma vez"), 1)

    def test_rodizio_real_guarda_tres_copias(self):
        with mock.patch.object(rotina, "TAMANHO_LOG", 300):
            logger = rotina.configurar_log(self.pasta)
        rotina.registrar_segredo(SEGREDO)
        for i in range(60):
            logger.info("linha %03d com segredo %s e texto para encher o arquivo", i, SEGREDO)
        self.fechar_arquivos()
        nomes = sorted(p.name for p in self.pasta.iterdir())
        self.assertEqual(nomes, ["qt_radar.log", "qt_radar.log.1", "qt_radar.log.2", "qt_radar.log.3"])
        for p in self.pasta.iterdir():
            self.assertNotIn(SEGREDO, p.read_text(encoding="utf-8"))
        self.assertIn("linha 059", self.ler())

    def test_pasta_impossivel_nao_derruba(self):
        arquivo = self.pasta / "sou_um_arquivo"
        arquivo.write_text("x", encoding="utf-8")
        logger = rotina.configurar_log(arquivo / "sub")
        logger.info("segue sem arquivo")  # não levanta erro
        self.assertFalse([h for h in logger.handlers if isinstance(h, RotatingFileHandler)])

    def test_mascarar(self):
        self.assertEqual(rotina.mascarar("xxabcdefyy", ["abcd", "cdef"]), "xx****yy")
        self.assertEqual(rotina.mascarar("a1234b1234", ["1234"]), "a****b****")
        self.assertEqual(rotina.mascarar("chave=segredo1", "segredo1"), "chave=****")
        self.assertEqual(rotina.mascarar(None, ["x"]), "")
        self.assertEqual(rotina.mascarar("nada aqui", ["", None]), "nada aqui")
        self.assertEqual(rotina.mascarar(12345678, ["3456"]), "12****78")

    def test_limpar_formas_tipicas(self):
        t = rotina.limpar('{"access_token": "APP_USR-99887766554433-xyz", "senha": "abc123"} token=zzz9')
        for vazado in ("99887766554433", "abc123", "zzz9"):
            self.assertNotIn(vazado, t)

    def test_log_mascara_cabecalhos_e_campos_sem_registro_previo(self):
        logger = rotina.configurar_log(self.pasta)
        logger.warning("Authorization: SHA256 Credential=identidade, Timestamp=123, Signature=meuvalor")
        logger.warning("Cookie: sessao=qualquer; carrinho=confidencial")
        logger.warning("env SHOPEE_APP_SECRET=umvalor ML_ACCESS_TOKEN=outrovalor")
        logger.warning("%r", {"segredo": "com espacos", "app_id": "840638", "status": 503})
        logger.warning("HTTP 429 em /url?session_id=sessaoTeste&api_key=chaveTeste")
        logger.warning("Programa em %s", Path.home() / "qt.exe")
        t = self.ler()
        for vazado in ("identidade", "meuvalor", "qualquer", "confidencial", "umvalor", "outrovalor",
                       "espacos", "840638", "sessaoTeste", "chaveTeste", str(Path.home())):
            self.assertNotIn(vazado, t)
        self.assertIn("HTTP 429", t)
        self.assertIn("503", t)

    def test_formato_incorreto_nao_grava_argumentos(self):
        logger = rotina.configurar_log(self.pasta)
        logger.error("Faltou o marcador", "valorPrivado")
        self.assertNotIn("valorPrivado", self.ler())

    def test_pasta_dados(self):
        with mock.patch.dict(os.environ, {"APPDATA": str(self.pasta)}):
            self.assertEqual(rotina.pasta_dados(), self.pasta / "QT Radar")
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("APPDATA", None)
            esperado = Path(rotina.__file__).resolve().parent / "Resultados_QT"
            self.assertEqual(rotina.pasta_dados(), esperado)


# ------------------------------------------------------------- horários

class Horarios(unittest.TestCase):
    def test_validos(self):
        casos = {"09:30": "09:30", "9:30": "09:30", "00:00": "00:00", "23:59": "23:59",
                 "18h": "18:00", "7h05": "07:05", " 12:00 ": "12:00"}
        for entrada, saida in casos.items():
            self.assertEqual(rotina.normalizar_horario(entrada), saida, entrada)

    def test_invalidos(self):
        for h in ("24:00", "12:60", "abc", "", None, "12:5", "1230", "9", "-1:00", "12:00:00", "１２:００"):
            with self.assertRaises(rotina.ErroRotina, msg=repr(h)):
                rotina.normalizar_horario(h)

    def test_lista(self):
        self.assertEqual(rotina.validar_horarios(["18:00", "9:00", "09:00"]), ["09:00", "18:00"])
        self.assertEqual(rotina.validar_horarios("09:00, 18h30"), ["09:00", "18:30"])
        self.assertEqual(len(rotina.validar_horarios([f"{h}:00" for h in range(6)])), 6)
        with self.assertRaisesRegex(rotina.ErroRotina, "no máximo 6"):
            rotina.validar_horarios([f"{h}:00" for h in range(7)])
        with self.assertRaisesRegex(rotina.ErroRotina, "pelo menos um"):
            rotina.validar_horarios([])

    def test_nome_e_comando(self):
        self.assertEqual(rotina.nome_tarefa("9:05"), "QT Radar 09h05")
        self.assertEqual(rotina.linha_comando(EXE, ["--auto", "--tema", "air fryer"]),
                         '"C:\\Program Files\\QT Radar\\QT_Radar.exe" --auto --tema "air fryer"')
        self.assertEqual(rotina.linha_comando(EXE), '"' + EXE + '"')
        for exe, args in (("QT_Radar.exe", []), ("", []), ('C:\\a"b.exe', []),
                          (EXE, ['tema "x"']), (EXE, ["linha\nnova"]), (EXE, ["x" * 300])):
            with self.assertRaises(rotina.ErroRotina):
                rotina.linha_comando(exe, args)


# ---------------------------------------------------------- agendamento

class Agendar(ComWindowsSimulado):
    def setUp(self):
        super().setUp()
        csv_ = ('"\\QT Radar 07h00","N/D","Pronto"\r\n"\\QT Radar 09h30","N/D","Pronto"\r\n'
                '"\\Microsoft\\Windows\\X","N/D","Pronto"\r\n').encode("cp850")
        self.responder = lambda cmd, kw: concluido(csv_ if "/Query" in cmd else b"")

    def test_comandos_exatos(self):
        nomes = rotina.agendar(EXE, ["18:00", "9:30"], ["--auto"])
        self.assertEqual(nomes, ["QT Radar 09h30", "QT Radar 18h00"])
        cmds = self.comandos()
        linha = '"C:\\Program Files\\QT Radar\\QT_Radar.exe" --auto'
        self.assertEqual(cmds[0][1:], ["/Create", "/TN", "QT Radar 09h30", "/TR", linha,
                                       "/SC", "DAILY", "/ST", "09:30", "/F"])
        self.assertEqual(cmds[1][1:], ["/Create", "/TN", "QT Radar 18h00", "/TR", linha,
                                       "/SC", "DAILY", "/ST", "18:00", "/F"])
        self.assertEqual(cmds[2][1:], ["/Query", "/FO", "CSV", "/NH"])
        self.assertEqual(cmds[3][1:], ["/Delete", "/TN", "QT Radar 07h00", "/F"])  # só a antiga
        self.assertEqual([programa(c) for c in cmds[:4]], ["schtasks.exe"] * 4)
        self.assertTrue(ntpath.isabs(cmds[0][0]), "executável do sistema pelo caminho completo")
        self.assertEqual(programa(cmds[4]), "powershell.exe")
        self.assertEqual(cmds[4][1:4], ["-NoProfile", "-NonInteractive", "-EncodedCommand"])
        script = script_de(cmds[4])
        self.assertIn("@('QT Radar 09h30', 'QT Radar 18h00')", script)
        self.assertIn("DisallowStartIfOnBatteries = $false", script)
        self.assertIn("StartWhenAvailable = $true", script)
        self.assertEqual(len(cmds), 5)
        for _, kw in self.chamadas:
            self.assertNotIn("shell", kw)

    def test_sem_substituir_nem_ajustar(self):
        rotina.agendar(EXE, ["08:00"], [], substituir=False, ajustar_energia=False)
        self.assertEqual(self.comandos()[0][1:], ["/Create", "/TN", "QT Radar 08h00", "/TR", '"' + EXE + '"',
                                                  "/SC", "DAILY", "/ST", "08:00", "/F"])
        self.assertEqual(len(self.chamadas), 1)

    def test_erro_do_windows_vira_mensagem(self):
        self.responder = lambda cmd, kw: concluido(stderr="ERRO: Acesso negado.".encode("cp850"), codigo=1)
        with self.assertRaisesRegex(rotina.ErroRotina, "09:30.*Acesso negado"):
            rotina.agendar(EXE, ["09:30"], ["--auto"])

    def test_tempo_esgotado(self):
        def lento(cmd, kw):
            raise subprocess.TimeoutExpired(cmd, 30)
        self.responder = lento
        with self.assertRaisesRegex(rotina.ErroRotina, "demorou demais"):
            rotina.agendar(EXE, ["09:30"], [])

    def test_valida_antes_de_chamar_o_windows(self):
        casos = ((EXE, ["25:00"], []), (EXE, [f"{h}:00" for h in range(7)], []),
                 (EXE, ["09:00"], ["x" * 300]), ("relativo.exe", ["09:00"], []))
        for exe, horas, args in casos:
            with self.assertRaises(rotina.ErroRotina):
                rotina.agendar(exe, horas, args)
        self.assertEqual(self.chamadas, [])

    def test_ajuste_de_energia_falhar_nao_impede(self):
        self.responder = lambda cmd, kw: concluido(codigo=1 if programa(cmd) == "powershell.exe" else 0)
        self.assertEqual(rotina.agendar(EXE, ["10:00"], [], substituir=False), ["QT Radar 10h00"])


class Listar(ComWindowsSimulado):
    ESPERADO = [
        {"nome": "QT Radar 09h30", "horario": "09:30", "proxima": "N/D", "status": "Em execução"},
        {"nome": "QT Radar 18h00", "horario": "18:00", "proxima": "21/12/2026 18:00:00", "status": "Pronto"},
    ]

    def test_csv_com_acentos_em_cada_codificacao(self):
        for cod in ("utf-8", "cp850", "cp1252", "utf-16"):
            dados = CSV_TAREFAS.encode(cod)
            self.responder = lambda cmd, kw, d=dados: concluido(d)
            self.assertEqual(rotina.listar_agendamentos(), self.ESPERADO, cod)
        self.assertEqual(self.comandos()[0][1:], ["/Query", "/FO", "CSV", "/NH"])
        self.assertEqual(programa(self.comandos()[0]), "schtasks.exe")

    def test_decodificar(self):
        t = "Em execução"
        self.assertEqual(rotina._decodificar(t.encode("cp850")), t)
        self.assertEqual(rotina._decodificar(t.encode("cp1252")), t)
        self.assertEqual(rotina._decodificar(t.encode("utf-8")), t)
        self.assertEqual(rotina._decodificar(codecs.BOM_UTF8 + t.encode("utf-8")), t)
        self.assertEqual(rotina._decodificar(t.encode("utf-16-le")), t)
        self.assertEqual(rotina._decodificar(b""), "")
        self.assertIsInstance(rotina._decodificar(bytes(range(256))), str)

    def test_erro_sem_saida(self):
        self.responder = lambda cmd, kw: concluido(stderr="ERRO: serviço parado".encode("cp850"), codigo=1)
        with self.assertRaisesRegex(rotina.ErroRotina, "serviço parado"):
            rotina.listar_agendamentos()

    def test_codigo_de_erro_mas_com_lista(self):
        self.responder = lambda cmd, kw: concluido(CSV_TAREFAS.encode("cp850"), b"ERRO: Acesso negado.", 1)
        self.assertEqual(rotina.listar_agendamentos(), self.ESPERADO)


class Desagendar(ComWindowsSimulado):
    def test_nao_toca_em_nomes_parecidos(self):
        nomes = ["QT Radar Backup", "QT Radar 28h15", "QT Radar 00h61", "QT Radar 00h10 copia"]
        csv_ = "".join(f'"\\{nome}","N/D","Pronto"\n' for nome in nomes)
        self.responder = lambda cmd, kw: concluido(csv_.encode("utf-8"))
        self.assertEqual(rotina.desagendar(), 0)
        with self.assertRaises(rotina.ErroRotina):
            rotina._apagar(nomes[0])
        self.assertFalse(any("/Delete" in cmd for cmd in self.comandos()))

    def test_apaga_so_as_do_qt_radar(self):
        self.responder = lambda cmd, kw: concluido(CSV_TAREFAS.encode("cp850") if "/Query" in cmd else b"")
        self.assertEqual(rotina.desagendar(), 2)
        apagadas = [c[1:] for c in self.comandos() if "/Delete" in c]
        self.assertEqual(apagadas, [["/Delete", "/TN", "QT Radar 09h30", "/F"],
                                    ["/Delete", "/TN", "QT Radar 18h00", "/F"]])

    def test_falha_parcial_avisa(self):
        def resposta(cmd, kw):
            if "/Query" in cmd:
                return concluido(CSV_TAREFAS.encode("cp850"))
            return concluido(codigo=1 if "QT Radar 18h00" in cmd else 0)
        self.responder = resposta
        with self.assertRaisesRegex(rotina.ErroRotina, r"Apaguei 1 .*QT Radar 18h00"):
            rotina.desagendar()


class SemWindows(ComWindowsSimulado):
    windows = False

    def test_mensagem_amigavel_e_nada_executado(self):
        for funcao in (lambda: rotina.agendar(EXE, ["09:00"], []), rotina.listar_agendamentos,
                       rotina.desagendar):
            with self.assertRaisesRegex(rotina.ForaDoWindows, "só funciona no Windows"):
                funcao()
        self.assertFalse(rotina.notificar("t", "x", EXE))
        self.assertFalse(rotina.copiar_area_transferencia("x"))
        self.assertEqual(self.chamadas, [])
        self.assertTrue(issubclass(rotina.ForaDoWindows, rotina.ErroRotina))


# ------------------------------------------------------------------ aviso

class Aviso(ComWindowsSimulado):
    TITULO = 'Ofertas <b>&</b> "boas"'
    TEXTO = "Zé’s café 🔥 'aspas'\nlinha 2\x00\x07"

    def aviso(self, arquivo=None):
        self.assertTrue(rotina.notificar(self.TITULO, self.TEXTO, arquivo))
        self.assertEqual(len(self.chamadas), 1)
        cmd, kw = self.chamadas[0]
        self.assertEqual(programa(cmd), "powershell.exe")
        self.assertEqual(cmd[1:4], ["-NoProfile", "-NonInteractive", "-EncodedCommand"])
        self.assertLessEqual(kw["timeout"], 20)
        script = script_de(cmd)
        self.assertTrue(script.isascii(), "sem acentos nem aspas tipográficas no script")
        self.assertIn(rotina.APP_ID_POWERSHELL, script)
        xml = re.search(r"LoadXml\('([^']*)'\)", script).group(1)
        return xml, ET.fromstring(xml)

    def test_xml_escapado(self):
        xml, raiz = self.aviso(r"C:\Users\Zé\QT Radar\Radar.html")
        self.assertNotIn("<b>", xml)
        self.assertIn("&lt;b&gt;&amp;&lt;/b&gt; &quot;boas&quot;", xml)
        self.assertIn("&#8217;", xml)    # ’ (o PowerShell trataria como aspas)
        self.assertIn("&#128293;", xml)  # emoji
        self.assertIn("&#x27;", xml)
        textos = [t.text for t in raiz.iter("text")]
        self.assertEqual(textos, [self.TITULO, "Zé’s café 🔥 'aspas'\nlinha 2"])
        uri = "file:///C:/Users/Z%C3%A9/QT%20Radar/Radar.html"
        self.assertEqual(raiz.get("launch"), uri)
        self.assertEqual(raiz.get("activationType"), "protocol")
        self.assertEqual(raiz.find("actions/action").get("arguments"), uri)

    def test_sem_arquivo_sem_clique(self):
        _, raiz = self.aviso()
        self.assertIsNone(raiz.get("launch"))
        self.assertIsNone(raiz.find("actions"))

    def test_falha_e_silenciosa(self):
        def explode(cmd, kw):
            raise OSError("sem powershell")

        def lento(cmd, kw):
            raise subprocess.TimeoutExpired(cmd, 15)
        for resposta in (lambda cmd, kw: concluido(stderr=b"#< CLIXML <Objs>erro</Objs>", codigo=1),
                         explode, lento):
            self.responder = resposta
            self.assertFalse(rotina.notificar("t", "x", r"C:\x.html"))

    def test_script_rejeita_xml_perigoso(self):
        with self.assertRaises(ValueError):
            rotina.script_aviso("<toast>'); Remove-Item x; ('</toast>")


# ------------------------------------------------------------ diagnóstico

class Diagnostico(unittest.TestCase):
    def setUp(self):
        rotina.esquecer_segredos()
        self.addCleanup(rotina.esquecer_segredos)
        rotina.registrar_segredo("MinhaSenhaSecreta123")

    def test_conteudo_e_sem_segredos(self):
        casa = os.path.expanduser("~")
        texto = rotina.texto_diagnostico(
            "2.3", "Shopee",
            Counter({"produtos / nota baixa": 3,
                     "interrompido / Credencial MinhaSenhaSecreta123 recusada": 1,
                     "outro OutroSegredo999": 1}),
            [("Consulta mínima", True, "1 item(ns)"),
             ("Campos de comissão", False, "Erro 10020: token=abc123xyz")],
            extras={"Pasta": os.path.join(casa, "QT Radar"), "Token ML": "APP_USR-123456789012-abcdef"},
            segredos=["OutroSegredo999"],
            agora=datetime(2026, 12, 20, 13, 51, 2, tzinfo=timezone.utc))
        for esperado in ("Programa: QT Radar 2.3 | Shopee", "Sistema: ", "Hora UTC: 2026-12-20 13:51:02",
                         "  - produtos / nota baixa: 3", "  OK    Consulta mínima: 1 item(ns)",
                         "  ERRO  Campos de comissão: Erro 10020: token=****", "=== fim ==="):
            self.assertIn(esperado, texto)
        for vazado in ("MinhaSenhaSecreta123", "OutroSegredo999", "abc123xyz", "APP_USR-123456789012"):
            self.assertNotIn(vazado, texto)
        if len(casa) > 3:
            self.assertNotIn(casa, texto)
            self.assertIn("%USERPROFILE%", texto)
        self.assertTrue(all(c.isprintable() for c in texto.replace("\n", "")))

    def test_vazio_e_formatos_alternativos(self):
        texto = rotina.texto_diagnostico("2.3", "Mercado Livre", {}, [])
        self.assertIn("(nenhum)", texto)
        self.assertIn("(não executado)", texto)
        texto = rotina.texto_diagnostico("2.3", "Shopee", ["sem comissão", ["nota baixa", 2]],
                                         [{"nome": "Busca", "ok": True, "detalhe": "ok"}],
                                         extras=[("Temas", "air fryer")])
        for esperado in ("  - sem comissão\n", "  - nota baixa: 2", "  OK    Busca: ok", "  Temas: air fryer"):
            self.assertIn(esperado, texto)

    def test_corte_nao_revela_inicio_de_segredo(self):
        registrado = "MinhaSenhaSecreta123"
        explicito = "OutroValorParticular"
        texto = rotina.texto_diagnostico(
            "2.4", "Shopee", ["x" * 290 + registrado],
            [("y" * 70 + explicito, False, "z" * 290 + registrado)],
            extras={"detalhe": "x" * 290 + explicito}, segredos=[explicito])
        self.assertNotIn("MinhaSenha", texto)
        self.assertNotIn("OutroValor", texto)
        self.assertIn("ERRO", texto)


class AreaTransferencia(ComWindowsSimulado):
    def test_clip_com_utf16_e_bom(self):
        self.assertTrue(rotina.copiar_area_transferencia("Olá\nção"))
        cmd, kw = self.chamadas[0]
        self.assertEqual(programa(cmd), "clip.exe")
        self.assertEqual(len(cmd), 1)
        self.assertEqual(kw["input"], codecs.BOM_UTF16_LE + "Olá\r\nção".encode("utf-16-le"))

    def test_plano_b_powershell(self):
        def resposta(cmd, kw):
            if programa(cmd) == "clip.exe":
                raise FileNotFoundError("clip.exe")
            return concluido()
        self.responder = resposta
        self.assertTrue(rotina.copiar_area_transferencia("Olá\nção"))
        script = script_de(self.comandos()[1])
        self.assertIn("Set-Clipboard", script)
        b64 = re.search(r"FromBase64String\('([^']+)'\)", script).group(1)
        self.assertEqual(base64.b64decode(b64).decode("utf-8"), "Olá\r\nção")

    def test_tudo_falha(self):
        self.responder = lambda cmd, kw: concluido(codigo=1)
        self.assertFalse(rotina.copiar_area_transferencia("x"))


class Escopos(unittest.TestCase):
    """Duas operações ao mesmo tempo: o fim de uma não desmascara a outra."""

    def setUp(self):
        rotina.esquecer_segredos()
        self.addCleanup(rotina.esquecer_segredos)

    def test_cada_um_esquece_so_o_seu(self):
        rotina.registrar_segredo("segredo-global")
        with rotina.escopo_segredos():
            rotina.registrar_segredo("segredo-externo")
            with rotina.escopo_segredos():
                rotina.registrar_segredo("segredo-interno")
                rotina.registrar_segredo("segredo-externo")  # a mesma conta nas duas
                self.assertEqual(rotina.limpar("segredo-externo segredo-interno"), "**** ****")
            self.assertEqual(rotina.limpar("segredo-externo segredo-interno"), "**** segredo-interno")
            rotina.esquecer_segredos()
            self.assertEqual(rotina.limpar("segredo-externo segredo-global"), "**** segredo-global")
        self.assertEqual(rotina.segredos_registrados(), frozenset())

    def test_outra_thread(self):
        dentro, sair = threading.Event(), threading.Event()

        def visita():
            with rotina.escopo_segredos():
                rotina.registrar_segredo("segredo-da-visita")
                dentro.set()
                sair.wait(5)

        t = threading.Thread(target=visita)
        t.start()
        self.assertTrue(dentro.wait(5))
        with rotina.escopo_segredos():
            rotina.registrar_segredo("segredo-da-busca")
        rotina.esquecer_segredos()
        self.assertEqual(rotina.limpar("segredo-da-visita segredo-da-busca"), "**** segredo-da-busca")
        sair.set()
        t.join()
        self.assertEqual(rotina.limpar("segredo-da-visita"), "segredo-da-visita")

    def test_erro_dentro_do_escopo(self):
        with self.assertRaises(KeyError), rotina.escopo_segredos():
            rotina.registrar_segredo("segredo-com-erro")
            raise KeyError
        self.assertEqual(rotina.segredos_registrados(), frozenset())


# ------------------------------------------------------------------- trava

class Travas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pasta = Path(tmp.name) / "dados"
        self.arquivo = self.pasta / rotina.NOME_TRAVA

    def escrever(self, conteudo, idade=None):
        self.pasta.mkdir(parents=True, exist_ok=True)
        dados = conteudo if isinstance(conteudo, bytes) else json.dumps(conteudo).encode("utf-8")
        self.arquivo.write_bytes(dados)
        if idade is not None:
            t = time.time() - idade.total_seconds()
            os.utime(self.arquivo, (t, t))

    def test_segunda_entrada_falha(self):
        with rotina.trava(self.pasta) as t:
            info = json.loads(self.arquivo.read_text(encoding="utf-8"))
            self.assertEqual(info["pid"], os.getpid())
            self.assertEqual(info["marca"], t.ficha["marca"])
            with self.assertRaisesRegex(rotina.JaEmExecucao, "já está rodando") as cm, rotina.trava(self.pasta):
                pass
            self.assertEqual(cm.exception.caminho, self.arquivo)
        self.assertFalse(self.arquivo.exists())
        with rotina.trava(self.pasta):
            pass  # liberada: entra de novo

    def test_trava_nativa_mesmo_com_ficha_expirada(self):
        with rotina.trava(self.pasta) as dono:
            with self.assertRaises(rotina.JaEmExecucao):
                dono.adquirir()
            with self.assertRaises(rotina.JaEmExecucao), rotina.trava(self.pasta, validade=timedelta(0)):
                pass
            self.assertTrue(self.arquivo.is_file())

    def test_sistema_libera_trava_apos_encerramento_inesperado(self):
        codigo = ("import sys, os, rotina; t = rotina.Trava(sys.argv[1]).adquirir(); os._exit(0)")
        subprocess.run([sys.executable, "-B", "-c", codigo, str(self.pasta)],
                       cwd=Path(rotina.__file__).parent, check=True, timeout=15)
        self.assertTrue(self.arquivo.exists())
        with rotina.trava(self.pasta):
            self.assertTrue(self.arquivo.is_file())
        self.assertFalse(self.arquivo.exists())

    def test_falha_de_escrita_nao_prende_a_proxima_execucao(self):
        with mock.patch.object(rotina.json, "dump", side_effect=OSError("disco cheio")), \
                self.assertRaises(OSError), rotina.trava(self.pasta):
            pass
        with rotina.trava(self.pasta):
            self.assertTrue(self.arquivo.is_file())

    def test_trava_velha_por_idade(self):
        inicio = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        self.escrever({"pid": os.getpid(), "inicio": inicio, "marca": "antiga"})
        with rotina.trava(self.pasta) as t:
            self.assertNotEqual(t.ficha["marca"], "antiga")
            self.assertEqual(json.loads(self.arquivo.read_text(encoding="utf-8"))["marca"], t.ficha["marca"])

    def test_trava_de_processo_encerrado(self):
        r = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                           capture_output=True, text=True, timeout=60, check=True)
        pid = int(r.stdout)
        self.assertFalse(rotina._processo_vivo(pid))
        self.escrever({"pid": pid, "inicio": datetime.now(timezone.utc).isoformat(), "marca": "morta"})
        with rotina.trava(self.pasta) as t:
            self.assertNotEqual(t.ficha["marca"], "morta")

    def test_processo_vivo(self):
        self.assertTrue(rotina._processo_vivo(os.getpid()))
        self.assertTrue(rotina._processo_vivo(os.getppid()))

    @unittest.skipUnless(os.name == "nt", "PID reaproveitado: só no Windows")
    def test_pid_reaproveitado_no_windows(self):
        criado = rotina._criacao_processo(os.getppid())
        self.assertIsInstance(criado, int)
        self.assertTrue(rotina._processo_vivo(os.getppid(), criado))
        self.assertFalse(rotina._processo_vivo(os.getppid(), criado + 1))

    def test_arquivo_ilegivel(self):
        self.escrever(b"")  # outra execução acabou de criar e ainda vai escrever
        with self.assertRaises(rotina.JaEmExecucao), rotina.trava(self.pasta):
            pass
        self.escrever(b"lixo", idade=timedelta(minutes=10))
        with rotina.trava(self.pasta):
            pass
        self.escrever({"pid": "abc"}, idade=timedelta(minutes=1))
        with rotina.trava(self.pasta):
            pass
        self.escrever({"pid": 10**40, "inicio": datetime.now(timezone.utc).isoformat()})
        with self.assertRaises(rotina.JaEmExecucao), rotina.trava(self.pasta):
            pass

    def test_nao_apaga_trava_retomada_por_outro(self):
        with rotina.trava(self.pasta):
            self.escrever({"pid": os.getpid(), "inicio": datetime.now(timezone.utc).isoformat(),
                           "marca": "de-outro"})
        self.assertTrue(self.arquivo.exists())

    def test_sem_espera_falha_na_primeira_tentativa(self):
        with rotina.trava(self.pasta), mock.patch.object(rotina.time, "sleep", side_effect=AssertionError):
            for extra in ({}, {"espera": 0}, {"espera": None}, {"espera": -1}):
                with self.assertRaises(rotina.JaEmExecucao), rotina.trava(self.pasta, **extra):
                    pass

    def test_espera_consegue_quando_liberam(self):
        dona = rotina.Trava(self.pasta).adquirir()
        solta = threading.Timer(0.3, dona.liberar)
        solta.start()
        self.addCleanup(solta.join)
        inicio = time.monotonic()
        with rotina.trava(self.pasta, espera=1) as t:
            gasto = time.monotonic() - inicio
            self.assertTrue(self.arquivo.is_file())
            self.assertIsNotNone(t.ficha)
        self.assertTrue(0.25 <= gasto < 0.9, gasto)
        self.assertFalse(self.arquivo.exists())

    def test_espera_estourada_da_o_mesmo_erro(self):
        with rotina.trava(self.pasta):
            inicio = time.monotonic()
            with self.assertRaisesRegex(rotina.JaEmExecucao, "já está rodando") as cm, \
                    rotina.trava(self.pasta, espera=0.3):
                pass
            self.assertTrue(0.25 <= time.monotonic() - inicio < 1.5)
            self.assertEqual(cm.exception.caminho, self.arquivo)

    def test_cancelar_interrompe_a_espera(self):
        cancelar, quando = threading.Event(), []

        def acionar():
            quando.append(time.monotonic())
            cancelar.set()

        with rotina.trava(self.pasta):
            aciona = threading.Timer(0.15, acionar)
            aciona.start()
            self.addCleanup(aciona.join)
            with self.assertRaises(rotina.JaEmExecucao), rotina.trava(self.pasta, espera=20, cancelar=cancelar):
                pass
            self.assertLess(time.monotonic() - quando[0], 0.3)
        with rotina.trava(self.pasta, espera=5, cancelar=threading.Event()):
            pass

    def test_erro_dentro_do_bloco_nao_e_repetido(self):
        voltas = []
        with self.assertRaises(PermissionError), rotina.trava(self.pasta, espera=1):
            voltas.append(1)
            raise PermissionError
        self.assertEqual(voltas, [1])
        self.assertFalse(self.arquivo.exists())

    def test_ficha_presa_por_outro_leitor_nao_bloqueia_a_proxima(self):
        """No Windows, apagar falha enquanto alguém lê. A sobra não pode prender o programa por 2 h."""
        with mock.patch.object(Path, "unlink", side_effect=PermissionError), rotina.trava(self.pasta):
            pass
        self.assertTrue(self.arquivo.exists())
        with rotina.trava(self.pasta) as t:
            self.assertEqual(json.loads(self.arquivo.read_text(encoding="utf-8"))["marca"], t.ficha["marca"])

    def test_trava_viva_bloqueia(self):
        self.escrever({"pid": os.getppid(), "inicio": datetime.now(timezone.utc).isoformat(), "marca": "x"})
        with self.assertRaises(rotina.JaEmExecucao), rotina.trava(self.pasta):
            pass
        self.assertTrue(self.arquivo.exists())


class Subprocesso(unittest.TestCase):
    def test_rodar_de_verdade(self):
        """Confere a combinação real de argumentos do subprocess.run (entrada e sem entrada)."""
        eco = [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read())"]
        self.assertEqual(rotina._rodar(eco, 60, entrada=b"abc").stdout, b"abc")
        self.assertEqual(rotina._rodar(eco, 60).stdout, b"")


# ------------------------------------------------- Windows de verdade (opcional)

@unittest.skipUnless(os.name == "nt" and os.environ.get("QT_RADAR_TESTE_REAL") == "1",
                     "defina QT_RADAR_TESTE_REAL=1 num Windows para testar de verdade")
class WindowsReal(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(rotina, "PREFIXO", "QT Radar Teste ")  # nunca mexe nas tarefas reais
        p.start()
        self.addCleanup(p.stop)

    def test_agendar_listar_desagendar(self):
        try:
            nomes = rotina.agendar(sys.executable, ["23:58"], ["-c", "print('ok')", "air fryer"])
            self.assertEqual(nomes, ["QT Radar Teste 23h58"])
            self.assertEqual([t["horario"] for t in rotina.listar_agendamentos()], ["23:58"])
            r = subprocess.run([rotina._sistema("schtasks.exe"), "/Query", "/TN", nomes[0], "/XML"],
                               capture_output=True, timeout=30, check=True)
            texto = re.sub(r"^\s*<\?xml[^>]*\?>", "", rotina._decodificar(r.stdout))
            ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
            acao = ET.fromstring(texto).find("t:Actions/t:Exec", ns)
            self.assertEqual(acao.find("t:Command", ns).text.strip('"'), sys.executable)
            self.assertEqual(acao.find("t:Arguments", ns).text, '-c print(\'ok\') "air fryer"')
        finally:
            self.assertGreaterEqual(rotina.desagendar(), 0)
        self.assertEqual(rotina.listar_agendamentos(), [])

    def test_aviso_e_area_de_transferencia_nao_levantam_erro(self):
        self.assertIsInstance(rotina.notificar("QT Radar (teste)", "Teste do aviso: ação ✓"), bool)
        self.assertIsInstance(rotina.copiar_area_transferencia("QT Radar: ação ✓"), bool)


if __name__ == "__main__":
    unittest.main()
