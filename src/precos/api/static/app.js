/* Interface da estimativa de preço de referência.
 *
 * Sem framework e sem build: a página é servida pela própria API, então não há
 * CORS, não há etapa de compilação e o contêiner continua sendo um só.
 */
"use strict";

const UFS = ["AC","AL","AM","AP","BA","CE","DF","ES","GO","MA","MG","MS","MT",
  "PA","PB","PE","PI","PR","RJ","RN","RO","RR","RS","SC","SE","SP","TO"];

const SELOS = {
  alta: "Confiança alta",
  media: "Confiança média",
  baixa: "Confiança baixa",
  insuficiente: "Dados insuficientes",
};

const form = document.getElementById("busca");
const campoDescricao = document.getElementById("descricao");
const campoUf = document.getElementById("uf");
const campoData = document.getElementById("data");
const botao = document.getElementById("enviar");
const painel = document.getElementById("resultado");

for (const uf of UFS) {
  const opcao = document.createElement("option");
  opcao.value = uf;
  opcao.textContent = uf;
  campoUf.append(opcao);
}

for (const chip of document.querySelectorAll(".chip")) {
  chip.addEventListener("click", () => {
    campoDescricao.value = chip.textContent.trim();
    form.requestSubmit();
  });
}

/* Formata em real. Preço unitário abaixo de R$ 1,00 precisa de mais casas: a
   folha de papel custa R$ 0,0564 e arredondar para centavos perde a informação. */
function moeda(valor) {
  if (valor === null || valor === undefined) return "—";
  const numero = Number(valor);
  if (!Number.isFinite(numero)) return "—";
  const casas = Math.abs(numero) >= 1 ? 2 : 4;
  return numero.toLocaleString("pt-BR", {
    style: "currency",
    currency: "BRL",
    minimumFractionDigits: casas,
    maximumFractionDigits: casas,
  });
}

function data(iso) {
  if (!iso) return "—";
  const [ano, mes, dia] = String(iso).slice(0, 10).split("-");
  return `${dia}/${mes}/${ano}`;
}

function porcentagem(valor) {
  if (valor === null || valor === undefined) return "—";
  return `${(Number(valor) * 100).toFixed(1).replace(".", ",")}%`;
}

function elemento(tag, classe, texto) {
  const no = document.createElement(tag);
  if (classe) no.className = classe;
  if (texto !== undefined) no.textContent = texto;
  return no;
}

function medida(titulo, valor, destacada = false) {
  const caixa = elemento("div", destacada ? "medida destacada" : "medida");
  caixa.append(elemento("dt", null, titulo), elemento("dd", null, valor));
  return caixa;
}

function cartaoAlertas(alertas) {
  if (!alertas || alertas.length === 0) return null;
  const caixa = elemento("div", "alertas");
  caixa.append(elemento("h3", null, "Ressalvas"));
  const lista = elemento("ul");
  for (const texto of alertas) lista.append(elemento("li", null, texto));
  caixa.append(lista);
  return caixa;
}

const FONTES_VISIVEIS = 10;

function linhaFonte(fonte) {
  const linha = elemento("tr");
  linha.append(elemento("td", null, fonte.id_contratacao || "—"));
  linha.append(elemento("td", "desc", fonte.descricao || "—"));
  linha.append(elemento("td", null, data(fonte.data_resultado)));
  linha.append(elemento("td", null, fonte.uf || "—"));
  linha.append(elemento("td", "num", moeda(fonte.preco_unitario)));
  linha.append(elemento("td", "num", moeda(fonte.preco_deflacionado)));
  linha.append(elemento("td", "num", Number(fonte.peso).toFixed(2).replace(".", ",")));
  return linha;
}

function tabelaFontes(fontes) {
  /* Mais recentes primeiro: é a ordem em que alguém confere uma pesquisa de
     preços. A lista inteira fica a um clique, e vai completa no relatório. */
  const ordenadas = [...fontes].sort((a, b) =>
    String(b.data_resultado).localeCompare(String(a.data_resultado))
  );

  const cartao = elemento("div", "cartao");
  cartao.append(elemento("h2", null, `Fontes utilizadas (${ordenadas.length})`));
  cartao.append(
    elemento(
      "p",
      "rotulo-cluster",
      "Contratações que embasaram o cálculo, das mais recentes para as mais " +
        "antigas. Sem rastreabilidade a estimativa não instrui processo."
    )
  );

  const caixa = elemento("div", "tabela-caixa");
  const tabela = elemento("table");

  const cabecalho = elemento("thead");
  const linhaCabecalho = elemento("tr");
  for (const titulo of ["Contratação", "Descrição na origem", "Data", "UF", "Preço", "Corrigido", "Peso"]) {
    linhaCabecalho.append(elemento("th", null, titulo));
  }
  cabecalho.append(linhaCabecalho);

  const corpo = elemento("tbody");
  for (const fonte of ordenadas.slice(0, FONTES_VISIVEIS)) corpo.append(linhaFonte(fonte));

  tabela.append(cabecalho, corpo);
  caixa.append(tabela);
  cartao.append(caixa);

  const restantes = ordenadas.length - FONTES_VISIVEIS;
  if (restantes > 0) {
    const acoes = elemento("div", "acoes");
    const mostrar = elemento("button", "chip", `Mostrar as outras ${restantes}`);
    mostrar.type = "button";
    mostrar.addEventListener("click", () => {
      for (const fonte of ordenadas.slice(FONTES_VISIVEIS)) corpo.append(linhaFonte(fonte));
      mostrar.remove();
    });
    acoes.append(mostrar);
    cartao.append(acoes);
  }

  return cartao;
}

