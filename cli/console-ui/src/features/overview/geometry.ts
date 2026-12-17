// Where each layer sits on the overview map and how the edges between them are drawn. Positions
// are computed from the measured width, so the map fills whatever room the page gives it.
//
//   col 0            1            2               3          4
//   row 0  chat                                  lens  ──▶  vault
//            └─┐                                   ▲      ┌──▶
//   row 1      ├─▶  keystone ─▶  shield+proof ─▶ weave ───┴──▶ conduit
//            ┌─┘                                   ▼             ▼
//   row 2  admin                                 relay       cortex+forge
import type { LayerId } from "@/api/types";

export interface Point {
  x: number;
  y: number;
}

export interface Cell {
  col: number;
  row: number;
}

/** Grid cells of the layers on the answer path. The platform band is laid out under the map. */
export const CELLS: Partial<Record<LayerId, Cell>> = {
  "converse-chat": { col: 0, row: 0 },
  "converse-admin": { col: 0, row: 2 },
  keystone: { col: 1, row: 1 },
  "shield-proof": { col: 2, row: 1 },
  weave: { col: 3, row: 1 },
  lens: { col: 3, row: 0 },
  relay: { col: 3, row: 2 },
  vault: { col: 4, row: 0 },
  conduit: { col: 4, row: 1 },
  "cortex-forge": { col: 4, row: 2 },
};

const COLS = 5;
const ROWS = 3;
const PAD_X = 24;
const PAD_TOP = 48;
const PAD_BOTTOM = 28;
const NODE_H = 84;
const ROW_GAP = 52;
const MIN_COL_GAP = 36;
const NODE_MIN_W = 112;
const NODE_MAX_W = 216;
/** How far an edge's label sits from the edge of the nearest row of tiles. */
const LANE = 13;
/** Distance between two edges that enter the same side of a tile. */
const PORT_STEP = 14;
const ARROW = 6;
const CORNER = 6;

export const MAP_HEIGHT = PAD_TOP + ROWS * NODE_H + (ROWS - 1) * ROW_GAP + PAD_BOTTOM;

export interface Geometry {
  width: number;
  height: number;
  nodeW: number;
  nodeH: number;
  colGap: number;
  left: (col: number) => number;
  top: (row: number) => number;
}

export function geometry(width: number): Geometry {
  const room = width - 2 * PAD_X;
  const nodeW = Math.round(
    Math.min(NODE_MAX_W, Math.max(NODE_MIN_W, (room - (COLS - 1) * MIN_COL_GAP) / COLS)),
  );
  const colGap = Math.max(MIN_COL_GAP / 2, (room - COLS * nodeW) / (COLS - 1));
  return {
    width,
    height: MAP_HEIGHT,
    nodeW,
    nodeH: NODE_H,
    colGap,
    left: (col) => Math.round(PAD_X + col * (nodeW + colGap)),
    top: (row) => PAD_TOP + row * (NODE_H + ROW_GAP),
  };
}

export interface EdgeInput {
  from: LayerId;
  to: LayerId;
  label: string;
}

export interface EdgeShape extends EdgeInput {
  key: string;
  /** The line, ending where the arrowhead starts. */
  line: string;
  /** The arrowhead, a closed triangle whose tip touches the target tile. */
  head: string;
  /** Centre of the label. */
  labelAt: Point;
}

/** Snap to the middle of a pixel so a 1 px line is drawn on one row of pixels, not two. */
function crisp(value: number): number {
  return Math.round(value) + 0.5;
}

function towards(from: Point, to: Point, distance: number): Point {
  const length = Math.hypot(to.x - from.x, to.y - from.y);
  if (length === 0) return from;
  const t = distance / length;
  return { x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t };
}

/** A polyline through `points` with its corners rounded. */
function lineThrough(points: readonly Point[]): string {
  let d = "";
  points.forEach((point, index) => {
    const previous = points[index - 1];
    const next = points[index + 1];
    if (previous === undefined) {
      d = `M${point.x} ${point.y}`;
    } else if (next === undefined) {
      d += ` L${point.x} ${point.y}`;
    } else {
      const radius = Math.min(
        CORNER,
        Math.hypot(point.x - previous.x, point.y - previous.y) / 2,
        Math.hypot(next.x - point.x, next.y - point.y) / 2,
      );
      const before = towards(point, previous, radius);
      const after = towards(point, next, radius);
      d += ` L${before.x} ${before.y} Q${point.x} ${point.y} ${after.x} ${after.y}`;
    }
  });
  return d;
}

