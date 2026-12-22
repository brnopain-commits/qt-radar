"""O que precisa estar certo para o .exe sair do GitHub: arquivos, versões, pacote e autoteste.

O pacote da 2.5 foi entregue sem tools/build-windows.lock e tools/radar.ico e não compilava.
"""

import ast
import fnmatch
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "tools"))

import empacotar  # noqa: E402
import versao_exe  # noqa: E402

import iniciar_qt  # noqa: E402
import qt_radar as qt  # noqa: E402

SCRIPT = "tools/compilar_windows.ps1"
FLUXO = ".github/workflows/build.yml"
MODULOS = sorted(p.name for p in RAIZ.glob("*.py"))
CITADO = re.compile(r"(?<![\w./\\-])(?:(?:tools|docs|tests)[/\\][\w./\\-]+|[a-z_]+\.py\b)")


def ler(nome):
    return (RAIZ / nome).read_text(encoding="utf-8-sig")


def citados(nome):
    """Arquivos do repositório que aparecem no texto de um arquivo."""
    texto = ler(nome).replace("./tools", "tools")
    if nome.endswith(".ps1"):
        texto = re.sub(r"(?m)^\s*#.*$", "", texto)  # comentário cita ssl.py, do próprio Python
    return {c.replace("\\", "/").rstrip("./") for c in CITADO.findall(texto)}


def ignorado(caminho):
    """Regra do .gitignore que esconde o arquivo, ou ''. Vale a última que casar, como no git."""
    partes, regra = caminho.split("/"), ""
    for linha in ler(".gitignore").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        padrao = linha.lstrip("!").rstrip("/")
        if "/" in padrao:
            casa = fnmatch.fnmatchcase(caminho, padrao.lstrip("/"))
        else:
            alvo = partes[:-1] if linha.endswith("/") else partes
            casa = any(fnmatch.fnmatchcase(p, padrao) for p in alvo)
        if casa:
            regra = "" if linha.startswith("!") else linha
    return regra


class Arquivos(unittest.TestCase):
    def test_tudo_que_a_compilacao_e_o_codigo_citam_existe_e_vai_para_o_git(self):
        fontes = [SCRIPT, FLUXO, *MODULOS, *(f"tools/{p.name}" for p in (RAIZ / "tools").glob("*.py"))]
        todos = {(nome, c) for nome in fontes for c in citados(nome)}
        nomes = {c for _, c in todos}
        for esperado in ("tools/build-windows.lock", "tools/radar.ico", "tools/empacotar.py", "tools/versao_exe.py",
                         SCRIPT, "iniciar_qt.py", "docs/Modelo_ML.csv", "docs/licencas/LGPL-3.0.txt"):
            self.assertIn(esperado, nomes, "a busca de arquivos citados deixou de enxergar este")
        for origem, c in sorted(todos):
            if (RAIZ / c).is_dir():
                continue
            self.assertTrue((RAIZ / c).is_file(), f"{origem} cita {c}, que não existe")
            self.assertEqual(ignorado(c), "", f"{origem} cita {c}, que o .gitignore esconde")
        for nome in (*MODULOS, FLUXO, "README.md", "LEIA_PRIMEIRO.txt", "pyproject.toml", ".gitignore"):
            self.assertEqual(ignorado(nome), "", nome)

    @unittest.skipUnless(shutil.which("git") and (RAIZ / ".git").exists(), "sem repositório git")
    def test_o_git_concorda(self):
        nomes = sorted({c for nome in (SCRIPT, FLUXO, *MODULOS) for c in citados(nome) if (RAIZ / c).is_file()})
        r = subprocess.run(["git", "check-ignore", "--no-index", *nomes], cwd=RAIZ, capture_output=True, text=True,
                           timeout=30)
        self.assertEqual(r.stdout, "")

    def test_o_que_nao_pode_ir_para_o_git(self):
        for nome in ("QT_Radar.spec", "dist/QT_Radar.exe", "build/x.txt", "Resultados_QT/Shopee/minimas.json",
                     ".venv-build/pyvenv.cfg", "shopee.dat", "qt_radar.log", "ofertas_hoje.json", ".env"):
            self.assertNotEqual(ignorado(nome), "", nome)

    def test_lock_fixa_versao_e_hash_de_tudo(self):
        linhas = [linha for linha in ler("tools/build-windows.lock").splitlines() if linha.strip()]
        pacotes = {}
        for linha in linhas:
            m = re.fullmatch(r"([\w.-]+)==([\w.]+) --hash=sha256:[0-9a-f]{64}", linha)
            self.assertIsNotNone(m, linha)
            pacotes[m[1].lower()] = m[2]
        self.assertEqual(len(pacotes), len(linhas))
        self.assertEqual(pacotes["pyside6-essentials"], pacotes["shiboken6"])
        self.assertLessEqual({"pyinstaller", "ruff", "altgraph", "packaging", "pefile", "pyinstaller-hooks-contrib",
                              "pywin32-ctypes", "setuptools"}, set(pacotes))

    def test_icone(self):
        dados = (RAIZ / "tools/radar.ico").read_bytes()
        zero, tipo, quantos = struct.unpack("<HHH", dados[:6])
        self.assertEqual((zero, tipo), (0, 1))
        for i in range(quantos):
            tamanho, inicio = struct.unpack("<II", dados[6 + 16 * i + 8:6 + 16 * i + 16])
            self.assertLessEqual(inicio + tamanho, len(dados))
        self.assertGreaterEqual(quantos, 1)

    def test_janelas_testadas_sem_tela_e_exe_testado_com_a_de_verdade(self):
        s = ler(SCRIPT)
        ordem = [s.index(t) for t in ('$env:QT_QPA_PLATFORM = "offscreen"', "$env:QT_QPA_FONTDIR = Join-Path",
                                      '"unittest"', "$env:QT_QPA_PLATFORM = $null", '"PyInstaller"',
                                      '"--teste-local"', '"--teste-interface"', "SHA256.txt", "tools/empacotar.py")]
        self.assertEqual(ordem[:-2], sorted(ordem[:-2]))
        self.assertGreater(s.rindex("tools/empacotar.py"), s.rindex("dist\\SHA256.txt"))


