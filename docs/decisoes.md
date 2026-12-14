# Registro de decisões técnicas

Formato enxuto de ADR: contexto, decisão, consequência. Serve de rascunho do
capítulo de metodologia.

## 1. Unidade de comparação é o preço por unidade canônica

**Contexto.** O mesmo item é cotado como `unidade`, `caixa com 100`, `resma de
500 folhas`. Comparar preços nessas unidades é comparar coisas diferentes.

**Decisão.** Extrair o fator de embalagem da descrição e dividir o preço por
ele, gerando `preco_unitario_canonico`.

**Consequência.** Ganha-se comparabilidade e cria-se uma dependência crítica da
extração do fator: erro ali multiplica o preço por centenas. Mitigação: só
unidades contáveis contam como quantidade, com teste de regressão por caso.
Acerto medido na base rotulada: 98,7%. O resíduo são descrições com dígito
corrompido (`resma c/ 00 fl`), irrecuperáveis por construção.

## 2. Bloqueio por catálogo, com segunda passada de unificação

**Contexto.** Comparação todos-contra-todos é O(n²) e aumenta falso positivo.
Bloquear por código de catálogo resolve o custo, mas 12% a 15% dos itens não
trazem código e caem em blocos textuais separados.

**Decisão.** Bloquear (catálogo → grupo → texto) e, em seguida, unificar
clusters equivalentes entre blocos comparando apenas os medoides.

**Consequência.** Recall par a par sobe de 0,278 para 0,722 sem perda de
precisão. O custo da segunda passada é desprezível (poucas centenas de
medoides).

## 3. Limiar escolhido por precisão, não por F1

**Contexto.** O F1 máximo ocorre com unificação em 0,50; a precisão começa a
cair em 0,45.

**Decisão.** Padrão em 0,40 — o maior recall com precisão par a par igual a 1,0.

**Consequência.** Abre-se mão de recall em troca de nunca misturar itens
distintos. Justificativa de domínio: preço de referência errado contamina o
processo, enquanto menos observações apenas rebaixam a confiança declarada e
podem acionar pesquisa direta ao mercado.

## 4. TF-IDF de n-gramas de caractere como baseline, não como escolha final

**Contexto.** Descrições de licitação têm abreviação, erro de digitação e ordem
variável. Modelos densos capturam sinonímia; n-gramas capturam grafia.

**Decisão.** TF-IDF `char_wb` 3–5 como implementação padrão, atrás da porta
`Vetorizador`, com `VetorizadorEmbeddings` disponível como extra.

**Consequência.** O projeto roda em CPU, sem rede e sem modelo baixado — o que
torna a suíte de testes determinística. A comparação com embeddings fica como
experimento controlado, trocando uma peça.

## 5. Abstenção é resultado válido

**Contexto.** Sistemas de estimativa pressionados a sempre responder produzem
números sem base.

**Decisão.** `NivelConfianca.INSUFICIENTE` quando há menos de 3 observações
úteis ou nenhum cluster acima do limiar de similaridade; a API devolve 200 com
`mediana: null` e a lista de motivos.

**Consequência.** A taxa de abstenção passa a ser métrica de primeira classe no
backtest, ao lado do erro — e é onde a abordagem por cluster mostra sua maior
vantagem (1,6% contra 15,5%).

## 6. Alvos implausíveis são marcados, não removidos

**Contexto.** Os dados abertos contêm erro de lançamento. Quando o item de teste
tem preço errado, nenhuma previsão correta acerta.

**Decisão.** Marcar itens de teste cujo preço difere mais de 20× da mediana de
treino do próprio cluster, usando só informação de treino, e reportar as
métricas com e sem eles.

**Consequência.** Transparência: fica explícito quanto do erro é do modelo e
quanto é da qualidade do cadastro (MAPE de 80% contra 8,7%). Risco assumido: um
preço legitimamente atípico pode ser marcado — por isso a marcação não apaga o
registro.

## 7. Rastreabilidade obrigatória na saída

**Contexto.** Estimativa sem fonte não instrui processo administrativo.

**Decisão.** Toda `Estimativa` carrega a lista de contratações que a embasaram,
com preço original, preço corrigido, data, UF e peso; o relatório em Markdown
sai pronto para juntada.

**Consequência.** A saída fica maior e o serviço precisa manter a ligação
item→cluster. Em troca, a estimativa é auditável por terceiro.

## 8. O módulo de pesquisa de preço como fonte principal, não as contratações do PNCP

