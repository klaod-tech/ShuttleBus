// 보고서용 ERD 그림: 표 배치(ELK layered) + 직각 선 → SVG
// 사용: python scripts/erd/schema_to_erd.py <alembic --sql 결과> --json > /tmp/erd.json
//       node scripts/erd/erd_layout.js /tmp/erd.json erd-layout.svg
//
// 배치 원칙 (TeamProjectBase docs/05 2절에서 가져옴)
// - 세로형: 부모 표 위 → 자식 표 아래. 선은 부모 표 아래에서 나와 자식 FK 줄 옆으로 수평으로 바로 들어간다 (끝에서 꺾지 않음)
// - 선이 몰리는 층 사이 통로는 선 개수만큼 넓어지고, 선이 없는 곳은 좁게 (edgeEdgeBetweenLayers)
// - 꼬임(교차) 최소화를 최대한 오래 계산 (thoroughness)
// - 선 색 = 출발한 부모 표 머리 색 (어느 표에서 온 선인지 구분)
// - 기본은 세로형(부모 위 → 자식 아래). 가로형이 필요하면 ERD_DIRECTION=RIGHT
// 간격을 바꾸고 싶으면: ELK_OPTS='{"elk.spacing.edgeEdge":"20"}' node scripts/erd/erd_layout.js ...
const fs = require("fs");
const ELK = require("elkjs/lib/elk.bundled.js");

const [, , inPath, outPath] = process.argv;
const data = JSON.parse(fs.readFileSync(inPath, "utf8"));

const FONT = 12, CH = 7.2, ROW = 20, HEAD = 26, PADX = 8;
const PALETTE = ["#E5484D", "#18794E", "#0090FF", "#F76B15", "#8E4EC6", "#12A594", "#D6409F", "#AB6400", "#3E63DD", "#6E56CF"];
const textW = (s) => [...String(s)].reduce((w, c) => w + (c.charCodeAt(0) > 0x2e80 ? FONT : CH), 0);

// 방향: DOWN(기본, 부모가 위 → 자식이 아래) 또는 RIGHT(부모가 왼쪽)
const DIR = (process.env.ERD_DIRECTION || "DOWN").toUpperCase();
const nodes = [], edges = [], layout = {};
for (const t of data.tables) {
  const nameW = Math.max(textW(t.name) + 2 * PADX, ...t.columns.map((c) => textW(c.name) + 2 * PADX));
  const typeW = Math.max(40, ...t.columns.map((c) => textW(c.type + (c.key ? " · " + c.key : "")) + 2 * PADX));
  const w = Math.ceil(nameW + typeW), h = HEAD + ROW * t.columns.length;
  const ports = [];
  t.columns.forEach((c, i) => {
    const y = HEAD + ROW * i + ROW / 2;
    ports.push({ id: `${t.name}.${c.name}.W`, width: 1, height: 1, x: -1, y, layoutOptions: { "elk.port.side": "WEST" } });
    ports.push({ id: `${t.name}.${c.name}.E`, width: 1, height: 1, x: w, y, layoutOptions: { "elk.port.side": "EAST" } });
  });
  // 세로형: 부모 쪽 선은 표 아래 가운데에서 나간다 (위에서 아래로 내려가는 흐름)
  ports.push({ id: `${t.name}.$out`, width: 1, height: 1, x: w / 2, y: h, layoutOptions: { "elk.port.side": "SOUTH" } });
  nodes.push({ id: t.name, width: w, height: h, ports, layoutOptions: { "elk.portConstraints": "FIXED_POS" } });
  layout[t.name] = { t, w, h, nameW };
}
const parentColor = {};
data.relations.forEach((r, i) => {
  if (!layout[r.parent] || !layout[r.child]) return;
  const pk = layout[r.parent].t.columns.find((c) => c.key && c.key.includes("PK")) || layout[r.parent].t.columns[0];
  if (!(r.parent in parentColor)) parentColor[r.parent] = PALETTE[Object.keys(parentColor).length % PALETTE.length];
  edges.push({ id: `e${i}`, sources: [DIR === "DOWN" ? `${r.parent}.$out` : `${r.parent}.${pk.name}.E`], targets: [`${r.child}.${r.column}.W`], color: parentColor[r.parent], self: r.parent === r.child });
});

const opts = Object.assign({
  "elk.algorithm": "layered",
  "elk.direction": DIR,
  "elk.edgeRouting": "ORTHOGONAL",
  "elk.spacing.nodeNode": "20",                              // 같은 층 표 사이 (좁게)
  "elk.layered.spacing.nodeNodeBetweenLayers": "44",         // 층 사이 기본 간격 (좁게)
  "elk.layered.spacing.edgeNodeBetweenLayers": "26",         // 선과 표 사이
  "elk.layered.spacing.edgeEdgeBetweenLayers": "16",         // 통로 안 선끼리 (선이 많을수록 통로가 넓어짐)
  "elk.spacing.edgeEdge": "16",
  "elk.spacing.edgeNode": "22",
  "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
  "elk.layered.crossingMinimization.greedySwitch.type": "TWO_SIDED",
  "elk.layered.thoroughness": "300",
  "elk.layered.highDegreeNodes.treatment": "true",
  "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
  "elk.layered.nodePlacement.favorStraightEdges": "true",
  "elk.layered.mergeEdges": "false",
  "elk.separateConnectedComponents": "true",
  "elk.spacing.componentComponent": "60",
  "elk.aspectRatio": "1.6",
  "elk.padding": "[top=30,left=30,bottom=30,right=30]",
}, JSON.parse(process.env.ELK_OPTS || "{}"));