class Versoes(unittest.TestCase):
    def test_todas_iguais(self):
        self.assertEqual(qt.VERSAO, "2.7.0")
        self.assertEqual(re.search(r'^version = "(.+)"$', ler("pyproject.toml"), re.M)[1], qt.VERSAO)
        self.assertEqual(ler("README.md").splitlines()[0], f"# QT Radar {qt.VERSAO}")
        self.assertTrue(ler("LEIA_PRIMEIRO.txt").startswith(f"QT RADAR {qt.VERSAO} "))
        self.assertEqual(ler("docs/Validacao.txt").splitlines()[0], f"QT Radar {qt.VERSAO}")

    def test_propriedades_do_exe(self):
        texto = versao_exe.conteudo()
        self.assertNotIn("CompanyName", texto)
        self.assertEqual(texto.count(f'"{qt.VERSAO}"'), 2)
        self.assertTrue(texto.isascii())
        chamadas = {"VSVersionInfo", "FixedFileInfo", "StringFileInfo", "StringTable", "StringStruct", "VarFileInfo",
                    "VarStruct"}
        usadas = {n.func.id for n in ast.walk(ast.parse(texto, mode="eval")) if isinstance(n, ast.Call)}
        self.assertEqual(usadas, chamadas)
        self.assertIn("filevers=(2, 7, 0, 0)", texto)
        for ruim in ("2.6", "2.6.0b", "v2.6.0", ""):
            with self.assertRaises(SystemExit):
                versao_exe.conteudo(ruim)


