import { Aligner, CSV_HEADER, csvLine, parseDataLine, Part, PARTS, Row } from "./align";

// Simulated boards, delivered the way BLE does it: batched at 30 ms connection events, some
// boards held up behind a varying backlog (what macOS did to the earlier connections).
const SAMPLE_US = 10_000;
const EVENT_US = 30_000;
const OFFSET_US: Record<Part, number> = { fore: 5e6, bicep: 2e6, waist: 9e6 };

function rng(seed: number) {
  return () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
}

type Delivery = { at: number; part: Part; us: number; vals: number[] };
type Options = {
  backlogUs?: Partial<Record<Part, number>>;
  /** Lose this sample? (true time in us) */
  lose?: (part: Part, trueUs: number, rand: () => number) => boolean;
};

const wave = (s: number) => Math.sin((s / 2) * Math.PI); // changes at up to 1.57/s
const valuesAt = (s: number) => [wave(s), -1, 0, 0, 0, 0];

function simulate(seconds: number, { backlogUs = {}, lose = () => false }: Options = {}) {
  const out: Delivery[] = [];
  PARTS.forEach((part, k) => {
    const rand = rng(k + 1);
    const phase = rand() * EVENT_US;
    let last = 0;
    for (let t = 1e6; t < 1e6 + seconds * 1e6; t += SAMPLE_US) {
      if (lose(part, t, rand)) continue;
      const event = Math.ceil((t - phase) / EVENT_US) * EVENT_US + phase;
      const backlog = rand() < 0.7 ? (backlogUs[part] ?? 0) * rand() : 0;
      last = Math.max(last, event + backlog);
      out.push({ at: last, part, us: t - OFFSET_US[part], vals: valuesAt(t / 1e6) });
    }
  });
  return out.sort((a, b) => a.at - b.at);
}

function run(deliveries: Delivery[]): Row[] {
  const a = new Aligner();
  const rows: Row[] = [];
  for (const d of deliveries) {
    a.push(d.part, d.us, d.vals, d.at);
    rows.push(...a.drain());
  }
  return rows;
}

const blanks = (rows: Row[], part: Part) => rows.filter((r) => r[part] === null).length;

function expectEvery10ms(rows: Row[]) {
  expect(rows[0].t).toBe(0);
  rows.forEach((r, i) => expect(r.t).toBeCloseTo(i * 0.01, 9));
}

test("one row every 10 ms from t = 0, every board filled in", () => {
  const rows = run(simulate(8));
  expect(rows.length).toBeGreaterThan(400);
  expectEvery10ms(rows);
  PARTS.forEach((p) => expect(blanks(rows, p)).toBe(0));
});

test("boards stay aligned when some links are backlogged by up to 80 ms", () => {
  const rows = run(simulate(10, { backlogUs: { bicep: 80_000, waist: 40_000 } }));
  expect(rows.length).toBeGreaterThan(400);
  // The same wave on every board: 0.02 apart is ~13 ms of misalignment
  for (const r of rows) {
    expect(Math.abs(r.fore![0] - r.bicep![0])).toBeLessThan(0.02);
    expect(Math.abs(r.fore![0] - r.waist![0])).toBeLessThan(0.02);
  }
});

test("a board losing a quarter of its samples in short bursts is bridged, at full rate", () => {
  // Bicep loses runs of 1-4 samples (gaps of up to 50 ms), about a quarter of everything it sends
  let toLose = 0;
  let justLost = false;
  const lose = (part: Part, _t: number, rand: () => number) => {
    if (part !== "bicep") return false;
    if (toLose > 0) {
      toLose--;
      return (justLost = true);
    }
    if (!justLost && rand() < 0.15) {
      toLose = Math.floor(rand() * 4); // this one plus up to 3 more
      return (justLost = true);
    }
    return (justLost = false); // a kept sample always separates two runs
  };
  const rows = run(simulate(10, { lose }));
  expectEvery10ms(rows);
  expect(blanks(rows, "bicep")).toBe(0);
  for (const r of rows) expect(Math.abs(r.fore![0] - r.bicep![0])).toBeLessThan(0.02);
});

test("a long hole in one board blanks only that board, and only for the hole", () => {
  const hole = (part: Part, t: number) => part === "bicep" && t > 6e6 && t < 7e6; // 1 s
  const rows = run(simulate(10, { lose: hole }));
  expectEvery10ms(rows);
  expect(blanks(rows, "fore")).toBe(0);
  expect(blanks(rows, "waist")).toBe(0);
  expect(blanks(rows, "bicep")).toBeGreaterThan(90);
  expect(blanks(rows, "bicep")).toBeLessThan(110);
});

test("a board that stops sending doesn't stop the others", () => {
  const off = (part: Part, t: number) => part === "waist" && t > 6e6; // switched off at 6 s
  const rows = run(simulate(12, { lose: off }));
  expectEvery10ms(rows);
  expect(rows.length).toBeGreaterThan(700);
  expect(blanks(rows, "fore")).toBe(0);
  expect(blanks(rows, "bicep")).toBe(0);
  expect(rows[rows.length - 1].waist).toBeNull();
});

test("a board that never connects: rows still start, with it blank", () => {
  const rows = run(simulate(15, { lose: (part) => part === "waist" }));
  expect(rows.length).toBeGreaterThan(300);
  expectEvery10ms(rows);
  expect(blanks(rows, "waist")).toBe(rows.length);
  expect(blanks(rows, "fore")).toBe(0);
});

test("a rebooted board re-syncs", () => {
  const a = new Aligner();
  for (let i = 0; i < 600; i++) a.push("bicep", 50e6 + i * SAMPLE_US, [0, -1, 0, 0, 0, 0], 60e6 + i * SAMPLE_US);
  expect(a.synced("bicep")).toBe(true);
  expect(a.push("bicep", 1000, [0, -1, 0, 0, 0, 0], 70e6)).toBe(true);
  expect(a.synced("bicep")).toBe(false);
});

test("CSV lines have the logger's columns, blank where a board had no data", () => {
  const row = { t: 1.23, fore: [1, 0, 0, 0.5, 0, 0], bicep: [0, -1, 0, 0, 0, 0], waist: null };
  const v = csvLine("good_form", row).split(",");
  expect(v).toHaveLength(CSV_HEADER.length);
  expect(v[0]).toBe("good_form");
  expect(v[1]).toBe("1.23");
  expect(v[CSV_HEADER.indexOf("fore_tilt")]).toBe("90");
  expect(v[CSV_HEADER.indexOf("bicep_tilt")]).toBe("0");
  expect(v[CSV_HEADER.indexOf("elbow_deg")]).toBe("90");
  expect(v[CSV_HEADER.indexOf("waist_ax")]).toBe("");
  expect(v[CSV_HEADER.indexOf("waist_tilt")]).toBe("");

  const noBicep = csvLine("x", { ...row, bicep: null }).split(",");
  expect(noBicep[CSV_HEADER.indexOf("elbow_deg")]).toBe("");
});

test("parses the boards' data lines", () => {
  expect(parseDataLine("D,fore,123456,0.012,-0.032,-0.980,-0.67,-0.12,0.37")).toEqual({
    part: "fore",
    us: 123456,
    vals: [0.012, -0.032, -0.98, -0.67, -0.12, 0.37],
  });
  expect(parseDataLine("S,fore,4,123")).toBeNull();
  expect(parseDataLine("D,fore,12,0.1")).toBeNull();
  expect(parseDataLine("# ERROR: fore IMU init failed")).toBeNull();
});
