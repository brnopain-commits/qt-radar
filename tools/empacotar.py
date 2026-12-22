"""Monta o .zip que o usuário baixa: programa, instruções, modelo de CSV e licenças.

Uso: python tools/empacotar.py dist
Espera dist/QT_Radar.exe e dist/SHA256.txt. Cria dist/QT_Radar_<versão>.zip.
Resultados_QT nunca entra: o histórico dele mora na pasta que ele já usa e não pode ser trocado.
"""

import hashlib
from pathlib import Path
import sys
import zipfile

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import qt_radar as qt

DO_REPOSITORIO = (
    "LEIA_PRIMEIRO.txt",
    "docs/Modelo_ML.csv",
    "docs/Componentes.txt",
    "docs/licencas/LGPL-3.0.txt",
    "docs/licencas/GPL-3.0.txt",
)
DA_COMPILACAO = ("QT_Radar.exe", "SHA256.txt")


def empacotar(dist, versao=qt.VERSAO):
    dist = Path(dist)
    entradas = {nome: dist / nome for nome in DA_COMPILACAO}
    entradas.update({nome: RAIZ / nome for nome in DO_REPOSITORIO})
    faltam = [nome for nome, caminho in entradas.items() if not caminho.is_file()]
    if faltam:
        raise SystemExit("Faltam arquivos para o pacote: " + ", ".join(faltam))
    soma = hashlib.sha256(entradas["QT_Radar.exe"].read_bytes()).hexdigest()
    if entradas["SHA256.txt"].read_text(encoding="ascii").strip().lower() != soma:
        raise SystemExit("SHA256.txt não corresponde ao QT_Radar.exe.")
    destino = dist / f"QT_Radar_{versao}.zip"
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for nome, caminho in entradas.items():
            z.write(caminho, nome)
    with zipfile.ZipFile(destino) as z:
        if z.testzip() is not None or sorted(z.namelist()) != sorted(entradas):
            raise SystemExit("O pacote saiu diferente do esperado.")
    return destino


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print("Pacote pronto em", empacotar(sys.argv[1]))
