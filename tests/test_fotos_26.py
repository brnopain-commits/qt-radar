"""Fotos: rede falsa, cache temporário. Nenhum caso pode emitir ou derrubar quando algo dá errado."""

from email.message import Message
import io
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QIODevice, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

import fotos

URL = "https://cf.shopee.com.br/file/abc"


def imagem(lado=600, alto=300, formato="PNG", cor=Qt.red, alfa=False):
    img = QImage(lado, alto, QImage.Format_ARGB32 if alfa else QImage.Format_RGB32)
    img.fill(cor)
    dados = QByteArray()
    saida = QBuffer(dados)
    saida.open(QIODevice.WriteOnly)
    assert img.save(saida, formato)
    return bytes(dados)


class Resposta(io.BytesIO):
    def __init__(self, corpo, url, status=200, tamanho=None):
        super().__init__(corpo)
        self.url, self.status, self.headers = url, status, Message()
        if tamanho is not None:
            self.headers["Content-Length"] = str(tamanho)

    def geturl(self):
        return self.url


class Rede:
    """abrir(req, timeout): devolve o que cada teste mandar e anota os pedidos."""

    def __init__(self, fabrica):
        self.fabrica = fabrica
        self.pedidos = []
        self.juntos = self.maximo = 0

    def __call__(self, req, timeout=None):
        self.pedidos.append((req, timeout))
        self.juntos += 1
        self.maximo = max(self.maximo, self.juntos)
        try:
            return self.fabrica(req.full_url)
        finally:
            self.juntos -= 1


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "fotos"
        p = patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("rede"))
        p.start()
        self.addCleanup(p.stop)
        self.chegou = []

    def fotos(self, fabrica):
        rede = Rede(fabrica)
        f = fotos.Fotos(self.cache, abrir=rede)
        f.pronta.connect(lambda url, img: self.chegou.append((url, img)))
        self.addCleanup(f.encerrar)
        return f, rede

    def esperar(self, f, limite=5):
        fim = time.monotonic() + limite
        while f._tarefa is not None:
            self.assertLess(time.monotonic(), fim)
            time.sleep(0.003)
        QCoreApplication.processEvents()

    def nada(self, fabrica, url=URL, pedidos=1):
        f, rede = self.fotos(fabrica)
        self.assertIsNone(f.pedir(url))
        self.esperar(f)
        self.assertEqual(self.chegou, [])
        self.assertEqual(len(rede.pedidos), pedidos)
        self.assertIsNone(f.pedir(url))  # falhou: não insiste por 10 min
        self.esperar(f)
        self.assertEqual(len(rede.pedidos), pedidos)
        self.assertEqual(list(self.cache.glob("*")), [])
        return f, rede


