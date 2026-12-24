// Colours for charts with many series, such as allocation by instrument.
const PALETTE = [
  '#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4',
  '#6f42c1', '#20c997', '#8d6e63', '#17a2b8', '#9b9a95',
];

function palette(count) {
  return Array.from({length: count}, (_, index) => PALETTE[index % PALETTE.length]);
}
