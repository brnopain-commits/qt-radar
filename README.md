# QT Radar 2.3

Mostra ofertas **reais** de afiliado da **Shopee** e do **Mercado Livre** sem você precisar buscar. O programa atualiza sozinho nos horários que você escolher, confere se o preço caiu de verdade e junta tudo num painel "Ofertas de hoje". Você abre, escolhe e copia a mensagem pronta.

O programa só mostra. Ele **não posta**, não compra e não envia mensagens: postar é sempre com você.

## Como começar (sem instalar Python)

1. Neste repositório, abra **Releases** (coluna da direita) e baixe o `QT_Radar.exe` da versão mais recente.
2. Coloque o arquivo numa pasta própria, por exemplo `Documentos\QT Radar`. Os painéis ficam numa subpasta `Resultados_QT` ao lado dele.
3. Dê dois cliques. Na primeira vez, o Windows pode mostrar "O Windows protegeu o computador", porque o programa não tem assinatura digital. Clique em **Mais informações** e depois em **Executar assim mesmo**.
4. Tecle **Enter**. Na primeira vez, ele pede o AppID e a senha da Shopee e guarda os dois.
5. Escolha **6** para agendar as atualizações (por exemplo 09:00, 13:00 e 19:00). A partir daí as ofertas aparecem sozinhas.

| Tecla | O que faz |
|---|---|
| Enter | Atualiza as ofertas de hoje com os nichos prontos (Tech e Casa, 20 temas) |
| 1 | Muda os temas (ficam guardados) e atualiza |
| 2 | Busca no Mercado Livre |
| 3 | Demonstração com dados fictícios |
| 4 | Testa a conexão com a Shopee por partes |
| 5 | Apaga o AppID e a senha salvos |
| 6 | Agenda as atualizações automáticas (ou remove, com R) |
| 7 | Atualiza dando preferência ao que paga mais comissão |

## Ofertas reais: o selo de cada oferta

| Selo | Quando aparece |
|---|---|
| **Oferta verificada** | Há pelo menos 7 dias de histórico, o preço está 10% ou mais abaixo da mediana e é o menor (ou quase o menor) dos últimos 30 dias |
| **Provável** | Nada suspeito, mas ainda sem histórico suficiente para provar a queda. Ganha pontos com loja oficial ou preferida, nota alta, muitas vendas e comissão alta |
| **Suspeita** | Desconto anunciado sem queda real no histórico, preço que subiu para "cair" depois, variação barata usada como isca, desconto de 80% ou mais, produto fora do tema, acessório no lugar do produto, termos como "réplica" ou "brinde", nota baixa ou poucas vendas |

O painel mostra só verificadas e prováveis por padrão. As suspeitas ficam escondidas, com um botão para ver mesmo assim, e não entram no `Revisar.csv`. O histórico se forma sozinho com as atualizações agendadas: depois de 7 dias, as quedas reais passam a ganhar o selo verde.

## Atualização automática

- Com a opção **6**, o Windows roda o QT Radar nos horários escolhidos, sem perguntar nada e sem abrir janela.
- Um aviso aparece no canto da tela só quando surge uma **oferta verificada nova**. Clicar no aviso tenta abrir o painel. Se o Windows não abrir, abra `Resultados_QT\Shopee\Radar.html`.
- O computador precisa estar ligado. Se estiver desligado no horário, a atualização roda quando ele ligar (quando o Windows permitir).
- Duas atualizações nunca rodam ao mesmo tempo.

## O painel "Ofertas de hoje"

`Resultados_QT\Shopee\Radar.html` junta todas as atualizações do dia. O que apareceu desde a última vez ganha o selo **Nova**.