class Caminho(Base):
    def test_baixa_reduz_e_lembra(self):
        f, rede = self.fotos(lambda u: Resposta(imagem(), u))
        self.assertIsNone(f.pedir(URL))
        self.esperar(f)
        self.assertEqual([u for u, _ in self.chegou], [URL])
        img = self.chegou[0][1]
        self.assertEqual((img.width(), img.height()), (240, 120))
        self.assertEqual(f.pedir(URL).size(), img.size())
        req, tempo = rede.pedidos[0]
        self.assertEqual((len(rede.pedidos), tempo), (1, 8))
        self.assertEqual({k.lower() for k in req.headers}, {"accept", "user-agent"})  # sem credencial
        self.assertIsNone(req.data)

    def test_cache_evita_a_rede_na_proxima_abertura(self):
        for alfa, final in ((False, ".jpg"), (True, ".png")):
            url = URL + final
            f, _ = self.fotos(lambda u, a=alfa: Resposta(imagem(alfa=a, cor=Qt.transparent if a else Qt.red), u))
            f.pedir(url)
            self.esperar(f)
            self.assertEqual(len(list(self.cache.glob("*" + final))), 1)
            self.chegou.clear()
            outra, rede = self.fotos(lambda u: self.fail("foi à rede"))
            outra.pedir(url)
            self.esperar(outra)
            self.assertEqual(([u for u, _ in self.chegou], rede.pedidos), ([url], []))
            self.assertEqual(self.chegou[0][1].hasAlphaChannel(), alfa)
            self.chegou.clear()

    def test_cache_estragado_baixa_de_novo(self):
        f, _ = self.fotos(lambda u: Resposta(imagem(), u))
        f.pedir(URL)
        self.esperar(f)
        next(self.cache.glob("*.jpg")).write_bytes(b"lixo")
        outra, rede = self.fotos(lambda u: Resposta(imagem(), u))
        outra.pedir(URL)
        self.esperar(outra)
        self.assertEqual((len(rede.pedidos), len(self.chegou)), (1, 2))

    def test_uma_por_vez_e_sem_repetir(self):
        def lenta(u):
            time.sleep(0.02)
            return Resposta(imagem(50, 50), u)

        f, rede = self.fotos(lenta)
        urls = [f"{URL}{i}" for i in range(8)]
        for u in urls * 3:
            f.pedir(u)
        self.esperar(f)
        self.assertEqual([r.full_url for r, _ in rede.pedidos], urls)
        self.assertEqual(rede.maximo, 1)
        self.assertEqual(len(self.chegou), 8)
        self.assertEqual(self.chegou[0][1].width(), 50)  # pequena não é ampliada

    def test_chega_na_thread_da_janela(self):
        onde = []
        f, _ = self.fotos(lambda u: Resposta(imagem(), u))
        f.pronta.connect(lambda *_: onde.append(threading.current_thread() is threading.main_thread()))
        f.pedir(URL)
        self.esperar(f)
        self.assertEqual(onde, [True])

    def test_pasta_sem_gravacao_mostra_mesmo_assim(self):
        self.cache.parent.mkdir(exist_ok=True)
        self.cache.write_text("um arquivo no lugar da pasta", encoding="utf-8")
        f, _ = self.fotos(lambda u: Resposta(imagem(), u))
        f.pedir(URL)
        self.esperar(f)
        self.assertEqual(len(self.chegou), 1)


class Recusas(Base):
    def test_endereco(self):
        ruins = ("", None, 5, "http://cf.shopee.com.br/a", "https://golpe.example/a", "https://shopee.com.br/a",
                 "https://cf.shopee.com.br.golpe.example/a", "https://falsashopee.com.br/a", "file:///etc/passwd",
                 "https://u:s@cf.shopee.com.br/a", "https://cf.shopee.com.br:444/a", "https://cf.shopee.com.br/a b",
                 "https://golpe.example\\.shopee.com.br/a", "https://golpe.example/.shopee.com.br",
                 "https://cf.shopee.com.br/\na", "https://[::1/a", "https://http2.mlstatic.com/a.jpg")
        f, rede = self.fotos(lambda u: self.fail("foi à rede"))
        for url in ruins:
            self.assertIsNone(f.pedir(url))
            self.assertIsNone(f._tarefa, url)
        self.assertEqual(rede.pedidos, [])
        for url in (URL, "https://down-br.img.susercontent.com/file/x"):
            self.assertTrue(fotos.endereco_ok(url))

    def test_redirecionamento_recusado_pelo_abridor(self):
        def recusa(u):
            raise HTTPError(u, 302, "Found", Message(), None)

        self.nada(recusa)

    def test_redirecionamento_que_escapou(self):
        self.nada(lambda u: Resposta(imagem(), "https://golpe.example/a"))

    def test_grande_demais(self):
        self.nada(lambda u: Resposta(b"x", u, tamanho=3 * 1024 * 1024))
        self.nada(lambda u: Resposta(imagem() + b"\0" * 3 * 1024 * 1024, u), URL + "2")

    def test_nao_e_imagem(self):
        self.nada(lambda u: Resposta(b"<html><body>bloqueado</body></html>", u))
        self.nada(lambda u: Resposta(b"", u), URL + "2")
        self.nada(lambda u: Resposta(b"<svg xmlns='http://www.w3.org/2000/svg' width='9' height='9'/>", u), URL + "3")
        self.nada(lambda u: Resposta(imagem()[:80], u), URL + "4")
        self.nada(lambda u: Resposta(imagem(), u, status=206), URL + "5")

    def test_bomba_de_pixels(self):
        with patch.object(fotos, "PIXELS", 1000):
            self.nada(lambda u: Resposta(imagem(100, 100), u))

    def test_tempo_esgotado(self):
        def estoura(u):
            raise TimeoutError

        self.nada(estoura)

        class Gotejando(Resposta):
            def read1(self, n=-1):
                time.sleep(0.03)
                return b"x"

        with patch.object(fotos, "TEMPO", 0.1):
            inicio = time.monotonic()
            self.nada(lambda u: Gotejando(b"", u), URL + "2")
            self.assertLess(time.monotonic() - inicio, 2)

    def test_tenta_de_novo_depois_do_prazo(self):
        f, rede = self.nada(lambda u: Resposta(b"x", u))
        f._falhas[URL] -= fotos.NOVA_TENTATIVA + 1
        f.pedir(URL)
        self.esperar(f)
        self.assertEqual(len(rede.pedidos), 2)

    def test_uma_falha_nao_para_a_fila(self):
        f, _ = self.fotos(lambda u: Resposta(b"x" if u.endswith("1") else imagem(), u))
        for i in range(3):
            f.pedir(f"{URL}{i}")
        self.esperar(f)
        self.assertEqual([u[-1] for u, _ in self.chegou], ["0", "2"])


