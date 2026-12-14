# Estimativa de preço de referência para contratações públicas

Estima a faixa de preço de referência de um item a partir de dados abertos de
contratações públicas (PNCP e portal federal de compras), agrupando descrições
heterogêneas por similaridade semântica e aplicando estatística robusta com
correção monetária.

**Hipótese que o projeto testa:** o agrupamento semântico de descrições
heterogêneas, seguido de estatística robusta ponderada, estima o preço
homologado com erro menor — e com muito menos abstenção — do que a mediana por
código de catálogo, que é o que uma planilha faria.

**Resultado no backtesting da base sintética** (3 cortes temporais, horizonte de
3 meses, alvos com erro de lançamento excluídos):

| estimador | abstenção | MAPE | WMAPE | mediana do erro | viés | cobertura P10–P90 |
| --- | --- | --- | --- | --- | --- | --- |
| `cluster_robusto` | **1,6%** | **8,7%** | **7,4%** | **6,6%** | −2,0% | 73,8% |
| `mediana_catalogo` (baseline) | 15,5% | 9,9% | 9,1% | 8,2% | −6,7% | 74,3% |

O ganho principal não é o erro: é a **abstenção dez vezes menor**. A mediana por
catálogo não responde quando a fonte não informou o código — e 12% a 15% dos
itens não informam.

> Subsídio técnico. A estimativa não substitui a análise do setor requisitante
> nem a pesquisa de preços exigida pela legislação aplicável.

---

## Começando

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env

# 1. base sintética (sem rede, com verdade conhecida)
python scripts/gerar_dados_sinteticos.py --n-contratacoes 1200 --seed 42

# 2. bronze -> silver -> gold
python scripts/rodar_pipeline.py

# 3. consulta
python scripts/consultar.py "luva de procedimento tamanho M caixa com 100 unidades" --uf PR
#    -> Mediana R$ 0,50 por unidade  |  Na embalagem R$ 50,00 (embalagem de 100)

# 4. avaliação
python scripts/rodar_avaliacao.py

# 5. API (http://localhost:8000/docs)
uvicorn precos.api.main:app --reload --port 8000
```

Para coletar dados reais, confira primeiro os caminhos no Swagger de cada portal
(ver *Fontes de dados*) e depois:

```bash
python scripts/coletar.py --fonte pncp --inicio 2026-01-01 --fim 2026-01-31 --max-itens 500
```

## Arquitetura

Hexagonal, com camadas de dados em medalhão.

```
scripts/            CLI: coleta, pipeline, calibração, avaliação, consulta
  │
  ├── ingestao/     adaptadores das APIs  ─┐
  │                                        │  ItemContratado
  ├── transformacao/ normalização, silver ─┤  ItemNormalizado    dominio/
  │                                        │  ClusterItem        (modelos + portas,
  ├── itens/        bloqueio, clustering  ─┤  Estimativa          sem dependência
  │                                        │                      externa)
  ├── estimativa/   estatística, serviço  ─┘
  │
  ├── avaliacao/    backtesting e métricas
  └── api/          FastAPI (só traduz HTTP)

