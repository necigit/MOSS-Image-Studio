(() => {
  const element = id => document.getElementById(id);
  const presets = {
    '1048576': {'1:1': [1024, 1024], '16:9': [1360, 768], '4:3': [1184, 880], '3:4': [880, 1184], '9:16': [768, 1360]},
    '2097152': {'1:1': [1440, 1440], '16:9': [1920, 1088], '4:3': [1664, 1248], '3:4': [1248, 1664], '9:16': [1088, 1920]},
    '4194304': {'1:1': [2048, 2048], '16:9': [2688, 1536], '4:3': [2304, 1728], '3:4': [1728, 2304], '9:16': [1536, 2688]}
  };
  function sync(width, height) {
    const nearest = Object.keys(presets['1048576']).sort((left, right) => {
      const ratio = key => { const [wide, high] = key.split(':').map(Number); return Math.abs(Math.log(width / height / (wide / high))); };
      return ratio(left) - ratio(right);
    })[0];
    element('aspectRatio').value = nearest;
    element('pixelBudget').value = width * height <= 1048576 ? '1048576' : width * height <= 2097152 ? '2097152' : '4194304';
    element('sizeSummary').textContent = `${width} × ${height}`;
    element('resolutionHint').textContent = `${width} × ${height} · ${(width * height / 1048576).toFixed(2)}M · 16 对齐`;
  }
  function apply() {
    const [width, height] = presets[element('pixelBudget').value][element('aspectRatio').value];
    if (window.mossLayout?.enabled()) {
      if (!window.mossLayout.resize(width, height)) sync(Number(element('width').value), Number(element('height').value));
    } else {
      element('width').value = width; element('height').value = height; sync(width, height);
    }
  }
  window.mossResolution = {presets, sync, apply};
})();
