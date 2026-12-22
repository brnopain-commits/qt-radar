# QT Radar 2.7.0

1. Abra QT_Radar.exe com dois cliques. A janela fica aberta até você sair.

2. Na primeira vez, cadastre o acesso da Shopee em Conexões e use Testar conexão. Se o código 10000 aparecer mesmo com testes positivos, tente de novo mais tarde. Não redefina a senha apenas por esse código.

3. As ofertas da Shopee aparecem sozinhas no topo da tela inicial, sem pesquisar. Com a janela aberta, o radar olha um tema a cada 2 minutos e a lista muda. Ver todas leva à lista inteira, em Resultados.

4. No cartão, Abrir mostra a oferta na Shopee e consulta o preço de novo. Depois disso, Copiar leva um texto simples. Veja preço e frete na Shopee antes de postar.

5. Para pesquisar outro produto, digite os termos separados por vírgulas e clique em Buscar ofertas. O que você busca entra nos temas do radar. Cancelar busca pode levar alguns segundos. Em Resultados, o Painel completo faz a conferência com frete e concorrente.

6. Para Mercado Livre, use um token autorizado ou Importar CSV. Há um modelo na pasta docs.

7. Agenda faz buscas da Shopee com a janela fechada, nos temas do radar e com os filtros padrão. Alterar os horários substitui os agendamentos antigos. **Mudou a pasta do programa? Salve os horários da Agenda de novo**, porque eles guardam o caminho do arquivo antigo.

8. Demonstração funciona sem login e usa exemplos fictícios. O programa não envia mensagens nem faz compras.

**Para atualizar**, substitua só o QT_Radar.exe dentro da pasta que você já usa. Não apague a pasta: o histórico que libera o selo de queda está em Resultados_QT, ao lado do programa.

O executável não possui assinatura digital, por isso o Windows pode mostrar um aviso. Confirme a origem e compare o SHA-256 com o de SHA256.txt antes de decidir abrir. Não compartilhe a pasta Resultados_QT ou credenciais de afiliado. Não há garantia de disponibilidade ou preço.

## O radar automático

- Os temas são os últimos seis que você buscou mais os vinte prontos, sem repetir. Cada visita olha um tema e grava a lista na hora. Um tema novo ou parado há mais de 90 minutos passa na frente.
- O radar usa no máximo 200 consultas por hora. Se a Shopee pedir para parar, ele para e volta sozinho mais tarde. Quando um tema falha, a lista boa continua na tela, com a idade de cada oferta.
- NOVO marca um produto que não aparecia há 7 dias ou que baixou 3% ou mais desde a visita anterior. A marca dura 30 minutos. A primeira visita de um tema não gera NOVO.
- Uma busca sua tem prioridade: o radar pausa, espera a busca terminar e continua de onde parou. Se duas janelas estiverem abertas, elas dividem o mesmo limite.
- As fotos vêm dos servidores de imagem da Shopee, sem usar a sua conta, e ficam guardadas em %APPDATA%\QT Radar\fotos, até 50 MB.

## Dois caminhos para copiar

| | Cartão | Painel completo |
| --- | --- | --- |
| Para quê | Texto simples: nome, preço, nota e link | Texto com frete, cupom e classificação POSTA |
| O que o programa exige | Nível, link de afiliado, vendedor aprovado, consulta de menos de 30 minutos e Abrir há menos de 15 | O mesmo, mais total, frete, concorrente, mediana e quatro confirmações suas |
| Preço que muda conforme a opção | Sai como "a partir de" | Bloqueado |
| Diz que é bom negócio | Não. Só cita o preço de costume quando a queda foi verificada | Sim, com os cortes abaixo |

O cartão **não é uma conferência**. Abrir a oferta libera o texto, mas o programa não sabe se você olhou o carrinho. A marca Já postei do cartão fica no computador por 7 dias. A do painel fica no navegador, e uma não aparece na outra.

## Trabalhar em dupla

Em Conexões, Trabalhar em dupla faz o Já postei do cartão valer em mais de um computador. Não há servidor: vocês usam uma pasta compartilhada do Google Drive ou do OneDrive, que precisa estar instalado e aberto nos dois.

1. Crie uma pasta, compartilhe com a outra pessoa como editor e confira se ela aparece no Explorador de Arquivos dos dois computadores.
2. Em cada computador, clique em Ligar, escreva o nome de quem usa e escolha essa mesma pasta.
3. Quando aparecer "Ligado com", a oferta marcada em um sai do topo do outro. Em Resultados aparece quem postou e quando.

