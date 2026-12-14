# Como colocar no ar

A aplicação tem **dois perfis de carga muito diferentes**, e quase todo erro de
implantação vem de tratá-los como um só:

| | o que é | como roda |
| --- | --- | --- |
| **API de consulta** | processo longo, somente leitura, poucos MB em memória | contêiner sempre ligado |
| **Coleta + pipeline** | tarefa em lote, minutos a horas, escreve na base | agendamento (cron, Action, job) |

Nada aqui exige GPU nem máquina grande: 1 vCPU e 512 MB bastam para a API até a
casa dos milhões de itens.

## O que já está pronto no repositório

```
Dockerfile                        imagem multi-stage, usuário não-root, healthcheck
docker/entrypoint.sh              api | pipeline | coleta | avaliacao
docker-compose.yml                 API + volume de dados + tarefas em lote
fly.toml                           Fly.io, região gru, volume montado em /dados
render.yaml                        Render (Blueprint, plano gratuito)
.github/workflows/ci.yml           lint, testes, pipeline e build da imagem
.github/workflows/deploy-fly.yml   deploy automático na main
.github/workflows/coleta.yml       coleta mensal agendada
```

A imagem é descartável; **o volume `/dados` é o que importa.** Trocar a base não
exige novo deploy, e um novo deploy não apaga a base.

## Caminho 1 — VPS própria (a de maior controle)

É o que dá controle, custo previsível (€4 a €6/mês em Hetzner ou Contabo) e não
hiberna. A Oracle Cloud tem camada gratuita permanente com 1 GB de RAM, que
também serve.

```bash
# na VPS, com Docker instalado
git clone <seu-repo> && cd precos-referencia

# 1. subir a API (ainda sem base: /saude responde "base_vazia")
PRECOS_SEED_SINTETICO=0 docker compose up -d --build

# 2. popular a base — comece pequeno para validar o mapeamento das APIs
docker compose run --rm coleta coleta --fonte pncp \
    --inicio 2026-01-01 --fim 2026-01-31 --max-itens 500
docker compose run --rm pipeline

# 3. conferir
curl -s localhost:8000/saude
```

HTTPS com um proxy na frente — Caddy resolve certificado sozinho:

```caddyfile
precos.seudominio.br {
    reverse_proxy localhost:8000
}
```

Agendamento mensal no crontab da VPS:

```cron
17 3 3 * * cd /opt/precos-referencia && docker compose run --rm coleta coleta --fonte pncp --inicio "$(date -d 'last month' +\%Y-\%m-01)" --fim "$(date -d "$(date +\%Y-\%m-01) -1 day" +\%Y-\%m-\%d)" && docker compose run --rm pipeline
```

## Caminho 2 — Fly.io (o mais rápido para ter um link público)

Bom para o portfólio e para a banca: link estável, HTTPS automático, volume
persistente, e a máquina suspende quando ninguém acessa. O `fly.toml` já está na
raiz do repositório, configurado para a região `gru` (São Paulo).

### Primeira subida, na sua máquina

```bash
curl -L https://fly.io/install.sh | sh     # se ainda não tiver o flyctl
fly auth login                             # abre o navegador
fly launch --no-deploy --copy-config       # reaproveita o fly.toml do repo
fly volumes create dados --size 3 --region gru
fly deploy
fly open                                   # abre https://<app>.fly.dev
```

São uns cinco minutos. A primeira subida já funciona: como `fly.toml` traz
`PRECOS_SEED_SINTETICO = "1"`, a máquina se autopopula com a base sintética e o
link responde de imediato.

**Nesse modo a interface exibe uma faixa de aviso dizendo que os dados são
sintéticos e não correspondem a contratações reais.** Isso é proposital e não
deve ser removido enquanto a base for de demonstração: um número de preço
publicado sem esse contexto é citado por terceiros como se fosse real. O aviso é
automático — a API detecta que todos os itens têm `fonte = sintetico` e a página
mostra a faixa; assim que entrarem dados reais, ela desaparece sozinha.

### Trocando para dados reais

```bash
fly ssh console -C "/usr/local/bin/entrypoint.sh coleta --fonte pncp \
    --inicio 2026-01-01 --fim 2026-01-31 --max-itens 500"
fly ssh console -C "/usr/local/bin/entrypoint.sh pipeline"
fly secrets set PRECOS_SEED_SINTETICO=0
```

Confira os caminhos das APIs no Swagger antes dessa primeira coleta (ver README)
e comece com `--max-itens 500`: se o mapeamento de campos estiver errado, você
descobre em dois minutos em vez de depois de varrer três anos.

### Deploys seguintes, automáticos

`.github/workflows/deploy-fly.yml` roda lint e testes e, passando, implanta a
cada push na `main`. Configure uma vez, sem passar o token a ninguém:

```bash
fly tokens create deploy --name github-actions --expiry 8760h
```

No GitHub: *Settings → Secrets and variables → Actions → New repository secret*,
nome `FLY_API_TOKEN`, valor o token gerado. Para revogar depois,
`fly tokens revoke`. O workflow ainda confere `/saude` após o deploy e falha se a
aplicação não responder.

### Custo

Uma máquina `shared-cpu-1x` de 512 MB com `auto_stop_machines = "suspend"` fica
suspensa quando ninguém acessa, então o consumo real de um projeto de portfólio
é baixo. O volume de 3 GB é cobrado por mês independentemente de acesso. Confira
os valores atuais na página de preços do Fly antes de subir — eles mudam.

