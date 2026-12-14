// Textos do leaflet-draw em português (carregado após vendor/leaflet-draw/leaflet.draw.js).
(function () {
  const d = L.drawLocal.draw;
  const e = L.drawLocal.edit;

  d.toolbar.actions = { title: 'Cancelar o desenho', text: 'Cancelar' };
  d.toolbar.finish = { title: 'Concluir o desenho', text: 'Concluir' };
  d.toolbar.undo = { title: 'Apagar o último ponto', text: 'Apagar último ponto' };
  d.toolbar.buttons = {
    polyline: 'Desenhar uma linha', polygon: 'Desenhar um polígono', rectangle: 'Desenhar um retângulo',
    circle: 'Desenhar um círculo', marker: 'Inserir um marcador', circlemarker: 'Inserir um marcador circular',
  };

  d.handlers.circle = { tooltip: { start: 'Clique e arraste para desenhar o círculo.' }, radius: 'Raio' };
  d.handlers.circlemarker = { tooltip: { start: 'Clique no mapa para inserir o marcador.' } };
  d.handlers.marker = { tooltip: { start: 'Clique no mapa para inserir o marcador.' } };
  d.handlers.polygon = {
    tooltip: {
      start: 'Clique para começar a desenhar a área.',
      cont: 'Clique para continuar o desenho.',
      end: 'Clique no primeiro ponto para fechar a área.',
    },
  };
  d.handlers.polyline = {
    error: '<strong>Erro:</strong> as bordas não podem se cruzar!',
    tooltip: {
      start: 'Clique para começar a desenhar a linha.',
      cont: 'Clique para continuar a linha.',
      end: 'Clique no último ponto para concluir a linha.',
    },
  };
  d.handlers.rectangle = { tooltip: { start: 'Clique e arraste para desenhar o retângulo.' } };
  d.handlers.simpleshape = { tooltip: { end: 'Solte o mouse para concluir o desenho.' } };

  e.toolbar.actions = {
    save: { title: 'Salvar alterações', text: 'Salvar' },
    cancel: { title: 'Cancelar e descartar alterações', text: 'Cancelar' },
    clearAll: { title: 'Apagar todas as formas', text: 'Apagar tudo' },
  };
  e.toolbar.buttons = {
    edit: 'Editar formas', editDisabled: 'Não há formas para editar',
    remove: 'Apagar formas', removeDisabled: 'Não há formas para apagar',
  };
  e.handlers.edit = { tooltip: { text: 'Arraste os pontos para editar a forma.', subtext: 'Clique em cancelar para desfazer.' } };
  e.handlers.remove = { tooltip: { text: 'Clique em uma forma para apagá-la.' } };
}());