data/bronze/   JSON/Parquet bruto, particionado por fonte e data de ingestão
data/silver/   itens limpos, normalizados, deduplicados + relatório de qualidade
data/gold/     clusters, atribuição item→cluster, métricas, resultados
```

O domínio declara portas (`Protocol`) — `FonteDados`, `Vetorizador`,
`Agrupador`, `Estimador`, `Deflator`. Trocar TF-IDF por embeddings, ou Parquet
por Postgres, não toca o núcleo. É isso que permite o capítulo de comparação do
trabalho: mesma pipeline, troca-se uma peça.

## As quatro decisões que definem o resultado

**1. Preço canônico por unidade.** `caixa com 100` e `unidade` só são
comparáveis depois de dividir o preço pelo fator de embalagem extraído da
descrição. O maior erro de normalização medido foi tratar massa e volume como
quantidade: `EMBALAGEM 500G` lido como 500 unidades divide o preço do café por
500. Só unidades **contáveis** contam (`tests/test_normalizacao.py` guarda essa
regressão). A correção levou o acerto do fator de 94,3% para 98,7%.

**2. Bloqueio + segunda passada de unificação.** Comparar todas as descrições
entre si é quadrático e gera falso positivo; por isso o bloqueio por código de
catálogo. Mas o bloqueio parte o mesmo item entre o bloco do código (quando a
fonte informou) e o bloco textual (quando não informou) — metade das
observações fica invisível. A segunda passada une clusters equivalentes entre
blocos:

| limiar de unificação | clusters | precisão par a par | recall par a par | F1 |
| --- | --- | --- | --- | --- |
| 0,00 (desligada) | 201 | 1,000 | 0,278 | 0,435 |
| 0,30 | 35 | 1,000 | 0,617 | 0,763 |
| **0,40 (padrão)** | **26** | **1,000** | **0,722** | **0,838** |
| 0,45 | 24 | 0,876 | 0,736 | 0,800 |
| 0,50 | 19 | 0,894 | 0,881 | 0,887 |

O F1 máximo está em 0,50, e **não** é o padrão escolhido: a 0,45 a precisão já
cai. Em pesquisa de preços, juntar luva cirúrgica com luva de procedimento
produz preço de referência errado, enquanto perder observações apenas reduz a
confiança declarada — então o padrão é o maior recall com precisão intacta.
Reproduza com `python scripts/calibrar_agrupamento.py`.

**3. Mediana ponderada, não média.** Preço homologado tem cauda longa à direita
e os dados abertos contêm erro de lançamento (preço total digitado no campo de
preço unitário). Corte por cerca de Tukey antes de qualquer estatística,
ponderação por recência (meia-vida de 12 meses) e por UF, correção monetária
até a data de referência.

**4. Estatística em unidade canônica, resposta na embalagem consultada.** A
comparação interna é por folha ou por luva, senão itens de embalagens
diferentes não se comparam. Mas quem pede "resma de 500 folhas" quer o preço da
resma: a saída traz as duas, e o arredondamento é fino abaixo de R$ 1,00 — a
folha custa R$ 0,0564, e arredondar para centavos antes de multiplicar por 500
erraria a resma em mais de 6%.

**5. Abstenção explícita.** Com menos de 3 observações úteis, ou sem cluster
suficientemente parecido, o sistema devolve `INSUFICIENTE` em vez de um número.
Essa é a diferença entre ferramenta de apoio e chute automatizado.

## Avaliação

`scripts/rodar_avaliacao.py` roda **backtesting temporal**: treina com o que
existia até a data de corte e prevê o que foi homologado depois. Split
aleatório inflaria o resultado — itens da mesma licitação cairiam em treino e
teste ao mesmo tempo — e o agrupamento é reajustado só no treino, a cada corte,
sem vazamento.

Métricas reportadas e por que cada uma: **MAPE** (sensível a item barato),
**WMAPE** (impacto financeiro), **mediana do erro percentual** (robusta),
**viés** (o sinal importa: superestimar autoriza gasto acima do mercado,
subestimar gera licitação deserta), **RMSE log** e **cobertura do intervalo**
(um P10–P90 bem calibrado cobre perto de 80%; os 74% medidos indicam intervalo
levemente estreito).

Itens de teste cujo preço é implausível frente ao próprio histórico (razão maior
que 20× para qualquer lado) são **marcados, não apagados**, e o resultado sai
nas duas versões. Quando o alvo da avaliação está errado, nenhuma previsão
correta pode acertar: com os alvos contaminados, o MAPE vai a 80% e mede a
qualidade do cadastro, não a do modelo.

## Fontes de dados

| fonte | base | documentação |
| --- | --- | --- |
| PNCP (consulta) | `https://pncp.gov.br/api/consulta` | `/swagger-ui/index.html` |
| Dados abertos de compras | `https://dadosabertos.compras.gov.br` | `/swagger-ui/index.html` |
| Catálogo CATMAT/CATSER | — | `https://catalogo.compras.gov.br/cnbs-web/busca` |
| Tabelas de domínio do PNCP | — | `https://pncp.gov.br/app/entidades-dominio` |

Nenhuma exige autenticação. **Os caminhos e nomes de parâmetro mudam entre
versões dos manuais** — por isso todo o acoplamento com as APIs está
concentrado em `ingestao/mapeamento.py` (lista ordenada de nomes candidatos por
campo) e nas constantes de cada adaptador. Quando a API muda, altera-se um
arquivo.

O dado que interessa é o **preço unitário homologado** do resultado do item —
não o estimado, não o de catálogo.

## Banco de preços com dados reais

A configuração padrão sobe com base sintética, para o projeto responder sem
depender de rede. Para montar um banco de preços de verdade, a partir dos preços
homologados do Compras.gov.br:

```bash
python scripts/catalogo.py buscar "escritorio"   # achar o código das classes
# escolher as classes em config/classes.toml
python scripts/coletar_precos.py                 # coleta retomável
python scripts/rodar_pipeline.py                 # bronze -> silver -> gold
python scripts/avaliar_catalogo.py               # medir contra o catálogo
```

A coleta é interrompível por construção: cada par (classe, mês) concluído vai
para a marca d'água, e a execução seguinte continua de onde parou. Oito classes
por três anos são cerca de 300 requisições — minutos, não horas.

O escopo mora em `config/classes.toml` e é versionado junto com a base, porque
saber o que **não** entrou é metade da resposta quando um número parece estranho.

Em produção a coleta roda no GitHub Actions e publica a base como asset de
release; a API baixa no boot via `PRECOS_BASE_URL` e serve somente leitura. Isso
dispensa disco persistente e deixa a base versionada junto com o código que a
produziu. Detalhes em [`docs/banco-de-precos.md`](docs/banco-de-precos.md).

## Volume de produção

A camada silver tem duas implementações equivalentes: `transformacao/silver.py`
(pandas, para desenvolvimento e testes) e `transformacao/spark_silver.py`
(PySpark, para a varredura de vários anos). A versão Spark reutiliza a mesma
função de normalização, em vez de reimplementá-la em Spark SQL, para que as duas
produzam o mesmo resultado.

```bash
pip install -e ".[spark]"
spark-submit --master "local[*]" src/precos/transformacao/spark_silver.py \
    --bronze data/bronze --silver data/silver
```

## Interface web

A raiz da aplicação (`/`) serve uma página de consulta: campo de descrição, UF,
data-base, a faixa estimada com a conversão para a embalagem consultada, as
ressalvas e a tabela de fontes rastreáveis. Sem framework, sem build e sem CDN —
os três arquivos em `src/precos/api/static/` são servidos pela própria API, o
que mantém um contêiner só e dispensa CORS. Claro e escuro conforme o sistema, e
a consulta é compartilhável por link (`/?descricao=...&uf=PR`).

A documentação interativa da API continua em `/docs`.

## Colocando no ar

```bash
docker compose up -d --build          # API em http://localhost:8000
docker compose run --rm coleta coleta --fonte pncp --inicio 2026-01-01 --fim 2026-01-31
docker compose run --rm pipeline
```

Para um link público em cinco minutos, com `fly.toml` já pronto na raiz:

```bash
fly launch --no-deploy --copy-config
fly volumes create dados --size 3 --region gru
fly deploy
```

A primeira subida se autopopula com a base sintética e **a interface exibe uma
faixa avisando que os dados não são reais** — automática, acionada quando todos
os itens têm `fonte = sintetico`, e some sozinha quando entram dados de verdade.

A imagem é descartável e o volume `/dados` é o que persiste: trocar a base não
exige novo deploy, e um novo deploy não apaga a base. CI, deploy automático e
coleta mensal agendada em `.github/workflows/`.

O guia completo — VPS, Fly.io, Hugging Face Spaces, servidor institucional,
quando migrar de Parquet para Postgres e o que checar antes de expor
publicamente — está em [`docs/implantacao.md`](docs/implantacao.md).

## Desenvolvimento

```bash
make test     # pytest com cobertura
make lint     # ruff + mypy
make fmt      # formatação
make limpar   # zera as camadas de dados
```

77 testes, 90% de cobertura. Os adaptadores das APIs são testados com
`httpx.MockTransport`, portanto a suíte roda sem rede.

## Próximos passos

- [ ] Modelo de regressão (LightGBM no log do preço) como terceiro braço do
      backtest, com features de quantidade, UF, mês, modalidade e embedding da
      descrição reduzido por SVD — comparar contra a mediana robusta
- [ ] `VetorizadorEmbeddings` no lugar do TF-IDF e recalibração do limiar:
      mede o ganho da sinonímia (`luva descartável` × `luva de procedimento`)
- [ ] Deflator por série real do IPCA/IGP-M (`DeflatorSerie` já implementado,
      falta versionar a série)
- [ ] Amostra de 300 pares rotulada manualmente, para validar o agrupamento
      fora da base sintética
- [ ] Rastreamento de experimentos com MLflow e persistência em Postgres +
      pgvector

## Licença

Defina antes de publicar. Dados de contratações públicas são abertos; o código
é seu.
