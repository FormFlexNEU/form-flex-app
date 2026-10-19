import { palette, patientType, radius, space, minTouch, type Colors } from "@formflex/design-tokens";
import { useColorScheme } from "react-native";

export type Theme = { colors: Colors; type: typeof patientType; space: typeof space; radius: typeof radius; minTouch: number };

/** Follows the OS light/dark setting (UX-07). Font sizes scale with Dynamic Type by default. */
export function useTheme(): Theme {
  const scheme = useColorScheme() === "dark" ? "dark" : "light";
  return { colors: palette[scheme], type: patientType, space, radius, minTouch };
}
