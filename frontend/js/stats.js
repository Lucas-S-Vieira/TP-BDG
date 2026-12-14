// Aba Estatísticas: cards, gráfico por tipo, gráfico por hora e top municípios.
import { api, filtrosQuery } from './api.js';
import { esc, fmtNum } from './ui.js';

const $ = (id) => document.getElementById(id);
const graficos = { tipo: null, hora: null };

export async function atualizar() {
  const r = await api.get('/api/estatisticas/resumo', filtrosQuery());

  $('stat-total').textContent = fmtNum(r.total, 0);
  $('stat-aberta').textContent = fmtNum(r.por_status?.aberta ?? 0, 0);
  $('stat-em_atendimento').textContent = fmtNum(r.por_status?.em_atendimento ?? 0, 0);
  $('stat-encerrada').textContent = fmtNum(r.por_status?.encerrada ?? 0, 0);

  renderTipo(r.por_tipo || []);
  renderHora(r.por_hora || []);
  $('stat-municipios').innerHTML = (r.por_municipio || [])
    .map((m) => `<li>${esc(m.municipio)}: <b>${fmtNum(m.total, 0)}</b></li>`)
    .join('') || '<li>Sem dados.</li>';
}

function renderTipo(lista) {
  if (typeof window.Chart === 'undefined') return;
  graficos.tipo?.destroy();
  graficos.tipo = new window.Chart($('chart-tipo'), {
    type: 'bar',
    data: {
      labels: lista.map((x) => x.tipo),
      datasets: [{
        label: 'Ocorrências',
        data: lista.map((x) => x.total),
        backgroundColor: lista.map((x) => x.cor),
      }],
    },
    options: {
      indexAxis: 'y',
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
    },
  });
}

function renderHora(valores) {
  if (typeof window.Chart === 'undefined') return;
  graficos.hora?.destroy();
  graficos.hora = new window.Chart($('chart-hora'), {
    type: 'line',
    data: {
      labels: valores.map((_, h) => `${h}h`),
      datasets: [{
        label: 'Ocorrências',
        data: valores,
        borderColor: '#1e3a8a',
        backgroundColor: 'rgba(30, 58, 138, 0.15)',
        fill: true,
        tension: 0.3,
        pointRadius: 2,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
    },
  });
}