## Caminho 3 — Render (o de menos passos)

*New → Blueprint*, conecta o repositório, *Apply*. O `render.yaml` já está na
raiz e o `Dockerfile` já existe, então não há nada a configurar: cada push na
`main` redistribui sozinho, sem token e sem workflow — a diferença para o
Fly.io.

O arquivo vem com a configuração **gratuita**, e isso tem consequências que
valem saber antes de mandar o link para alguém:

| | Grátis | Starter (US$ 7/mês) |
| --- | --- | --- |
| Hiberna sem uso | sim, após 15 min sem tráfego | não |
| Primeira consulta depois | cerca de 1 min acordando | imediata |
| Disco persistente | não aceita | sim, US$ 0,25/GB ao mês |
| Arquivos gravados | somem a cada reinício | ficam no disco |

Serviço hibernado não consome as horas gratuitas do mês, então o link de
demonstração sai de graça mesmo. O incômodo é só o primeiro acesso depois de
horas parado: quem abrir espera o minuto de partida achando que travou.

A configuração gratuita **não usa disco de propósito**, e não por limitação: a
base sintética é gerada na partida, então não há o que persistir. Disco passa a
importar quando entram dados reais do PNCP, que levam minutos para coletar e não
podem sumir a cada reinício — e aí já é caso de plano pago, que está comentado
no fim do `render.yaml`.

## Caminho 4 — Hugging Face Spaces (vitrine acadêmica, sem cartão)

Space do tipo **Docker**, CPU gratuita, link público e permanente. Aponte o
`app_port` para 8000 no cabeçalho do `README.md` do Space e suba o repositório.
Limitação relevante: o disco é efêmero, então deixe `PRECOS_SEED_SINTETICO=1`
para o Space se autopopular com a base sintética a cada reinício, ou baixe as
camadas `silver/gold` de um *dataset* do próprio Hugging Face no boot. Para
demonstração é perfeito; para dado real atualizado, não.

## Caminho 5 — servidor institucional

Só faz sentido se um dia o projeto deixar de ser pessoal e for adotado por
alguma organização. Nesse cenário o pedido à área de TI costuma destravar com
três informações prontas: a aplicação é **somente leitura** sobre dados
públicos, roda em contêiner Docker isolado com usuário não-root, e precisa de
saída HTTPS para `pncp.gov.br` e `dadosabertos.compras.gov.br` apenas durante a
coleta agendada. Os artefatos são os mesmos dos caminhos anteriores — a migração
é só trocar o host.

## Quando sair dos arquivos Parquet para banco

A API hoje lê `data/silver` e `data/gold` do disco. Isso aguenta mais do que
parece, mas há dois gatilhos para migrar para Postgres:

1. **Mais de uma instância da API.** Duas máquinas com volumes separados ficam
   com bases divergentes. Com banco, a coleta escreve em um lugar só.
2. **Silver acima de uns poucos GB.** Carregar o Parquet inteiro na memória
   deixa de caber.

O caminho natural é Postgres gerenciado (Supabase, Neon ou o banco da própria
instituição): as tabelas `silver_itens`, `clusters` e `atribuicao_itens` mapeiam
quase um para um nos arquivos atuais, e só `estimativa/servico.py` e
`estimativa/gold.py` precisam de um adaptador novo — o domínio não muda, que é
exatamente o que a arquitetura hexagonal estava protegendo. Com `pgvector` na
mesma instância, a busca de cluster deixa de reajustar TF-IDF a cada consulta.

## Antes de expor publicamente

**A API não tem autenticação, e isso é proposital**: ela só lê dados públicos e
não escreve nada. Como o projeto é pessoal e independente, o cuidado que
realmente importa é um só, e ele é sobre o leitor, não sobre você:

- **Deixe claro o que a ferramenta é.** Quem chega pela primeira vez precisa ver
  que a estimativa é calculada automaticamente a partir de dados abertos e que
  não é pesquisa de preços oficial nem parecer técnico. A interface já traz esse
  aviso no rodapé e o relatório em Markdown o repete — não remova nenhum dos
  dois. Um número de preço sem esse contexto vira citação em processo alheio.
- **Não use identidade visual, nome ou domínio de nenhum órgão.** A página se
  apresenta como projeto independente, e é isso que ela deve parecer. Uma
  estimativa automática com cara de manifestação oficial é problema de quem lê e
  de quem publicou.
- **Se um dia houver escrita ou dado não público**, aí entra autenticação de
  verdade.

Se quiser apenas evitar varredura automatizada, um token simples no cabeçalho
resolve, mas não confunda isso com controle de acesso.

## Checklist de primeira subida

- [ ] `PRECOS_SEED_SINTETICO=0` em qualquer ambiente que não seja demonstração
- [ ] Caminhos das APIs conferidos no Swagger (ver README) antes da primeira coleta
- [ ] Coleta inicial com `--max-itens 500` para validar o mapeamento de campos
- [ ] `curl /saude` retornando `"status": "ok"` e contagem de clusters > 0
- [ ] Uma consulta conhecida respondendo com `nivel_confianca` alta ou média
- [ ] Volume de dados em backup (um `docker run --rm -v dados:/d -v $PWD:/b alpine tar czf /b/base.tgz /d` já resolve)
- [ ] Agendamento da coleta ativo e com a primeira execução verificada