- **Copiar mensagem**: texto pronto para o WhatsApp, com o seu link e o aviso de link de afiliado.
- **✏️ Mensagem**: edite o modelo (marcadores como {nome}, {preco}, {link} e {cupom}) e o cupom. O aviso de link de afiliado fica sempre no final.
- **Já postei**: marca a oferta e esconde por 7 dias, para não repetir no grupo. Dá para desfazer.
- **Copiar selecionadas** e **Copiar top 5**: juntam várias mensagens de uma vez.
- Gráfico de preço dos últimos 30 dias em cada cartão.
- Filtros por selo, tema e "Só novas", busca por nome e ordenação.
- **Seus ganhos**: comissões dos últimos 30 dias na Shopee (confirmadas e pendentes) e o que mais rendeu. A Shopee costuma atualizar esse relatório com 1 a 2 dias de atraso.

`Revisar.csv` e `Priorizar.csv` continuam saindo no formato de 13 colunas. Feche o CSV no Excel antes da próxima atualização.

## Credenciais da Shopee

No painel de afiliados da Shopee, abra **Open API** e copie o **AppID** e a **Senha**.

- Na primeira atualização, o programa pede os dois. Para colar, clique com o **botão direito** dentro da janela preta. A senha aparece como `*****`.
- Responda **S** em "Guardar neste computador". O AppID e a senha ficam guardados com a proteção do Windows, só para o seu usuário neste computador, em `%APPDATA%\QT Radar\shopee.dat`.
- Se trocar a senha na Shopee (botão **Redefinir**), use a opção **5** e digite a nova na próxima atualização.
- Nunca mande a senha por chat, e-mail ou print. O registro de erros e o diagnóstico escondem senhas e tokens.

## Quando não aparece nada

O painel mostra o motivo e o teste da conexão com a Shopee. Na janela do programa, o diagnóstico (sem senhas) já vai para a área de transferência: é só colar no suporte. O registro fica em `%APPDATA%\QT Radar\qt_radar.log`.

O erro 10000 é interno da Shopee, não da sua senha. O programa tenta de novo sozinho e com formas mais simples de consulta. Se persistir, tente em alguns minutos e confira no painel de afiliados > Open API se o app está ativo.

## Mercado Livre

Precisa de um access token OAuth de uma aplicação criada no DevCenter do Mercado Livre, normalmente pelo administrador da conta. O token vence em poucas horas e o programa não o renova sozinho.

## Linha de comando

```
QT_Radar.exe --loja shopee --tema "air fryer" --tema "smartwatch" --nota 4.7 --vendas 200 --historico --abrir
QT_Radar.exe --loja shopee --maior-comissao --historico --abrir
QT_Radar.exe --help
```

Filtros padrão da Shopee: preço a partir de R$ 50, nota 4,5 ou mais e pelo menos 50 vendas.

## Antes de divulgar

- Confira produto, loja, preço final com frete e cupom no carrinho.
- Inclua a menção de link de afiliado em toda divulgação. A mensagem copiada já traz.
- Divulgue só para quem pediu para receber (canal ou grupo próprio). Envio em massa para quem não pediu leva ao bloqueio do número no WhatsApp.

## Limitações conhecidas

- O aviso do Windows aparece como "Windows PowerShell", e o clique pode não abrir o painel em todo Windows.
- Em computador de empresa, uma política pode bloquear o agendamento.
- O selo usa regras próprias, não da Shopee nem do Mercado Livre. Ele reduz o risco, mas não substitui conferir no carrinho.

## Para desenvolvedores

Python 3.10+, só biblioteca padrão. Módulos: `qt_radar.py` (programa e menu), `painel_web.py` (painel), `verificacao.py` (selo de oferta real), `ganhos.py` (relatório de comissões), `rotina.py` (agendamento, aviso, registro, trava).

```
python -m unittest discover -s tests -v
ruff check .
python tools/ver_painel.py   # capturas do painel no Chrome headless
```

Cada envio para `main` roda a verificação de qualidade e os testes no Windows, gera o `.exe`, testa o modo demonstração e publica uma nova versão em Releases.
