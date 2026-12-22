"""Ponto de entrada do aplicativo Windows. Com argumentos, mantém as rotinas antigas."""

import os
from pathlib import Path
import sys
import tempfile
import time


def testar_vigia(pasta, prazo=3.0):
    """Liga o radar automático sem conta. True se ele percebe isso.

    Se a thread não parar no prazo, sai com 44 aqui mesmo: destruir uma QThread viva derruba o
    processo e esconderia o motivo."""
    from PySide6.QtCore import QCoreApplication

    from execucao_qt import Vigia

    fases = []
    vigia = Vigia(pasta, {})
    vigia.estado.connect(lambda dados: fases.append(dados["fase"]))
    vigia.start()
    limite = time.monotonic() + 10
    while "sem_conta" not in fases and time.monotonic() < limite:
        time.sleep(0.01)
        QCoreApplication.processEvents()
    vigia.encerrar()
    if not vigia.wait(int(prazo * 1000)):
        os._exit(44)
    return fases == ["sem_conta"]


def testar_pecas():
    """Módulos novos e leitores de imagem que a compilação poderia deixar de fora."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage, QImageReader

    try:
        import ciclo  # noqa: F401 - usado pelo motor; aqui só importa estar no pacote
        import dupla  # noqa: F401 - idem
        import fotos
        import mensagem
    except ImportError:
        return False
    imagem = QImage(300, 300, QImage.Format_RGB32)
    imagem.fill(0x336699)
    dados = QByteArray()
    saida = QBuffer(dados)
    saida.open(QIODevice.WriteOnly)
    if not imagem.save(saida, "JPG"):
        return False
    foto = fotos.reduzir(bytes(dados))
    formatos = {bytes(f) for f in QImageReader.supportedImageFormats()}
    return foto is not None and foto.width() == fotos.LADO and b"webp" in formatos and bool(mensagem.AVISO)


def teste_interface():
    """Usa o plugin nativo de janelas sem exibir telas e sem ler a conta.

    Saída: 0 certo, 41 a 43 janela, 44 radar automático não ligou ou não parou, 45 falta uma peça no pacote."""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication

    import desktop_qt as ui

    with tempfile.TemporaryDirectory(prefix="qt-teste-") as tmp:
        os.environ["APPDATA"] = str(Path(tmp) / "perfil")
        for nome in ("SHOPEE_APP_ID", "SHOPEE_APP_SECRET"):
            os.environ.pop(nome, None)
        app = QApplication([])
        ui.configurar(app)
        janela = ui.Radar(Path(tmp) / "saida", isolado=True)
        janela.setAttribute(Qt.WA_DontShowOnScreen, True)
        janela.show()
        rodadas = []

        def observar():
            if janela.trabalho:
                return
            if not janela.isVisible() or janela.status_titulo.text() != "Demonstração pronta":
                app.exit(41)
                return
            janela.ver.click()
            if janela.tela.currentIndex() != 1 or janela.itens.count() != 3:
                app.exit(42)
                return
            janela.selecionar(0)
            rodadas.append(1)
            if len(rodadas) == 1:
                janela.demo.click()
            else:
                app.exit(0)

        timer = QTimer(janela)
        timer.timeout.connect(observar)
        timer.start(100)
        janela.demo.click()
        QTimer.singleShot(25000, lambda: app.exit(43))
        saida = app.exec()
        timer.stop()
        if janela.trabalho:
            janela.trabalho.parar.set()
            janela.trabalho.wait()
        janela.close()
        if saida == 0 and not testar_pecas():
            saida = 45
        if saida == 0 and not testar_vigia(Path(tmp) / "saida"):
            saida = 44
        return saida


def main():
    # Um binário Windows sem console não tem streams padrão.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 - stream padrão durante todo o processo
    if sys.stderr is None:
        sys.stderr = sys.stdout
    if sys.argv[1:] == ["--teste-interface"]:
        return teste_interface()
    if len(sys.argv) > 1:
        import qt_radar

        return qt_radar.principal()
    from desktop_qt import abrir_aplicativo

    return abrir_aplicativo()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as erro:
        import rotina

        rotina.configurar_log()
        rotina.log().error("Inicialização interrompida (%s)", type(erro).__name__)
        if os.name == "nt" and len(sys.argv) == 1:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None, "Erro ao iniciar a janela do QT Radar. Confira a instalação.", "QT Radar", 16
            )
        sys.exit(1)