A marca leva o tempo que o Drive levar. Nesse intervalo os dois ainda podem postar a mesma oferta. Se a pasta sumir, o Já postei local continua valendo e é enviado quando ela voltar. Só quem marcou pode desfazer. Vão para a pasta o nome, o número do produto e a hora, nunca senha, link ou preço. Listas, preços e a marca do Painel completo não são compartilhados.

## Da pesquisa à mensagem no Painel completo

- A pesquisa padrão da Shopee percorre até duas páginas de vinte itens por tema. Com os vinte temas originais, o teto teórico é 800 registros brutos. A API pode entregar menos, repetir itens ou restringir o acesso. Páginas curtas ou repetidas interrompem a busca. O piso padrão é R$ 50, com 50 vendas e nota mínima do vendedor de 4,0. Loja oficial dispensa a nota.
- O selo de queda usa a mediana das mínimas diárias de pelo menos sete dias anteriores observados nos últimos trinta. Exige 10% ou mais de queda e valor no máximo 3% acima da mínima. Várias consultas no mesmo dia contam uma vez. A série da Shopee passa a incluir loja e item. São necessários sete dias de coleta. Uma faixa de preços não alimenta a série de preço único.
- O Radar identifica sinais de risco, como variantes, acessórios, descontos inflados e mudança de preço ou vendedor. A nota do produto e o número de vendas não comprovam a reputação do vendedor. Na Shopee, a cópia exige uma loja com selo identificado e link de afiliado retornado. Confirme o estoque e as avaliações recentes. Sem confirmação, descarte.
- Abra o anúncio, confira a variante e simule o carrinho. Use Conferir oferta e informe o total com frete e cupom já incluídos. Preencha o frete separadamente para discriminar o custo. Some o fantasma só se o total ainda incluir um benefício pessoal que seu público não recebe. Registre o código por item e as condições, inclusive se houver restrição ao app, pagamento ou assinatura.
- Informe a mediana com entrega e a outra loja confiável com entrega, para a mesma opção, pagamento, quantidade e CEP. A mediana sugerida no painel é do produto sem entrega. Corrija se necessário. Se faltar histórico próprio, use apenas uma série comparável de sete dias ou mais que você tenha verificado. Sem referência, deixe o item pendente. Os valores e a titularidade do link são conferidos por você.
- A economia usa o menor dos dois valores de referência. A partir de 10% recebe POSTA, de 15% POSTA FORTE e de 25% POSTA AGORA. São cortes internos conservadores. Com menos de 10%, o programa bloqueia a cópia. O selo histórico por si só não libera a mensagem.
- A consulta vale 30 minutos desde a coleta. A conferência vale até 15 minutos na aba, limitada pela consulta. Uma mudança nos dados invalida a revisão. O botão de cópia exige uma revisão válida. O Top 5 também exige a queda histórica verificada e pode retornar menos produtos. As ofertas marcadas Já postei ficam bloqueadas por sete dias e a marca pode ser desfeita.
- O arquivo Revisar.csv contém candidatos sem suspeita e Priorizar.csv contém quedas verificadas acima do corte configurado. Ambos mantêm as 13 colunas. São listas de triagem. Feche o CSV no Excel antes de atualizar. O histórico de postagens usa o armazenamento do navegador e pode se perder se trocar de navegador, limpar os dados ou mover o painel.
- O relatório de comissão separa concluídas sujeitas à validação e pendentes. Confirme recebimentos no portal do afiliado. As credenciais ficam fora do HTML. Trate as pastas de resultados como privadas, pois podem conter links de afiliado e valores de comissão.

## Mercado Livre por CSV

Abra docs/Modelo_ML.csv no Excel, mantenha o cabeçalho e salve em UTF-8 com ponto e vírgula. Informe um registro por anúncio. Preencha o ID do anúncio, a variante, o ID numérico da loja, o nome da loja, o produto, o preço sem cupom, estoque, loja oficial conferida, URL direta HTTPS e horário de Brasília. Os dois campos de confirmação exigem “sim”. A conferência deve ter menos de 30 minutos. Um erro rejeita o arquivo com indicação da linha.

Exemplo fictício de formato. Substitua todos os dados por um anúncio real conferido.

