// Estado global simples compartilhado pelos módulos.
import { toast } from './ui.js';

export const state = {
  map: null,
  tipos: [],          // [{id, nome, gravidade, cor}]
  municipios: [],     // [{id, nome}]
  filters: {
    tipo: [],         // ids numéricos
    status: [],       // strings
    de: '',           // YYYY-MM-DD
    ate: '',          // YYYY-MM-DD
    hora_de: '',      // 0–23 ou ''
    hora_ate: '',     // 0–23 ou ''
    municipio_id: '', // id numérico ou ''
  },
  ocorrencias: [],    // features atualmente exibidas (usado pelo heatmap)
  // Próximo clique no mapa. Apenas um modo ativo por vez.
  clickHandler: null,
  // Ganchos preenchidos por main.js e queries.js para evitar imports circulares.
  hooks: {
    dataChanged: null,    // recarrega ocorrências, coroplético, estatísticas e ranking
    unidadeProxima: null, // (ocorrenciaId) => consulta de unidade mais próxima
  },
};

export function armClick(handler, mensagem) {
  state.clickHandler = handler;
  if (state.map) {
    state.map.getContainer().style.cursor = 'crosshair';
    state.map.getContainer().classList.add('modo-clique');
  }
  toast(`${mensagem} (Esc cancela)`, 'info', 5000);
}

export function disarmClick() {
  state.clickHandler = null;
  if (state.map) {
    state.map.getContainer().style.cursor = '';
    state.map.getContainer().classList.remove('modo-clique');
  }
}
