# QT Radar 2.0

Caçador de ofertas para afiliados na **Shopee** e no **Mercado Livre**. Busca produtos por tema, filtra por preço, nota e vendas, mede quedas de preço com histórico próprio e entrega uma lista para você revisar antes de divulgar.

O robô só consulta. Ele não posta, não compra e não envia mensagens.

## Como baixar e abrir (sem instalar Python)

1. Neste repositório, abra **Releases** (coluna da direita) e baixe o `QT_Radar.exe` da versão mais recente.
2. Coloque o arquivo numa pasta própria, por exemplo `Documentos\QT Radar`. Os relatórios ficam numa subpasta `Resultados_QT` ao lado dele.
3. Dê dois cliques. Na primeira vez, o Windows pode mostrar "O Windows protegeu o computador", porque o programa não tem assinatura digital. Clique em **Mais informações** e depois em **Executar assim mesmo**.
4. Escolha uma opção no menu. Comece pela **1** (teste com dados fictícios) para ver como o relatório fica.

## Credenciais da Shopee

No painel de afiliados da Shopee, abra **Open API** e copie o **AppID** e a **Senha**.

- Na primeira busca (opção 3), o programa pede os dois. Para colar, clique com o **botão direito** dentro da janela preta. A senha aparece como `*****`.
- Responda **S** em "Guardar neste computador". Depois da primeira busca que funcionar, o AppID e a senha ficam guardados com a proteção do Windows, só para o seu usuário neste computador. Nas próximas vezes o programa não pede mais.
- Ficam em `%APPDATA%\QT Radar\shopee.dat`, fora da pasta de resultados. Copiar esse arquivo para outro computador não funciona.
- Se trocar a senha na Shopee (botão **Redefinir**), use a opção **5** do menu para apagar a antiga e digite a nova na próxima busca.
- Nunca mande a senha por chat, e-mail ou print.

## Mercado Livre

Precisa de um access token OAuth de uma aplicação criada no DevCenter do Mercado Livre (developers.mercadolivre.com.br), normalmente pelo administrador da conta. O token vence em poucas horas e o programa não o renova sozinho.

## O que sai no relatório

`Resultados_QT\Shopee\Radar.html` (ou `MercadoLivre`) mostra produto, loja, preço, mediana, queda, desconto anunciado, comissão estimada e triagem:

| Triagem | Significado |
|---|---|
| Priorizar | Preço pelo menos 10% abaixo da mediana dos últimos dias (precisa do histórico ligado por 7 dias) |
| Conferir desconto | A loja anuncia 30% ou mais de desconto. Pode ser preço inflado: confirme em outro lugar |
| Observar | Tem histórico, mas a queda é pequena |
| Sem base | Ainda não há 7 dias de histórico |

- `Revisar.csv` tem todos os candidatos e `Priorizar.csv` só os com queda relevante, no formato de 13 colunas do painel.
- Na Shopee, o link já é o **seu link de afiliado**. No Mercado Livre, gere o link de afiliado antes de divulgar.
- Feche o CSV no Excel antes de rodar de novo.

## Filtros padrão (Shopee)

Preço a partir de R$ 50, nota 4,5 ou mais, pelo menos 50 vendas. Linha de comando para mudar:

```
QT_Radar.exe --loja shopee --tema "air fryer" --tema "smartwatch" --nota 4.7 --vendas 200 --historico --abrir
QT_Radar.exe --help
```

`--historico` guarda o menor preço de cada dia por até 30 dias em `minimas.json`. `--intervalo 60` repete a busca a cada 60 minutos com a janela aberta.

## Antes de divulgar

- Confira produto, loja, preço final com frete e cupom no carrinho.
- Inclua a menção de link de afiliado em toda divulgação.
- Divulgue só para quem pediu para receber (canal ou grupo próprio). Envio em massa para quem não pediu leva ao bloqueio do número no WhatsApp.

## Limitações conhecidas

- A ordem da busca (`--ordem`) e o formato da comissão vêm de clientes públicos da Open API, não da documentação oficial. Se a Shopee recusar os campos de comissão, o programa segue sem eles e avisa.
- As regras de uso da Open API e do programa de afiliados podem mudar. Confira no painel da Shopee.

## Para desenvolvedores

`qt_radar.py` usa só a biblioteca padrão do Python 3.10+. Testes: `python -m unittest discover -s tests -v`. Cada envio para `main` roda os testes, gera o `.exe` no Windows, testa o modo demonstração e publica uma nova versão em Releases.
