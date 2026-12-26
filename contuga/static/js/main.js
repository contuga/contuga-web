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
Chart.defaults.color = '#5f6b7a';
Chart.defaults.borderColor = '#eceff3';
Chart.defaults.scale.border.display = false;
Chart.defaults.elements.line.tension = 0.25;
Chart.defaults.elements.bar.borderRadius = 3;
Chart.defaults.plugins.legend.labels.usePointStyle = true;
Chart.defaults.plugins.legend.labels.boxHeight = 7;