new ELK().layout({ id: "root", layoutOptions: opts, children: nodes, edges: edges.map(({ id, sources, targets }) => ({ id, sources, targets })) })
  .then((g) => {
    const W = Math.ceil(g.width), H = Math.ceil(g.height);
    const S = [`<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family="Noto Sans CJK KR, Helvetica, Arial, sans-serif" font-size="${FONT}">`,
      `<rect width="100%" height="100%" fill="#FFFFFF"/>`];
    const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
    // 선 먼저 (표 아래)
    const byId = Object.fromEntries(edges.map((e) => [e.id, e]));
    for (const e of g.edges || []) {
      const meta = byId[e.id];
      for (const sec of e.sections || []) {
        const pts = [sec.startPoint, ...(sec.bendPoints || []), sec.endPoint];
        // 모서리를 살짝 둥글게
        let d = `M${pts[0].x},${pts[0].y}`;
        for (let i = 1; i < pts.length; i++) {
          const p = pts[i], prev = pts[i - 1], next = pts[i + 1];
          if (!next) { d += ` L${p.x},${p.y}`; break; }
          const r = Math.min(6, Math.hypot(p.x - prev.x, p.y - prev.y) / 2, Math.hypot(next.x - p.x, next.y - p.y) / 2);
          const a = { x: p.x - Math.sign(p.x - prev.x) * r, y: p.y - Math.sign(p.y - prev.y) * r };
          const b = { x: p.x + Math.sign(next.x - p.x) * r, y: p.y + Math.sign(next.y - p.y) * r };
          d += ` L${a.x},${a.y} Q${p.x},${p.y} ${b.x},${b.y}`;
        }
        S.push(`<path d="${d}" fill="none" stroke="${meta.color}" stroke-width="1.4" stroke-opacity="0.85"/>`);
        // 자식 쪽 끝: 까마귀발(여러 개), 부모 쪽 끝: 막대(하나)
        // 마지막/첫 구간의 방향을 보고 표시를 돌린다 (가로형, 세로형 모두)
        const end = sec.endPoint, st = sec.startPoint;
        const pe = pts[pts.length - 2], pn = pts[1];
        const u = { x: Math.sign(end.x - pe.x), y: Math.sign(end.y - pe.y) };   // 자식 표로 들어가는 방향
        const v = { x: Math.sign(pn.x - st.x), y: Math.sign(pn.y - st.y) };     // 부모 표에서 나오는 방향
        const bx = end.x - u.x * 9, by = end.y - u.y * 9, nx = -u.y * 5, ny = u.x * 5;
        S.push(`<path d="M${bx},${by} L${end.x + nx},${end.y + ny} M${bx},${by} L${end.x},${end.y} M${bx},${by} L${end.x - nx},${end.y - ny}" stroke="${meta.color}" stroke-width="1.4" fill="none"/>`);
        const cx = st.x + v.x * 5, cy = st.y + v.y * 5;
        S.push(`<path d="M${cx - v.y * 5},${cy - v.x * 5} L${cx + v.y * 5},${cy + v.x * 5}" stroke="${meta.color}" stroke-width="1.4"/>`);
      }
    }
    for (const n of g.children) {
      const { t, w, nameW } = layout[n.id];
      const x = n.x, y = n.y;
      const color = parentColor[t.name] || "#202B33";
      S.push(`<g><rect x="${x}" y="${y}" width="${w}" height="${n.height}" rx="4" fill="#FFFFFF" stroke="#C9D1D7"/>`);
      S.push(`<rect x="${x}" y="${y}" width="${w}" height="${HEAD}" rx="4" fill="${color}"/><rect x="${x}" y="${y + HEAD - 4}" width="${w}" height="4" fill="${color}"/>`);
      S.push(`<text x="${x + PADX}" y="${y + HEAD / 2 + 4}" fill="#FFFFFF" font-weight="bold">${esc(t.name)}</text>`);
      t.columns.forEach((c, i) => {
        const ry = y + HEAD + ROW * i;
        if (i % 2 === 1) S.push(`<rect x="${x + 1}" y="${ry}" width="${w - 2}" height="${ROW}" fill="#F5F7F9"/>`);
        const bold = c.key && c.key.includes("PK") ? ` font-weight="bold"` : "";
        S.push(`<text x="${x + PADX}" y="${ry + ROW / 2 + 4}" fill="#202B33"${bold}>${esc(c.name)}</text>`);
        S.push(`<text x="${x + nameW + PADX}" y="${ry + ROW / 2 + 4}" fill="#61707B">${esc(c.type)}${c.key ? `<tspan fill="#18794E" font-weight="bold"> ${esc(c.key)}</tspan>` : ""}</text>`);
      });
      S.push(`</g>`);
    }
    S.push("</svg>");
    fs.writeFileSync(outPath, S.join("\n"));
    console.log(`${outPath}: ${W}x${H}, 표 ${g.children.length}, 선 ${(g.edges || []).length}`);
  })
  .catch((e) => { console.error(e); process.exit(1); });