~~~text
MLB1234567890;220V;789;Loja fictícia;Fritadeira teste;249,99;sim;sim;https://produto.mercadolivre.com.br/MLB-1234567890;20/12/2026 11:55
~~~

Na tela de busca, escolha Mercado Livre e use Importar CSV. O resultado fica em Resultados_QT/MercadoLivreManual/Radar.html. A busca por token usa Resultados_QT/MercadoLivre/Radar.html. Para copiar, gere seu link de afiliado no portal oficial. Use meli.la ou www.mercadolivre.com.br/sec/ e confira o destino. O formato do link não prova a atribuição de uma comissão.

## Exemplos de linha de comando

Use o diretório dos fontes com Python para ver a saída no terminal. O executável abre uma janela gráfica quando iniciado sem argumentos e executa tarefas agendadas sem abrir console.

~~~powershell
python qt_radar.py --demo --loja mercadolivre --abrir
python qt_radar.py --loja shopee --tema "air fryer" --paginas 2 --limite 20 --nota 4.7 --vendas 200 --historico --abrir
python qt_radar.py --lista-ml "ofertas.csv" --abrir
python qt_radar.py --conferir --preco 249 --frete 25 --total 274 --mediana 339 --concorrente 269 --comparavel
python qt_radar.py --conferir --ajuda
~~~

A calculadora de preço em linha de comando aceita cupons percentuais ou fixos, teto, mínimo, benefício pessoal e desconto já aplicado. Ela não confere o vendedor nem libera o painel. O parâmetro --fantasma corrige o preço de entrada antes de simular o cupom. No terminal, informe em --total o valor final público já ajustado. Divergências exigem revisão. No formulário, o ajuste é somado ao total informado.

## Desenvolvimento

O núcleo de consulta usa Python 3.10+ e biblioteca padrão. A interface gráfica usa PySide6 Essentials e Shiboken 6.10.3. Para reproduzir o pacote, use Windows x64 com Python 3.12, Node.js 22 para os testes do JavaScript e PowerShell. O arquivo tools/build-windows.lock fixa as versões e os hashes das ferramentas. Execute os comandos a partir da pasta do código.

~~~powershell
python -B -m unittest discover -s tests -v
.\tools\compilar_windows.ps1
~~~

O script prepara um ambiente virtual, executa Ruff e os testes, cria o executável com PyInstaller, testa as demonstrações, a janela e o radar automático no próprio executável e grava em dist o SHA-256 e o pacote QT_Radar_X.Y.Z.zip. As verificações que criam tarefas e alteram a área de transferência do Windows exigem habilitação explícita com QT_RADAR_TESTE_REAL=1 em um perfil isolado, fora do script de compilação.

| Arquivo | Responsabilidade |
| --- | --- |
| iniciar_qt.py | Entrada gráfica quando não há argumentos, testes e agendamento sem console |
| desktop_qt.py e visual_qt.py | Interface gráfica persistente, filtros e ilustrações |
| execucao_qt.py | Consultas em segundo plano: a busca pedida (Tarefa) e o radar automático (Vigia) |
| ciclo.py | Ritmo do radar automático: próximo tema, limite por hora e pausas |
| mensagem.py | Texto do cartão, motivos para não copiar e marca Já postei |
| fotos.py | Fotos dos produtos, com cache |
| dupla.py | Já postei valendo em mais de um computador, por uma pasta sincronizada |
| qt_radar.py | Menu, consultas, histórico por loja, CSV e painel diário |
| entrada_manual.py | Validação da lista do Mercado Livre |
| verificacao.py | Classificação do preço e dos riscos |
| precificacao.py | Cálculo de cupom, ajuste e custo entregue |
| revisao_web.py e painel_web.py | Revisão por item, interface e mensagem |
| ganhos.py | Comissões e consolidação por pedido |
| rotina.py | Agendamento, avisos, bloqueio e registro de falhas |
| docs/INTEGRACOES.md | Fontes oficiais, limites e condições para cada plataforma |

O fluxo proposto em .github/workflows/build.yml verifica alterações em pull requests e main. Só uma tag vX.Y.Z igual a qt_radar.VERSAO publica uma Release, com o .zip pronto e o .exe solto. A versão também aparece em pyproject.toml, neste arquivo e no LEIA_PRIMEIRO.txt, e um teste exige que sejam iguais. QT_Radar.spec é gerado a cada compilação e não deve ser guardado. Amazon e AliExpress via Awin estão no plano de integração.