class Limites(Base):
    def test_cache_nao_passa_do_limite_e_apaga_as_antigas(self):
        self.cache.mkdir(parents=True)
        alheio = self.cache / "anotacao.txt"
        alheio.write_text("dele", encoding="utf-8")
        f, _ = self.fotos(lambda u: Resposta(imagem(240, 240), u))
        f.pedir(URL + "0")
        self.esperar(f)
        uma = next(self.cache.glob("*.jpg")).stat().st_size
        primeira = next(self.cache.glob("*.jpg")).name
        os.utime(self.cache / primeira, (1, 1))
        with patch.object(fotos, "LIMITE_CACHE", uma * 5):
            for i in range(1, 12):
                f.pedir(f"{URL}{i}")
                self.esperar(f)
                total = sum(a.stat().st_size for a in self.cache.glob("*.*") if a != alheio)
                self.assertLessEqual(total, uma * 5)
        self.assertEqual(len(self.chegou), 12)
        self.assertFalse((self.cache / primeira).exists())
        self.assertTrue(alheio.exists())
        self.assertGreaterEqual(len(list(self.cache.glob("*.jpg"))), 3)

    def test_memoria_limitada(self):
        with patch.object(fotos, "NA_MEMORIA", 3):
            f, _ = self.fotos(lambda u: Resposta(imagem(20, 20), u))
            for i in range(6):
                f.pedir(f"{URL}{i}")
            self.esperar(f)
        self.assertEqual(len(f._memoria), 3)
        self.assertIsNotNone(f.pedir(URL + "5"))

    def test_encerrar_com_download_preso(self):
        entrou, solta = threading.Event(), threading.Event()
        self.addCleanup(solta.set)

        def preso(u):
            entrou.set()
            solta.wait(10)
            return Resposta(imagem(), u)

        f, rede = self.fotos(preso)
        f.pedir(URL)
        f.pedir(URL + "2")
        self.assertTrue(entrou.wait(3))
        inicio = time.monotonic()
        f.encerrar()
        self.assertLess(time.monotonic() - inicio, 0.5)
        solta.set()
        self.esperar(f)
        self.assertEqual((self.chegou, len(rede.pedidos)), ([], 1))
        self.assertIsNone(f.pedir(URL + "3"))
        self.assertIsNone(f._tarefa)

    def test_janela_destruida_no_meio(self):
        import shiboken6

        entrou, solta = threading.Event(), threading.Event()

        def lenta(u):
            entrou.set()
            solta.wait(5)
            return Resposta(imagem(), u)

        f = fotos.Fotos(self.cache, abrir=Rede(lenta))
        f.pedir(URL)
        self.assertTrue(entrou.wait(3))
        tarefa = f._tarefa
        shiboken6.delete(f)
        solta.set()
        tarefa.join(5)
        self.assertFalse(tarefa.is_alive())


if __name__ == "__main__":
    unittest.main()
