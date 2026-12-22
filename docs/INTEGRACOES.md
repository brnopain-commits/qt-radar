# QT Radar | Integrações de afiliados no Brasil

Revisão das fontes oficiais em 20/12/2026. Este guia separa os recursos documentados dos testes que ainda dependem da sua conta. Não houve login nem validação de venda ou comissão.

## O que liberar primeiro

| Plataforma | Caminho recomendado | O que impede a liberação |
| --- | --- | --- |
| Shopee | Validar o conector existente com um produto conhecido e uma busca real. | Erros de consulta, vendedor sem confirmação, variação incerta ou ausência de link atribuído. |
| Mercado Livre | Gerar o link na Central de Afiliados e conferir o anúncio. | O acesso de desenvolvedor não dá acesso à gestão de afiliados. |
| AliExpress via Awin | Confirmar a parceria brasileira e consultar os catálogos disponíveis para a conta. | Programa sem aprovação, produto sem comissão ou preço entregue desconhecido. |
| Amazon Brasil | Usar o SiteStripe nos canais permitidos. Consultar a Amazon sobre o uso pretendido no Radar. | Rastreamento, alertas e análise de conteúdo exigem aprovações específicas. |

As duas primeiras plataformas têm código de consulta no projeto de origem. AliExpress e Amazon são propostas para uma fase futura. Contas, permissões, limites e resultados ao vivo precisam ser validados separadamente.

## 1. Shopee