function arrowHead(tip: Point, from: Point): string {
  const base = towards(tip, from, ARROW);
  // A unit vector across the direction of travel.
  const length = Math.hypot(tip.x - from.x, tip.y - from.y) || 1;
  const across = { x: -(tip.y - from.y) / length, y: (tip.x - from.x) / length };
  const half = ARROW * 0.55;
  return (
    `M${tip.x} ${tip.y}` +
    ` L${base.x + across.x * half} ${base.y + across.y * half}` +
    ` L${base.x - across.x * half} ${base.y - across.y * half} Z`
  );
}

/** Lay out every edge whose two ends are on the grid.
 *
 * An edge leaves the side of its tile that faces the target. Edges between neighbours in a row
 * or a column are straight; the rest take one elbow in the gap before the target's column.
 * When several edges enter the same side of a tile they are spread apart, so each arrowhead
 * can be told from the others. Labels sit in the free lanes between rows, placed so that the
 * labels shown together for any one layer do not overlap. */
export function layoutEdges(edges: readonly EdgeInput[], g: Geometry): EdgeShape[] {
  const placed = edges.flatMap((edge) => {
    const from = CELLS[edge.from];
    const to = CELLS[edge.to];
    return from !== undefined && to !== undefined && edge.from !== edge.to
      ? [{ edge, from, to }]
      : [];
  });

  const centreX = (cell: Cell) => g.left(cell.col) + g.nodeW / 2;
  const centreY = (cell: Cell) => g.top(cell.row) + g.nodeH / 2;

  return placed.map(({ edge, from, to }) => {
    const key = `${edge.from}>${edge.to}`;
    let points: Point[];
    let labelAt: Point;

    if (from.col === to.col) {
      // Straight up or down a column.
      const down = to.row > from.row;
      const x = crisp(centreX(from));
      const start = { x, y: down ? g.top(from.row) + g.nodeH : g.top(from.row) };
      const end = { x, y: down ? g.top(to.row) - 2 : g.top(to.row) + g.nodeH + 2 };
      points = [start, end];
      labelAt = { x, y: down ? end.y + 2 - LANE : end.y - 2 + LANE };
    } else {
      const right = to.col > from.col;
      // Edges arriving on this side from other rows are spread around the centre.
      const rivals = placed
        .filter((other) => other.edge.to === edge.to && other.to.col !== other.from.col)
        .filter((other) => other.from.col < other.to.col === right);
      const above = rivals.filter((other) => other.from.row < to.row);
      const below = rivals.filter((other) => other.from.row > to.row);
      const shift =
        from.row < to.row
          ? -PORT_STEP * (above.findIndex((other) => other.edge === edge) + 1)
          : from.row > to.row
            ? PORT_STEP * (below.findIndex((other) => other.edge === edge) + 1)
            : 0;
      const start = {
        x: right ? g.left(from.col) + g.nodeW : g.left(from.col),
        y: crisp(centreY(from)),
      };
      const end = {
        x: right ? g.left(to.col) - 2 : g.left(to.col) + g.nodeW + 2,
        y: crisp(centreY(to) + shift),
      };
      if (from.row === to.row) {
        points = [start, end];
        // Above the top row, under every other row: the lanes the elbows leave free.
        labelAt = {
          x: (start.x + end.x) / 2,
          y: from.row === 0 ? g.top(0) - LANE : g.top(from.row) + g.nodeH + LANE,
        };
      } else {
        const channel = crisp(
          right ? g.left(to.col) - g.colGap / 2 : g.left(to.col) + g.nodeW + g.colGap / 2,
        );
        points = [start, { x: channel, y: start.y }, { x: channel, y: end.y }, end];
        // On the upright part, in the lane next to the row it leaves.
        labelAt = {
          x: channel,
          y: to.row > from.row ? g.top(from.row) + g.nodeH + LANE : g.top(from.row) - LANE,
        };
      }
    }

    const tip = points[points.length - 1];
    const beforeTip = points[points.length - 2];
    if (tip === undefined || beforeTip === undefined) {
      return { ...edge, key, line: "", head: "", labelAt };
    }
    const lineEnd = towards(tip, beforeTip, ARROW - 1);
    return {
      ...edge,
      key,
      line: lineThrough([...points.slice(0, -1), lineEnd]),
      head: arrowHead(tip, beforeTip),
      labelAt,
    };
  });
}
