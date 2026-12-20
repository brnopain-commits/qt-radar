# QT Radar 2.0

Caçador de ofertas para afiliados na **Shopee** e no **Mercado Livre**. Busca produtos por tema, filtra por preço, nota e vendas, mede quedas de preço com histórico próprio e entrega uma lista para você revisar antes de divulgar.

O robô só consulta. Ele não posta, não compra e não envia mensagens.

## Como baixar e abrir (sem instalar Python)

1. Neste repositório, abra **Releases** (coluna da direita) e baixe o `QT_Radar.exe` da versão mais recente.
2. Coloque o arquivo numa pasta própria, por exemplo `Documentos\QT Radar`. Os relatórios ficam numa subpasta `Resultados_QT` ao lado dele.
3. Dê dois cliques. Na primeira vez, o Windows pode mostrar "O Windows protegeu o computador", porque o programa não tem assinatura digital. Clique em **Mais informações** e depois em **Executar assim mesmo**.
4. No menu, tecle **Enter**: ele busca na Shopee com os seus temas e abre o painel no navegador.

| Tecla | O que faz |
|---|---|
| Enter | Busca na Shopee com os temas de sempre |
| 1 | Muda os temas (ficam guardados) e busca |
| 2 | Busca no Mercado Livre |
| 3 | Demonstração com dados fictícios |
| 4 | Testa a conexão com a Shopee por partes |
| 5 | Apaga o AppID e a senha salvos |

## Credenciais da Shopee

No painel de afiliados da Shopee, abra **Open API** e copie o **AppID** e a **Senha**.

- Na primeira busca, o programa pede os dois. Para colar, clique com o **botão direito** dentro da janela preta. A senha aparece como `*****`.
- Responda **S** em "Guardar neste computador". Depois da primeira busca que funcionar, o AppID e a senha ficam guardados com a proteção do Windows, só para o seu usuário neste computador. Nas próximas vezes o programa não pede mais.
- Ficam em `%APPDATA%\QT Radar\shopee.dat`, fora da pasta de resultados. Copiar esse arquivo para outro computador não funciona.
- Se trocar a senha na Shopee (botão **Redefinir**), use a opção **5** do menu para apagar a antiga e digite a nova na próxima busca.
- Nunca mande a senha por chat, e-mail ou print.

## Mercado Livre

Precisa de um access token OAuth de uma aplicação criada no DevCenter do Mercado Livre (developers.mercadolivre.com.br), normalmente pelo administrador da conta. O token vence em poucas horas e o programa não o renova sozinho.

## O painel

`Resultados_QT\Shopee\Radar.html` abre sozinho no navegador. Cada oferta aparece num cartão com foto, preço, desconto, comissão estimada, nota e vendas.

- **Copiar mensagem** copia um texto pronto para o WhatsApp, com o seu link e o aviso de link de afiliado. Não mostra a comissão.
- Filtre por triagem, busque por nome e ordene por queda, comissão, desconto, preço ou vendas.
- Se nada for encontrado, o painel mostra o motivo e o teste da conexão com a Shopee.

| Triagem | Significado |
|---|---|
| Priorizar | Preço pelo menos 10% abaixo da mediana dos últimos dias (precisa de 7 dias de histórico) |
| Conferir desconto | A loja anuncia 30% ou mais de desconto. Pode ser preço inflado: confirme |
| Observar | Tem histórico, mas a queda é pequena |
| Sem base | Ainda não há 7 dias de histórico |

`Revisar.csv` e `Priorizar.csv` continuam saindo no formato de 13 colunas. Feche o CSV no Excel antes de rodar de novo.

## Erro 10000 da Shopee

É um erro interno da Shopee, não da sua senha. O programa tenta de novo sozinho e com formas mais simples de consulta. Se persistir, tente em alguns minutos e confira no painel de afiliados > Open API se o app está ativo.

## Filtros padrão (Shopee)

Preço a partir de R$ 50, nota 4,5 ou mais, pelo menos 50 vendas. Linha de comando para mudar:

```
QT_Radar.exe --loja shopee --tema "air fryer" --tema "smartwatch" --nota 4.7 --vendas 200 --historico --abrir
QT_Radar.exe --help
```

A busca pelo menu já liga o histórico. `--historico` guarda o menor preço de cada dia por até 30 dias em `minimas.json`. `--intervalo 60` repete a busca a cada 60 minutos com a janela aberta.

## Antes de divulgar

- Confira produto, loja, preço final com frete e cupom no carrinho.
- Inclua a menção de link de afiliado em toda divulgação.
- Divulgue só para quem pediu para receber (canal ou grupo próprio). Envio em massa para quem não pediu leva ao bloqueio do número no WhatsApp.

## Limitações conhecidas

- A ordem da busca (`--ordem`) e o formato da comissão vêm de clientes públicos da Open API, não da documentação oficial. Se a Shopee recusar os campos de comissão, o programa segue sem eles e avisa.
- As regras de uso da Open API e do programa de afiliados podem mudar. Confira no painel da Shopee.

## Para desenvolvedores

`qt_radar.py` usa só a biblioteca padrão do Python 3.10+. Testes: `python -m unittest discover -s tests -v`. Cada envio para `main` roda os testes, gera o `.exe` no Windows, testa o modo demonstração e publica uma nova versão em Releases.
