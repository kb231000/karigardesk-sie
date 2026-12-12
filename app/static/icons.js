// 24 px line icons share a single stroke and scale with their controls.
const paths = {
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  inbox:"M2 13 6 4h12l4 9v6a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1zM2 13h6l2 3h4l2-3h6",
  file:"M5 21V3h10l4 4v14zM14 3v5h5M9 12h6M9 16h5",
  people:"M15 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0M16 4a3.5 3.5 0 0 1 0 7m1 3a6 6 0 0 1 5 6v1",
  book:"M6 3h13v18H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2m-2 16a2 2 0 0 1 2-2h13M8 7h7m-7 4h4",
  play:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M10 8l6 4-6 4z",
  help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.8q-1 .4-1 2.2m0 3v.01",
  reset:"M3 4v6h6M3 10a9 9 0 1 1 2 9",
  search:"M17.5 10.5a7 7 0 1 1-14 0 7 7 0 1 1 14 0M16 16l5 5",
  moon:"M20.9 14A9 9 0 0 1 10 3a9.1 9.1 0 1 0 10.9 11",
  sun:"M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
  calendar:"M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M7 3v4m10-4v4M3 10h18M8 14h1m3 0h1m3 0h1m-9 3h1m3 0h1",
  bell:"M5 11a7 7 0 0 1 14 0c0 3 1 5 2 6H3c1-1 2-3 2-6M10 20q2 3 4 0M12 2v2",
  menu:"M3 6h18M3 12h18M3 18h18",
  x:"M6 6l12 12M6 18 18 6",
  arrow:"M4 12h16m-6-6 6 6-6 6",
  next:"m9 6 6 6-6 6",
  back:"M20 12H4m6-6-6 6 6 6",
  plus:"M5 12h14M12 5v14",
  upload:"M12 16V3M6 9l6-6 6 6M4 15v5h16v-5",
  download:"M12 3v13m-6-6 6 6 6-6M4 16v5h16v-5",
  box:"m3 7 9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5V13",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  alert:"M10.3 4.2a2 2 0 0 1 3.4 0l8 13.8a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3zM12 9v4m0 4v.1",
  check:"M4 12l5 5L20 6",
  shield:"m12 2 8 3v6c0 5-4 9-8 11-4-2-8-6-8-11V5zM8 12l3 3 5-6",
  voice:"M9 5a3 3 0 1 1 6 0v6a3 3 0 0 1-6 0zM5 10v1a7 7 0 0 0 14 0v-1m-7 8v4m-4 0h8",
  text:"M4 4h16q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 1-2M8 9h9m-9 4h6",
  photo:"M3 4h18v16H3zM3 17l7-7 6 6 2-2 3 3M17 9a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
};
function icon(name, size=18) {
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name] || paths.file}"/></svg>`;
}
document.querySelectorAll("[data-icon]").forEach(e=>e.insertAdjacentHTML("afterbegin",icon(e.dataset.icon,19)));
