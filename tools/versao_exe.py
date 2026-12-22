"""Escreve o arquivo que faz Propriedades > Detalhes do QT_Radar.exe mostrar a versão.

Uso: python tools/versao_exe.py destino.txt
A versão vem de qt_radar.VERSAO. Não há nome de empresa: o programa não é assinado.
"""

from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qt_radar as qt

MODELO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numeros}, prodvers={numeros}, mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable("041604B0", [
      StringStruct("FileDescription", "QT Radar"),
      StringStruct("FileVersion", "{versao}"),
      StringStruct("InternalName", "QT_Radar"),
      StringStruct("OriginalFilename", "QT_Radar.exe"),
      StringStruct("ProductName", "QT Radar"),
      StringStruct("ProductVersion", "{versao}")])]),
    VarFileInfo([VarStruct("Translation", [0x0416, 1200])])
  ]
)
"""


def conteudo(versao=qt.VERSAO):
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", versao):
        raise SystemExit(f"VERSAO fora do formato X.Y.Z: {versao}")
    return MODELO.format(versao=versao, numeros=(*map(int, versao.split(".")), 0))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    Path(sys.argv[1]).write_text(conteudo(), encoding="utf-8")