- **Acesso.** Verificar no [portal do afiliado](https://affiliate.shopee.com.br/open_api) se a Open API está habilitada. Inserir as credenciais apenas no ambiente local. Não enviar a senha ou o diagnóstico bruto a terceiros.
- **Dados.** O projeto usa GraphQL e consulta `productOfferV2`. Conferir na documentação autenticada os campos, limites de página, identificação da loja e disponibilidade das comissões. A pesquisa pública não confirmou essas cotas nem o significado conclusivo do erro `10000`. Tratar esse erro como falha sem causa confirmada.
- **Link.** Preservar o endereço de afiliado devolvido pela consulta. Se faltar atribuição, gerar o link no menu Oferta do portal. Quando disponível, usar um `Sub_id` por categoria e campanha, como `casa_domingo`. Não inserir telefone ou nome de comprador.
- **Teste de aceite sugerido.** Rodar o diagnóstico, consultar um item pelo ID e depois por tema. Repetir em três rodadas. Conferir a mesma opção, o vendedor e o preço no carrinho. A ausência de resultado precisa ser distinguida de erro, cota e descarte pelos filtros. Confirmar a atribuição no relatório quando houver venda orgânica.

Fontes da Shopee Brasil — [Central do Afiliado](https://help.shopee.com.br/portal/10/article/127648-Conhe%C3%A7a-a-Plataforma-de-Afiliados-da-Shopee) · [Geração de links e Sub_id](https://help.shopee.com.br/portal/10/article/128461-Passo-a-Passo-para-Gerar-Seus-Links-de-Afiliado) · [Termos do programa](https://help.shopee.com.br/portal/10/article/124094-Programa-de-Afiliados-Shopee-Termos-e-Condi%C3%A7%C3%B5es).

## 2. Mercado Livre

- **Afiliados.** A página do DevCenter atualizada em 14/12/2026 informa que suas APIs atendem à gestão de vendedores e que a gestão de afiliados via API está indisponível. Para divulgar, usar o Gerador de link ou a barra da Central de Afiliados. O endereço comum do anúncio serve para conferência. O domínio encurtado isoladamente não comprova a titularidade da indicação.
- **Consultas permitidas.** Se houver aplicação aprovada para a finalidade declarada, confirmar os recursos liberados. O recurso `/highlights/MLB/category/{categoria}` documenta até 20 líderes por categoria. O resultado pode trazer produto de catálogo, anúncio ou produto do vendedor. Resolver o anúncio exato, o vendedor, o estoque e a variação antes de comparar. O ranking mede popularidade.
- **Autorização.** Para o fluxo de vendedor, o administrador autoriza a aplicação pelo OAuth. Colaboradores podem receber `invalid_operator_user_id`. Usar o acesso mínimo necessário. Caso a renovação seja autorizada, solicitar `offline_access` e proteger o segredo do aplicativo em serviço controlado pelo titular. O token de acesso vale normalmente seis horas. O token de renovação só pode ser usado uma vez. Substituí-lo de forma atômica e impedir duas renovações simultâneas. Não incluir segredos no instalador.
- **Teste de aceite sugerido.** Com conta de colaborador ou resposta 403, explicar a restrição e permitir revisão manual. Sem um link gerado pelo afiliado, bloquear a mensagem de divulgação. Com acesso autorizado, verificar se um item do ranking corresponde ao anúncio e testar a renovação sem imprimir os tokens.

Fontes do Mercado Livre — [Finalidade das APIs e aprovação](https://developers.mercadolivre.com.br/crie-uma-aplicacao-no-mercado-livre) · [OAuth e acesso administrativo](https://developers.mercadolivre.com.br/pt_br/autenticacao-e-autorizacao) · [Escopos e renovação](https://developers.mercadolivre.com.br/desenvolvimento-in-house) · [Mais vendidos](https://developers.mercadolivre.com.br/pt_br/publique-seus-anuncios-novamente/mais-vendidos-no-mercado-livre) · [Primeiros passos de afiliado](https://www.mercadolivre.com.br/l/afiliados-primeiros-passos).

## 3. AliExpress pela Awin

- **Acesso.** Na conta de publisher, conferir a parceria com o programa AliExpress BR & LATAM, ID `18879`, e a aprovação do canal de divulgação. A lista de catálogos disponíveis pode incluir anunciantes antes da adesão. Verificar o status da parceria separadamente.
- **Dados e limites.** Consultar a lista de feeds usando o ID de publisher e a chave própria de feed. Se o catálogo do anunciante estiver disponível, importar o CSV apenas quando a data de atualização mudar. Se faltar, trabalhar com produtos selecionados no painel. A documentação da Awin indica, por usuário, 20 chamadas por minuto para APIs legadas e 5 por segundo para as novas, salvo limites específicos. Aplicar a cota do recurso escolhido.
- **Conversão do link.** Usar o Link Builder do painel ou, se autorizado, o endpoint de publisher `POST /publishers/{publisherId}/linkbuilder/generate` com o anunciante, o destino e uma referência de campanha. Separar a credencial de API da chave do catálogo. Há produtos sem comissão. Confirmar no programa as condições de atribuição, pois o perfil público exibe prazos divergentes.
- **Referência internacional.** Comparar a mesma versão, armazenamento, quantidade e origem. Registrar a moeda, a cotação efetiva e a data. Somar frete, tributos e demais custos que ainda não estejam incluídos no preço entregue ao CEP de referência. Evitar converter novamente um total já cobrado em reais. Manter em colunas separadas o custo de importação e o preço nacional entregue. Se a cobrança final estiver em aberto, marcar estimativa.
- **Teste de aceite sugerido.** Usar um item elegível e outro com comissão zero. Apenas o elegível pode aparecer como monetizável. Conferir o preço final no carrinho e reconciliar a referência da campanha com uma transação orgânica validada.

Fontes da Awin — [Perfil do programa brasileiro](https://ui.awin.com/merchant-profile/18879) · [Catálogos disponíveis](https://help.awin.com/developers/docs/downloading-a-list-of-your-product-feeds) · [Link Builder para publishers](https://help.awin.com/apidocs/generatelink) · [Limites por família de API](https://help.awin.com/docs/awins-apis-overview).

## 4. Amazon Brasil

- **Condição de uso.** As políticas brasileiras restringem o rastreamento e os alertas de preço sem aprovação. A licença exige aprovação prévia expressa por escrito para agregar ou analisar conteúdo de anúncios via API e limita o armazenamento em aplicativos clientes. Antes de integrar, apresentar à Amazon o fluxo exato do Radar, incluindo o executável Windows, o histórico, o uso de conteúdo, os alertas e os canais de divulgação. Até confirmação, manter essa coleta desligada. O SiteStripe é o caminho manual para gerar links nos canais permitidos.
- **Cadastro.** O titular principal da conta de Associado aprovada entra em Ferramentas e escolhe Creators API. A introdução cita 10 vendas qualificadas em 30 dias para acesso à PA API por meio da Creators API. Conferir a elegibilidade efetiva no portal. Guardar com segurança ID, segredo e versão da credencial.
- **Tecnologia após autorização.** Usar o SDK oficial da Creators API para Python com `www.amazon.com.br`, `pt_BR`, `BRL` e a `PartnerTag` brasileira. Consultar `SearchItems`, `GetItems` e `GetVariations` conforme o uso aprovado. Preservar os links recebidos. A documentação informa limites iniciais de até uma chamada por segundo e 8.640 ao dia nos primeiros 30 dias, ajustados depois pelo desempenho da conta.
- **Teste de aceite sugerido.** Sem autorização específica, confirmar que nenhuma rotina de monitoramento Amazon roda. Com aprovação, validar a tag, a variação e a moeda de um ASIN, o comportamento quando a cota se esgota e o descarte de dados conforme as condições concedidas.

Fontes da Amazon — [Políticas brasileiras, requisitos de participação e licença](https://associados.amazon.com.br/help/operating/policies/) · [SiteStripe](https://associados.amazon.com.br/help/node/topic/GJMMT7G4C8K4Y3AY) · [Elegibilidade e operações](https://associados.amazon.com.br/creatorsapi/docs/en-us/introduction) · [Cadastro pelo titular](https://associados.amazon.com.br/creatorsapi/docs/en-us/onboarding/register-for-creators-api) · [Parâmetros para o Brasil](https://affiliate-program.amazon.com/creatorsapi/docs/en-us/locale-reference/brazil) · [Cotas](https://associados.amazon.com.br/creatorsapi/docs/en-us/concepts/api-rates) · [Links e atribuição](https://associados.amazon.com.br/creatorsapi/docs/en-us/concepts/best-programming-practices).

## Critérios comuns para produção

1. Mostrar por fonte a última rodada bem-sucedida, os itens recebidos e o motivo de cada descarte. Um erro de autenticação pede correção de acesso. Em 429, respeitar o prazo de espera informado. Em falhas temporárias, limitar as tentativas e aumentar a espera entre elas.
2. Separar preço observado, preço confirmado e comissão prevista. Avaliar vendedor, variante, pagamento, cupom e frete para o mesmo destino. A comissão pode servir para ordenar ofertas que já passaram pelo filtro.
3. Exigir link atribuído ao afiliado e confirmação recente antes da cópia. Não automatizar compra, publicação, cliques ou geração de tráfego. Medir o desempenho por vendas aprovadas e cancelamentos, sem somar comissões pendentes às já confirmadas.
