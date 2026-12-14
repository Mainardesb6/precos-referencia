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
