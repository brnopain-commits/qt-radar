# Compilação do QT Radar, a partir da raiz do projeto. Windows x64, no computador ou no GitHub Actions.
# Saída em dist: QT_Radar.exe, SHA256.txt e QT_Radar_<versão>.zip (o pacote para o usuário).
param([string]$Python = "python", [string]$Ambiente = ".venv-build", [switch]$Preparado)
$ErrorActionPreference = "Stop"
function Invoke-RadarCommand {
    param([string]$Executavel,[string[]]$Argumentos)
    & $Executavel @Argumentos
    if ($LASTEXITCODE -ne 0) { throw "Falha em $Executavel ($LASTEXITCODE)" }
}
Push-Location (Split-Path -Parent $PSScriptRoot)
$originalAppData = $env:APPDATA
$originalTest = $env:QT_RADAR_TESTE_REAL
$originalUtf8 = $env:PYTHONUTF8
$originalPlataforma = $env:QT_QPA_PLATFORM
$originalFontes = $env:QT_QPA_FONTDIR
try {
    $env:PYTHONUTF8 = "1"
    $env:QT_RADAR_TESTE_REAL = "0"
    $py = Join-Path $Ambiente "Scripts\python.exe"
    if (-not $Preparado) {
        Invoke-RadarCommand $Python @("-c", "import sys, struct; assert sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8")
        if (-not (Test-Path -LiteralPath $py)) { Invoke-RadarCommand $Python @("-m","venv",$Ambiente) }
        Invoke-RadarCommand $py @("-m","pip","install","--only-binary=:all:","--require-hashes","-r","tools/build-windows.lock")
    }
    $work = Join-Path (Get-Location).Path ("build\qa-" + [guid]::NewGuid().ToString("N"))
    $env:APPDATA = Join-Path $work "AppData"
    New-Item -ItemType Directory -Path $env:APPDATA -Force | Out-Null
    Invoke-RadarCommand (Join-Path $Ambiente "Scripts\ruff.exe") @("check",".")
    # Testes de janela sem depender da tela: a do GitHub é menor que as larguras testadas e o Windows
    # cortaria a janela. A plataforma offscreen não conhece as fontes do Windows; a pasta vai à parte.
    $env:QT_QPA_PLATFORM = "offscreen"
    $env:QT_QPA_FONTDIR = Join-Path $env:SystemRoot "Fonts"
    Invoke-RadarCommand $py @("-B","-m","unittest","discover","-s","tests")
    # Daqui em diante vale a plataforma de verdade, a mesma do computador do usuário.
    $env:QT_QPA_PLATFORM = $null
    $env:QT_QPA_FONTDIR = $null
    $versao = & $py -c "import qt_radar; print(qt_radar.VERSAO)"
    if ($LASTEXITCODE -ne 0 -or -not $versao) { throw "Falha ao ler a versão do programa" }
    $detalhes = Join-Path $work "versao.txt"
    Invoke-RadarCommand $py @("tools/versao_exe.py",$detalhes)
    # Alguns ambientes de Python distribuem uma lista de CAs rejeitadas junto de ssl.py.
    # Preservar os dados do runtime sem alterar as regras de verificação TLS.
    $tlsData = & $py -c "import ssl, pathlib; print(pathlib.Path(ssl.__file__).with_name('codex-rejected-cas.pem'))"
    if ($LASTEXITCODE -ne 0) { throw "Falha ao localizar o suporte HTTPS do Python" }
    $buildArgs = @("-m","PyInstaller","--onefile","--windowed","--noconfirm","--noupx","--name","QT_Radar","--icon","tools/radar.ico","--version-file",$detalhes)
    if (Test-Path -LiteralPath $tlsData -PathType Leaf) {
        $buildArgs += @("--add-data", "$tlsData;.")
    }
    Invoke-RadarCommand $py ($buildArgs + @("iniciar_qt.py"))
    $exe = (Resolve-Path -LiteralPath "dist\QT_Radar.exe").Path
    $gravada = (Get-Item -LiteralPath $exe).VersionInfo.ProductVersion
    if ("$gravada".Trim() -ne $versao) { throw "O executável diz '$gravada' e o programa é $versao" }
    function Test-RadarWindow {
        param([string[]]$Opcoes)
        $argsCaminho = @($Opcoes | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } })
        $teste = Start-Process -FilePath $exe -ArgumentList $argsCaminho -WindowStyle Hidden -PassThru -Wait
        if ($teste.ExitCode -ne 0) { throw "Teste do aplicativo falhou ($($teste.ExitCode)) $Opcoes" }
    }
    Test-RadarWindow @("--teste-local")
    Test-RadarWindow @("--teste-interface")
    Test-RadarWindow @("--demo","--loja","shopee","--maior-comissao","--paginas","2","--saida",$work)
    foreach ($loja in "Shopee", "MercadoLivre") {
        Test-RadarWindow @("--demo","--loja",$loja.ToLowerInvariant(),"--saida",$work)
        if (-not (Test-Path -LiteralPath (Join-Path $work "Demonstracao\$loja\Radar.html"))) { throw "Falta o painel de $loja" }
    }
    (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash | Out-File -FilePath "dist\SHA256.txt" -Encoding ascii
    Invoke-RadarCommand $py @("tools/empacotar.py","dist")
    Write-Output "Executável $versao testado em $exe"
}
finally {
    $env:APPDATA = $originalAppData
    $env:QT_RADAR_TESTE_REAL = $originalTest
    $env:PYTHONUTF8 = $originalUtf8
    $env:QT_QPA_PLATFORM = $originalPlataforma
    $env:QT_QPA_FONTDIR = $originalFontes
    Pop-Location
}