class Pacote(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = Path(tmp.name)
        (self.dist / "QT_Radar.exe").write_bytes(b"MZ ficticio")
        self.soma = hashlib.sha256(b"MZ ficticio").hexdigest().upper()
        (self.dist / "SHA256.txt").write_text(self.soma + "\r\n", encoding="ascii")

    def test_conteudo(self):
        (self.dist / "Resultados_QT").mkdir()
        (self.dist / "Resultados_QT" / "minimas.json").write_text("{}", encoding="utf-8")
        destino = empacotar.empacotar(self.dist)
        self.assertEqual(destino.name, f"QT_Radar_{qt.VERSAO}.zip")
        with zipfile.ZipFile(destino) as z:
            nomes = z.namelist()
            self.assertEqual(sorted(nomes), sorted([
                "QT_Radar.exe", "SHA256.txt", "LEIA_PRIMEIRO.txt", "docs/Modelo_ML.csv", "docs/Componentes.txt",
                "docs/licencas/LGPL-3.0.txt", "docs/licencas/GPL-3.0.txt"]))
            self.assertFalse([n for n in nomes if "Resultados" in n])
            self.assertEqual(z.read("docs/Modelo_ML.csv"), (RAIZ / "docs/Modelo_ML.csv").read_bytes())
            self.assertIn(b"GNU LESSER GENERAL PUBLIC LICENSE", z.read("docs/licencas/LGPL-3.0.txt"))
            for nome in ("docs/licencas/LGPL-3.0.txt", "docs/licencas/GPL-3.0.txt"):
                self.assertIn(nome, z.read("docs/Componentes.txt").decode("utf-8-sig"))

    def test_recusa_pacote_incompleto_ou_trocado(self):
        (self.dist / "SHA256.txt").write_text("0" * 64, encoding="ascii")
        with self.assertRaisesRegex(SystemExit, "não corresponde"):
            empacotar.empacotar(self.dist)
        (self.dist / "QT_Radar.exe").unlink()
        with self.assertRaisesRegex(SystemExit, "QT_Radar.exe"):
            empacotar.empacotar(self.dist)
        self.assertEqual(list(self.dist.glob("*.zip")), [])

    def test_fluxo_publica_o_pacote(self):
        s = ler(FLUXO)
        self.assertIn("dist/QT_Radar_*.zip", s)
        self.assertRegex(s, r"gh release create .*\$pacote entrega/dist/QT_Radar\.exe entrega/dist/SHA256\.txt")


class Textos(unittest.TestCase):
    def test_leia_primeiro(self):
        t = ler("LEIA_PRIMEIRO.txt")
        linhas = [linha for linha in t.splitlines() if linha.strip()]
        self.assertLessEqual(len(linhas), 12)
        self.assertIn("Abra QT_Radar.exe", linhas[1])
        for trecho in ("só o QT_Radar.exe", "Nunca apague essa pasta", "Salve os horários da Agenda de novo",
                       "SmartScreen", "não tem assinatura digital", "SHA-256", "Resultados_QT"):
            self.assertIn(trecho, t)
        self.assertIsNone(re.search(r"desativ|desligu|assim mesmo|exceção do antivírus", t, re.I))

    def test_readme(self):
        t = ler("README.md")
        self.assertNotIn("4,5", t)
        self.assertIn("nota mínima do vendedor de 4,0", t)
        self.assertEqual(float(qt.NOTA_VENDEDOR), 4.0)
        self.assertIn("**não é uma conferência**", t)
        for nome in MODULOS:
            self.assertIn(nome, t, f"{nome} falta na tabela de arquivos")

    def test_validacao_sem_hash_antigo(self):
        self.assertIsNone(re.search(r"\b[0-9A-Fa-f]{64}\b", ler("docs/Validacao.txt")))


class Regras(unittest.TestCase):
    """Nada é postado, enviado ou digitado pelo programa, e nenhuma dependência nova entra."""

    def test_nenhum_codigo_que_poste_ou_simule_teclado(self):
        proibido = re.compile(
            r"sendinput|keybd_event|mouse_event|sendkeys|setforegroundwindow|pyautogui|pynput|selenium|playwright"
            r"|smtplib|sendmail|wa\.me|(?:api|web)\.whatsapp|whatsapp://|t\.me/|api\.telegram|qtest"
            r"|sendbeacon|xmlhttprequest|\bfetch\(|websocket", re.I)
        for nome in MODULOS:
            achado = proibido.search(ler(nome))
            self.assertIsNone(achado, f"{nome}: {achado and achado[0]}")

    def test_unico_envio_e_a_consulta_da_shopee(self):
        envios = []
        for nome in MODULOS:
            for n in ast.walk(ast.parse(ler(nome))):
                if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in (
                        "Request", "urlopen", "HTTPSConnection", "HTTPConnection"):
                    corpo = {k.arg for k in n.keywords} & {"data", "method"} or len(n.args) > 1
                    if corpo:
                        envios.append((nome, ast.unparse(n.args[0])))
        self.assertEqual(envios, [("qt_radar.py", "SHOPEE_API")])

    def test_so_biblioteca_padrao_e_pyside(self):
        locais = {Path(nome).stem for nome in MODULOS}
        for nome in MODULOS:
            for n in ast.walk(ast.parse(ler(nome))):
                usados = [a.name for a in n.names] if isinstance(n, ast.Import) else (
                    [n.module] if isinstance(n, ast.ImportFrom) and n.module else [])
                for m in {u.split(".")[0] for u in usados}:
                    self.assertTrue(m in locais or m == "PySide6" or m in sys.stdlib_module_names, f"{nome}: {m}")


class Autoteste(unittest.TestCase):
    """O mesmo que o script faz com o .exe pronto, aqui com os fontes."""

    def rodar(self, *argumentos, codigo=None):
        ambiente = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "SHOPEE_APP_ID": "", "SHOPEE_APP_SECRET": "",
                    "PYTHONUTF8": "1", "APPDATA": self.tmp}
        alvo = ["-c", codigo] if codigo else [str(RAIZ / "iniciar_qt.py"), *argumentos]
        return subprocess.run([sys.executable, "-B", *alvo], cwd=RAIZ, env=ambiente, capture_output=True, timeout=90)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def test_interface_e_radar_automatico(self):
        r = self.rodar("--teste-interface")
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-2000:])
        self.assertNotIn(b"QThread", r.stderr)

    def test_radar_que_nao_para_sai_com_44(self):
        r = self.rodar(codigo=(
            "import sys, time, execucao_qt, iniciar_qt\n"
            "from PySide6.QtCore import QCoreApplication\n"
            "app = QCoreApplication([])\n"
            "def run(self):\n"
            "    self.estado.emit({'fase': 'sem_conta'})\n"
            "    time.sleep(30)\n"
            "execucao_qt.Vigia.run = run\n"
            "iniciar_qt.testar_vigia('x', prazo=0.3)\n"))
        self.assertEqual(r.returncode, 44, r.stderr.decode("utf-8", "replace")[-2000:])

    def test_pecas(self):
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        self.assertTrue(iniciar_qt.testar_pecas())
        self.assertIsNotNone(app)


if __name__ == "__main__":
    unittest.main()
