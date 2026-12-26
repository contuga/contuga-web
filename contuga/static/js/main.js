// Colours for charts with many series, such as allocation by instrument.
const PALETTE = [
  '#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4',
  '#6f42c1', '#20c997', '#8d6e63', '#17a2b8', '#9b9a95',
];

// The bundle is wrapped in a function, so page scripts only see what is on window.
window.palette = function(count) {
  return Array.from({length: count}, (_, index) => PALETTE[index % PALETTE.length]);
};

// Quiet charts that match the pages: no axis lines, light grid, muted labels.
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
Chart.defaults.scale.border.display = false;
Chart.defaults.elements.line.tension = 0.25;
Chart.defaults.elements.bar.borderRadius = 3;
Chart.defaults.plugins.legend.labels.usePointStyle = true;
Chart.defaults.plugins.legend.labels.boxHeight = 7;

// A chart colour that follows the light or dark mode: Chart.js calls the
// function each time it draws. The names are the variables in _theme.scss.
window.themeColor = function(name) {
  return () => getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
};
Chart.defaults.elements.arc.borderColor = themeColor('surface');
Chart.defaults.scale.ticks.color = themeColor('ink-muted');
Chart.defaults.scale.grid.color = themeColor('chart-grid');
Chart.defaults.plugins.legend.labels.color = themeColor('ink-muted');

function savedTheme() {
  try {
    return localStorage.getItem('theme') || 'system';
  } catch (error) {
    return 'system';
  }
}

function showTheme() {
  applyTheme();
  Object.values(Chart.instances).forEach((chart) => chart.update('none'));
  document.querySelectorAll('[data-theme]').forEach((button) => {
    button.setAttribute('aria-pressed', button.dataset.theme === savedTheme());
  });
}

document.querySelectorAll('[data-theme]').forEach((button) => {
  button.addEventListener('click', () => {
    try {
      localStorage.setItem('theme', button.dataset.theme);
    } catch (error) {
      // Without storage there is nothing to remember the choice in.
    }
    showTheme();
  });
});
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', showTheme);
// Another tab changed it.
window.addEventListener('storage', showTheme);
showTheme();
