# Banco de preços próprio

Como sair da base sintética e montar um banco de preços real, de uso pessoal, a
partir de dados públicos.

## A escolha que decide tudo: qual fonte

Há duas APIs federais com preço de compra pública, e elas servem a propósitos
diferentes.

| | Compras.gov.br — pesquisa de preço | PNCP — contratações |
| --- | --- | --- |
| Chave | código CATMAT/CATSER | texto livre da descrição |
| Página | até 500 registros | 50 registros |
| Itens | vêm na mesma resposta | uma requisição por contratação |
| Cobertura | federal e quem usa a plataforma | todos os entes sob a Lei 14.133 |
| Filtro de data | `dataCompraInicio` / `dataCompraFim` | por data de publicação |

Para montar histórico, a primeira ganha por ordens de grandeza: a segunda exige
uma chamada por contratação, com limite por IP. Daí o desenho: **Compras.gov.br
como espinha, PNCP como cobertura**. A espinha dá volume e código de catálogo; a
cobertura dá o que entes estaduais e municipais pagam, onde não há código e o
agrupamento por descrição é a única saída.

## Escopo: classe, não item e não "tudo"

A unidade certa de escopo é a **classe** do catálogo. Item é fino demais (são
centenas de milhares) e "tudo" não termina. Oito classes por três anos são cerca
de 300 requisições.

```bash
python scripts/catalogo.py buscar "limpeza"
python scripts/catalogo.py itens 7930 --limite 20
```

O escopo fica em `config/classes.toml`, versionado junto com a base. Quando um
número parecer estranho daqui a um ano, metade da resposta é saber o que não
entrou na base.

## Coleta retomável

```bash
python scripts/coletar_precos.py              # escopo do config
python scripts/coletar_precos.py --meses 12   # histórico menor
python scripts/coletar_precos.py --classes 7510,7930
```

Cada par (classe, mês) concluído entra na marca d'água, gravada a cada passo.
Interrompida no meio, a execução seguinte continua de onde parou. Numa carga de
três anos, é a diferença entre perder minutos e perder a tarde.

Duas coisas o coletor faz sozinho e convém saber:

**Sonda a API antes de coletar.** O OpenAPI do portal e o manual discordam sobre
o nome do parâmetro de item. Uma página mínima resolve a dúvida, e o modo
escolhido aparece no resumo. Só 400 e 422 significam "não aceito"; 404 e 5xx são
falha, e tratá-los como mudança de modo jogaria a coleta no caminho caro por
causa de um erro passageiro.

**Descarta item julgado por maior desconto.** Ali o preço unitário exprime
desconto sobre tabela de referência, não preço de mercado. Misturado na mesma
mediana, contamina sem deixar rastro. Para incluir assim mesmo,
`excluir_maior_desconto = false` no config.

## Armazenamento: DuckDB sobre Parquet

A base passa de milhões de linhas com facilidade, e carregar tudo em memória para
filtrar uma classe estoura 512 MB. O DuckDB lê os Parquet onde estão e empurra o
filtro para a leitura.

```python
from precos.armazenamento.duck import BasePrecos, Recorte

base = BasePrecos("data")
base.resumo_por_classe()                       # o que a base cobre
base.serie_mensal(Recorte(classe="7510"))      # mediana por mês
base.codigos_divergentes()                     # auditoria de catálogo
```

Não é Postgres de propósito: não há processo para subir, backup para manter nem
credencial para guardar, e os Parquet continuam auditáveis a olho nu. O gatilho
para mudar de ideia seria escrita concorrente, que esta aplicação não faz.

Datas ficam como texto ISO no bronze — a camada guarda o que a fonte mandou — e a
conversão acontece na leitura, num único ponto.

## O que o catálogo permite medir

Aqui está o ganho menos óbvio da troca de fonte. Até então, agrupamento e
normalização eram calibrados contra dados que eu mesmo gerei: teste honesto de
implementação, teste fraco de realidade, porque gerador e algoritmo
compartilhavam as minhas suposições.

Dois campos reais quebram a circularidade:

- **`codigoItemCatalogo`** diz quais registros são o mesmo item por decisão de
  quem catalogou, não por semelhança de texto. É o rótulo que o agrupamento tenta
  reproduzir sem nunca ter visto.
- **`capacidadeUnidadeFornecimento`** declara o fator de embalagem — 500, para
  `RESMA 500 FOLHAS`. É exatamente o número que o parser tenta adivinhar lendo o
  texto, e foi onde esteve o pior defeito do projeto.

```bash
python scripts/avaliar_catalogo.py --classe 7510
```

Duas ressalvas que a ferramenta aplica sozinha:

**Cobertura anda junto com acurácia.** A capacidade vem nula com frequência.
Acerto de 98% sobre 3% dos registros não é acerto de 98%, e o relatório diz as
duas coisas.

**Divergência de definição não é erro.** Em `FRASCO 500 ML` a capacidade
declarada é volume, e o parser devolve 1 de propósito. Contar isso como erro
faria a medição acusar o código certo — o pior defeito possível num instrumento
de medição. Esses registros saem da acurácia e entram em contagem própria.

E o agrupamento muda de papel: deixa de ser o fim e vira auditor de código mal
aplicado, mais o motor dos itens sem código. Cada linha de
`codigos_divergentes()` é uma de duas coisas, e vale olhar qual: código errado na
origem, ou dois itens de fato distintos que a descrição não separa. A segunda
hipótese é o teto do que qualquer agrupamento por texto pode alcançar — inclusive
este.

## A base mora numa release

O workflow `coleta.yml` roda mensalmente, parte da release anterior (a marca
d'água vem junto, então só se pede o que falta), processa e publica a camada
pronta como asset. A API baixa no boot:

```
PRECOS_BASE_URL=https://github.com/<usuário>/precos-referencia/releases/download/base-2026.12.14/base-2026.12.14.tar.gz
```

Isso dispensa disco persistente, mantém o plano gratuito viável com dados reais e
deixa a base versionada junto com o código que a produziu — dá para dizer "a
estimativa de março usou a base `base-2026.03`". O custo é que a base só muda
quando há release nova, o que para pesquisa de preço é aceitável: ninguém precisa
do preço de ontem.

O download trata o arquivo como dado não confiável, mesmo vindo da própria
release: caminho com `..` ou absoluto é descartado, e só as camadas esperadas são
extraídas.

## Limite honesto

Um banco pessoal construído assim é legítimo para estudo e para conferir ordem de
grandeza de um preço. Se um dia alimentar pesquisa de preços em processo
administrativo, a fonte que se cita continua sendo a oficial, e a metodologia tem
de seguir a norma aplicável. O banco serve para **criticar** o resultado — achar
o outlier, ver a série, perguntar por que aquele preço destoa —, não para
substituir a fonte.
