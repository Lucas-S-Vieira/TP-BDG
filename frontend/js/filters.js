// Aba Filtros: monta os controles, lê o estado e reaplica as camadas dependentes.
import { state } from './state.js';
import { esc, showError, toast } from './ui.js';
import * as layers from './layers.js';
import * as queries from './queries.js';
import * as stats from './stats.js';

const $ = (id) => document.getElementById(id);

const STATUS = [
  ['aberta', 'Aberta'],
  ['em_atendimento', 'Em atendimento'],
  ['encerrada', 'Encerrada'],
];

export function initFiltros() {
  $('filtro-tipos').innerHTML = state.tipos
    .map((t) => `<label class="check"><input type="checkbox" name="filtro-tipo" value="${t.id}">` +
      `<span class="bolinha" style="background:${esc(t.cor)}"></span>${esc(t.nome)}</label>`)
    .join('');

  $('filtro-status').innerHTML = STATUS
    .map(([v, rotulo]) => `<label class="check"><input type="checkbox" name="filtro-status" value="${v}">${rotulo}</label>`)
    .join('');

  $('filtro-municipio').innerHTML = '<option value="">Todos</option>' +
    state.municipios.map((m) => `<option value="${m.id}">${esc(m.nome)}</option>`).join('');

  const opcoesHora = '<option value="">(qualquer)</option>' +
    Array.from({ length: 24 }, (_, h) => `<option value="${h}">${String(h).padStart(2, '0')}h</option>`).join('');
  $('filtro-hora-de').innerHTML = opcoesHora;
  $('filtro-hora-ate').innerHTML = opcoesHora;

  $('btn-aplicar-filtros').addEventListener('click', () => aplicarFiltros().catch(showError));
  $('btn-limpar-filtros').addEventListener('click', () => limparFiltros().catch(showError));
}

// Lê os controles da aba para state.filters.
function lerFiltros() {
  const marcados = (nome) =>
    [...document.querySelectorAll(`input[name="${nome}"]:checked`)].map((i) => i.value);
  const numero = (id) => {
    const v = $(id).value;
    return v === '' ? '' : Number(v);
  };
  state.filters = {
    tipo: marcados('filtro-tipo').map(Number),
    status: marcados('filtro-status'),
    de: $('filtro-de').value,
    ate: $('filtro-ate').value,
    hora_de: numero('filtro-hora-de'),
    hora_ate: numero('filtro-hora-ate'),
    municipio_id: numero('filtro-municipio'),
  };
}

// Recarrega tudo que depende dos filtros. Erros de cada parte viram toast.
export async function aplicarFiltros() {
  lerFiltros();
  const resultados = await Promise.allSettled([
    layers.recarregarOcorrencias(),
    layers.atualizarCoropletico(),
    stats.atualizar(),
    queries.carregarRanking(),
  ]);
  resultados.forEach((r) => {
    if (r.status === 'rejected') showError(r.reason);
  });
}

export async function limparFiltros() {
  document.querySelectorAll('#painel input[name="filtro-tipo"], #painel input[name="filtro-status"]')
    .forEach((c) => { c.checked = false; });
  $('filtro-de').value = '';
  $('filtro-ate').value = '';
  $('filtro-hora-de').value = '';
  $('filtro-hora-ate').value = '';
  $('filtro-municipio').value = '';
  await aplicarFiltros();
  toast('Filtros limpos.', 'info', 2000);
}