**Contexto.** O coletor original percorria as contratações do PNCP. Para montar
um banco de preços com histórico, isso esbarra em dois limites: a listagem
devolve 50 registros por página, e os itens de cada contratação exigem uma
requisição própria, com limite por IP. Uma carga de três anos viraria dezenas de
milhares de chamadas.

**Decisão.** Usar o módulo de pesquisa de preço do Compras.gov.br
(`/modulo-pesquisa-preco/1_consultarMaterial`) como espinha: preço homologado já
indexado pelo catálogo federal, até 500 registros por página, com `codigoClasse`
e intervalo de data de compra como filtros. O PNCP permanece como fonte de
**cobertura** — compras estaduais e municipais que não passam pelo Compras.gov.br.

**Consequência.** A carga inicial do escopo declarado cai para algumas centenas
de requisições. Em troca, a espinha da base é federal: o que entes estaduais
pagam só aparece pela fonte de cobertura, onde não há código de catálogo e o
agrupamento por descrição é a única saída.

## 9. Sondar a API em vez de supor o nome do parâmetro

**Contexto.** O OpenAPI do portal lista `tipo` e `codigo` em
`1_consultarMaterial`; o manual v2.0 descreve `codigoItemCatalogo` como
obrigatório. Não há como decidir no papel qual vale hoje, e o ambiente de
desenvolvimento não alcança o host para conferir.

**Decisão.** O coletor sonda a API com uma página mínima antes de coletar e
segue pelo caminho que funcionar, registrando o modo no resumo. Apenas 400 e 422
significam "a API não aceita estes parâmetros"; 404, 429 e 5xx são falha, e não
resposta sobre o formato aceito.

**Consequência.** Uma requisição a mais por execução. Em troca, nem um palpite
errado queima a coleta inteira, nem um erro passageiro joga a coleta no caminho
caro — a enumeração item a item do catálogo.

## 10. Verdade de campo do catálogo no lugar da verdade sintética

**Contexto.** Agrupamento e normalização vinham calibrados contra dados que eu
mesmo gerei. É teste honesto de implementação e teste fraco de realidade: o
gerador e o algoritmo compartilham as minhas suposições sobre como uma descrição
de item se parece.

**Decisão.** Medir contra dois campos que a fonte traz e eu não inventei:
`codigoItemCatalogo`, que diz quais registros são o mesmo item por decisão de
quem catalogou, e `capacidadeUnidadeFornecimento`, que declara o fator de
embalagem que o parser tenta adivinhar lendo o texto.

**Consequência.** O agrupamento muda de papel: deixa de ser o fim e passa a ser
auditor de código mal aplicado (mesma descrição sob códigos diferentes) e motor
para os itens **sem** código, que são o caso das compras fora do Compras.gov.br.
Toda medição reporta a própria cobertura junto com o resultado — acerto de 98%
sobre 3% dos registros não é acerto de 98%.

## 11. Divergência de definição não é erro de parser

**Contexto.** Medir o fator de embalagem contra a capacidade declarada acusaria
erro sistemático em massa e volume: em `FRASCO 500 ML` a capacidade declarada é
500, e o parser devolve 1 de propósito — dividir o preço por 500 ali só faz
sentido se a comparação inteira passar a ser por mililitro.

**Decisão.** A medição separa três categorias: acerto, erro e **fora de
comparação por definição**, esta última quando a unidade de medida é de grandeza
(ML, L, G, KG, M) e não de contagem.

**Consequência.** A acurácia reportada cobre menos registros e diz a verdade
sobre eles. Sem a separação, o instrumento acusaria o código certo, que é o pior
defeito que um instrumento de medição pode ter.

## 12. A base mora numa release, não num disco

**Contexto.** Uma base real de preços não cabe no plano gratuito de nenhum PaaS
com disco persistente, e um disco efêmero perde a base a cada reinício.

**Decisão.** A coleta roda no GitHub Actions e publica a camada pronta como
asset de release; a API baixa no boot, via `PRECOS_BASE_URL`, e serve somente
leitura. Cada execução parte da release anterior, então a marca d'água vem junto
e só se pede à API o que falta.

**Consequência.** Dispensa disco e mantém o plano gratuito viável com dados
reais. De brinde, a base fica versionada junto com o código que a produziu — dá
para dizer "a estimativa de março usou a base `base-2026.03`", que é
rastreabilidade que ferramenta comercial de pesquisa de preço normalmente não
oferece. O custo é que a base só muda quando há nova release.
