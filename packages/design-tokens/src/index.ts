/**
 * Design tokens shared by the patient app and PT dashboard (SRS 4.5, UX-11).
 *
 * Color pairs are chosen for WCAG 2.2 AA on their surface (UX-02). Status colors are never
 * used alone: always pair with an icon and a word (UX-04).
 */

export const palette = {
  light: {
    background: "#F6F7F5",
    surface: "#FFFFFF",
    surfaceMuted: "#EEF0F2",
    border: "#D3D7DC",
    text: "#16191D",
    textMuted: "#47505A",
    primary: "#1D5BB8",
    onPrimary: "#FFFFFF",
    good: "#1A7338",
    goodSurface: "#E5F4EA",
    bad: "#AE2A1F",
    badSurface: "#FBE9E7",
    warn: "#7F5300",
    warnSurface: "#FFF3D6",
    focus: "#1D5BB8",
  },
  dark: {
    background: "#101214",
    surface: "#1A1D20",
    surfaceMuted: "#24282C",
    border: "#3A4047",
    text: "#F1F3F5",
    textMuted: "#B6BDC5",
    primary: "#8AB6FF",
    onPrimary: "#0B1A33",
    good: "#73D193",
    goodSurface: "#15301F",
    bad: "#FF9A8F",
    badSurface: "#3A1A17",
    warn: "#F5C66A",
    warnSurface: "#352A12",
    focus: "#8AB6FF",
  },
} as const;

export type ColorScheme = keyof typeof palette;
export type Colors = { [K in keyof (typeof palette)["light"]]: string };

/** 4-pt spacing scale. */
export const space = { xs: 4, sm: 8, md: 16, lg: 24, xl: 32, xxl: 48 } as const;

export const radius = { sm: 8, md: 12, lg: 20, pill: 999 } as const;

/** Patient app type scale: body >= 18 (UX-01), key metrics >= 32. */
export const patientType = {
  body: 18,
  bodyLarge: 20,
  label: 16,
  title: 26,
  headline: 30,
  metric: 44,
} as const;

/** Dashboard type scale (denser, desktop). */
export const dashboardType = {
  small: 13,
  body: 15,
  title: 20,
  headline: 26,
  metric: 32,
} as const;

/** Minimum touch target (UX-03). */
export const minTouch = 48;

/** Plain-language fault labels used on both clients (UX-06). */
export const faultCopy: Record<string, { short: string; cue: string }> = {
  upper_arm_swing: { short: "Elbow moving", cue: "Keep your elbow by your side" },
  incomplete_rom: { short: "Not all the way up", cue: "Lift all the way up" },
  incomplete_extension: { short: "Not all the way down", cue: "Straighten your arm at the bottom" },
  too_fast: { short: "Too fast", cue: "Slow and steady" },
  body_lean: { short: "Leaning", cue: "Stand tall and still" },
};