function enderecoRelatorio(parametros) {
  const consulta = new URLSearchParams(parametros);
  consulta.set("download", "1");
  return `/estimativa/relatorio?${consulta.toString()}`;
}

function desenhar(estimativa, parametros) {
  painel.replaceChildren();

  const nivel = estimativa.nivel_confianca;
  const cartao = elemento("div", "cartao");

  const titulo = elemento("h2");
  titulo.append(document.createTextNode(estimativa.consulta + " "));
  titulo.append(elemento("span", `selo selo-${nivel}`, SELOS[nivel] || nivel));
  cartao.append(titulo);

  if (estimativa.rotulo_cluster) {
    cartao.append(
      elemento(
        "p",
        "rotulo-cluster",
        `Agrupado com: ${estimativa.rotulo_cluster}` +
          (estimativa.unidade_canonica ? ` · unidade de referência: ${estimativa.unidade_canonica}` : "")
      )
    );
  }

  if (estimativa.mediana === null) {
    cartao.append(
      elemento(
        "p",
        "vazio",
        "Não foi possível estimar o preço com os dados disponíveis. " +
          "Detalhe mais a descrição ou faça pesquisa direta ao mercado."
      )
    );
    const alertas = cartaoAlertas(estimativa.alertas);
    if (alertas) cartao.append(alertas);
    painel.append(cartao);
    return;
  }

  const faixa = elemento("dl", "faixa");
  faixa.append(medida("1º quartil (P25)", moeda(estimativa.p25)));
  faixa.append(medida("Mediana ponderada", moeda(estimativa.mediana), true));
  faixa.append(medida("3º quartil (P75)", moeda(estimativa.p75)));
  faixa.append(
    medida(
      "Intervalo P10–P90",
      `${moeda(estimativa.intervalo_inferior)} – ${moeda(estimativa.intervalo_superior)}`
    )
  );
  cartao.append(faixa);

  if (estimativa.fator_embalagem_consulta > 1 && estimativa.mediana_embalagem !== null) {
    const fator = Number(estimativa.fator_embalagem_consulta).toLocaleString("pt-BR");
    const embalagem = elemento("dl", "faixa");
    embalagem.append(
      medida(
        `Na embalagem consultada (${fator} por embalagem)`,
        moeda(estimativa.mediana_embalagem),
        true
      )
    );
    cartao.append(embalagem);
  }

  const meta = elemento("p", "meta");
  meta.innerHTML =
    `<strong>${estimativa.n_observacoes_apos_corte}</strong> observações usadas ` +
    `(de ${estimativa.n_observacoes} no agrupamento) · ` +
    `dispersão relativa <strong>${porcentagem(estimativa.desvio_relativo)}</strong> · ` +
    `valores corrigidos para <strong>${data(estimativa.data_referencia)}</strong>`;
  cartao.append(meta);

  const alertas = cartaoAlertas(estimativa.alertas);
  if (alertas) cartao.append(alertas);

  const acoes = elemento("div", "acoes");
  const baixar = elemento("a", null, "Baixar relatório (.md)");
  baixar.href = enderecoRelatorio(parametros);
  acoes.append(baixar);
  cartao.append(acoes);

  painel.append(cartao);

  if (estimativa.fontes && estimativa.fontes.length > 0) {
    painel.append(tabelaFontes(estimativa.fontes));
  }
}

function erro(mensagem) {
  painel.replaceChildren();
  const cartao = elemento("div", "cartao");
  cartao.append(elemento("h2", null, "Não foi possível consultar"));
  cartao.append(elemento("p", "vazio", mensagem));
  painel.append(cartao);
}

form.addEventListener("submit", async (evento) => {
  evento.preventDefault();

  const descricao = campoDescricao.value.trim();
  if (descricao.length < 5) {
    erro("Descreva o item com pelo menos 5 caracteres.");
    return;
  }

  const parametros = { descricao };
  if (campoUf.value) parametros.uf = campoUf.value;
  if (campoData.value) parametros.data_referencia = campoData.value;

  botao.disabled = true;
  painel.setAttribute("aria-busy", "true");
  painel.replaceChildren(elemento("p", "vazio", "Consultando o histórico de contratações…"));

  try {
    const resposta = await fetch(`/estimativa?${new URLSearchParams(parametros)}`);
    if (resposta.status === 503) {
      erro(
        "A base ainda não foi carregada neste servidor. Rode a coleta e o " +
          "pipeline antes de consultar."
      );
      return;
    }
    if (!resposta.ok) {
      const corpo = await resposta.json().catch(() => ({}));
      erro(corpo.detail ? JSON.stringify(corpo.detail) : `Erro ${resposta.status}.`);
      return;
    }
    desenhar(await resposta.json(), parametros);
  } catch (falha) {
    erro(`Falha de rede: ${falha.message}`);
  } finally {
    botao.disabled = false;
    painel.setAttribute("aria-busy", "false");
  }
});

/* O aviso de base sintetica precede qualquer consulta: quem abre a pagina tem
   de saber de onde vem o numero antes de ler o numero. */
fetch("/saude")
  .then((r) => (r.ok ? r.json() : null))
  .then((saude) => {
    if (saude && saude.base_sintetica) {
      document.getElementById("aviso-demo").hidden = false;
    }
  })
  .catch(() => {});

/* Permite compartilhar uma consulta por link: /?descricao=...&uf=PR */
const inicial = new URLSearchParams(location.search);
if (inicial.get("descricao")) {
  campoDescricao.value = inicial.get("descricao");
  if (inicial.get("uf")) campoUf.value = inicial.get("uf");
  if (inicial.get("data_referencia")) campoData.value = inicial.get("data_referencia");
  form.requestSubmit();
}
