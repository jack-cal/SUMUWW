# SUMUWW · Notas da versão

0.57.72 · Corrigido o corte de textos e colunas das tabelas, ajustando o layout, o tamanho da fonte e as quebras de linha ao tamanho da janela.

0.57.71 · O texto pequeno foi ampliado e colocado em negrito, o nome SUMUWW foi ampliado e os menus superiores foram centralizados. O controle do dispositivo de mineração agora mostra a CPU ou GPU selecionada.

0.57.70 · Foi corrigido o bloqueio dos campos de transferência durante a mineração. O tamanho do texto acompanha o da janela, e o título agora é “Download de blocos”.

0.57.69 · O menu de mineração duplicado foi removido. O tempo-alvo por bloco, DGW e as informações de ajuste de dificuldade agora aparecem no painel de mineração da visão geral.

0.57.68 · Corrigidas as quebras de linha dos títulos e restaurados os layouts claro e escuro da visão geral, as ações da carteira e os controles de transferência. As configurações de conexão abrem durante a mineração; pare a mineração antes de aplicar alterações.

0.57.67 · A verificação do nó e a mineração partilhavam tempo de execução com o desenho do ecrã, atrasando a interface. Estas tarefas são agora executadas separadamente; as mudanças de página e de idioma reutilizam os esquemas e agrupam os redesenhos.

0.57.66 · As verificações repetidas dos blocos e o redesenho do texto deixavam a interface lenta. Os novos registros agora são processados de forma incremental e o texto renderizado é reutilizado. O layout compacto alinha os menus verticais em mongol e reduz a rolagem desnecessária.

0.57.65 · Os menus agora abrem páginas separadas. Foram removidos os redesenhos redundantes que atrasavam a rolagem e a navegação. Os layouts claro e escuro seguem os designs escolhidos.

0.57.64 · Textos traduzidos longos e menus com escrita vertical não ficam mais cortados. Foram corrigidos os erros ao aplicar a proteção de IP ou fechar durante o download de blocos.

0.57.63 · Escolha o modo claro ou escuro ao lado do seletor de idioma. O modo claro usa um menu à esquerda; o escuro, no topo. A seleção é mantida na próxima inicialização.

0.57.62 · A tela de inicialização mostra o download dos blocos, a quantidade de blocos e o volume de dados recebidos, além dos novos blocos verificados.

Com uma entrada de 1 SMW, a taxa depende de ser preciso devolver troco. Se as entradas e saídas forem P2WPKH e a taxa por tamanho for de 1 yugeon/vB, enviar 0.99999890 SMW custa 110 yugeon e não há troco. Enviar 0.8 SMW com a mesma entrada acrescenta uma saída de troco e eleva a taxa para 141 yugeon. A carteira devolve o troco se o valor restante após a taxa atingir um mínimo que tem em conta o custo de gastar esse troco mais tarde. Se ficar abaixo desse mínimo, o valor restante é incluído na taxa apresentada antes da confirmação. Para uma entrada da carteira em SegWit nativo (P2WPKH), a estimativa reserva até 71 bytes para a assinatura, incluindo o tipo de hash.

0.57.61 · Ao mudar o idioma com a aplicação aberta, o ícone na barra de tarefas do Windows também muda.

O nó normalmente abre 10 conexões de saída. A maioria retransmite blocos e transações. Uma conexão de reserva já verificada pode retransmitir blocos, e uma 11ª conexão pode ser aberta por pouco tempo para descobrir outros nós. O limite total é de 125. O nó aceita até 117 conexões de entrada, ou 115 quando há 10 de saída. O aplicativo para computador agora exibe apenas o número total de nós conectados. Cada dispositivo de mineração cria seus próprios blocos. O nó no PC retransmite os blocos completos e rejeita os pedidos de tarefas de mineração e as soluções enviadas pelo celular.

Ao reiniciar, o nó retoma a partir do último bloco que verificou localmente e verifica os novos blocos. Se o registro de verificação salvo estiver ausente ou inconsistente, o nó verifica novamente o histórico armazenado.

SUMUWW PC 0.57.61 · O nó valida, guarda, retransmite e permite consultar a cadeia.

## Formato de assinatura

O SDK opcional no código-fonte monta transações e verifica assinaturas recebidas sem chaves nem rede. Não é um assinador nem um comando do nó. A limitação P2WPKH pertence ao formato do exemplo, não ao nó. A carteira pessoal existente continua disponível.

## API RPC e HTTP

validateaddress verifica a soma de verificação e a rede escolhida. decoderawtransaction retorna decoded_only, sem comprovar assinatura ou confirmação. As saídas OP_RETURN preservam dados para programas externos. O nó inclui consultas de taxas, verificação antes do envio, estado de substituições RBF e leitura ordenada dos dados dos blocos. A substituição é validada antes de remover transações pendentes. As assinaturas múltiplas e as saídas bloqueadas estão implementadas para testes isolados; ainda não estão ativas na rede pública.

## Verificação

Execute python examples/node_contract.py no código-fonte com as dependências instaladas. Chaves públicas de teste e regtest temporário verificam envio, rejeição, confirmações, reorganização e persistência. Não são usados fundos reais, perfis pessoais nem assinadores físicos.

[Documentação](README.html) · [Interface do nó](EXCHANGE_INTEGRATION.html) · [API RPC e HTTP](RPC_API.html) · [Operação do nó](NETWORK_RUNBOOK.html) · [Verificação](EXCHANGE_EXAMPLES.html)

[Referência detalhada em inglês](../../../../../EXCHANGE_INTEGRATION.html) · [API_CONTRACT.json](../../../../../API_CONTRACT.json) · [vectors.json](../../../../../examples/exchange/vectors.json)

<!-- payment-policy-20261116 -->

## Taxas, transação conferida e compatibilidade

A taxa corresponde à soma das entradas menos a soma das saídas. A estimativa só inclui uma saída de troco quando a carteira realmente cria um troco acima do limite definido. Um valor restante abaixo desse limite é incorporado à taxa; a taxa resultante e o débito total são exibidos para conferência. A tarifa é expressa em yugeon/vB. O tamanho virtual é o peso da transação dividido por quatro, arredondado para cima.

A carteira seleciona as entradas e as saídas uma única vez e assina esse mesmo plano. A confirmação envia a transação assinada que foi armazenada, sem reconstruí-la nem recalcular a taxa. Uma estimativa vencida ou entradas já gastas exigem nova conferência. A aceitação na fila local não equivale à confirmação em um bloco.

Nos pagamentos P2WPKH comuns, a carteira gera assinaturas low-R e low-S de até 71 bytes, incluindo o byte SIGHASH_ALL. Essa é uma política de assinatura e estimativa, não um novo limite de consenso para outras assinaturas válidas. Assinaturas menores podem reduzir o tamanho virtual real. 

<!-- /payment-policy-20261116 -->
