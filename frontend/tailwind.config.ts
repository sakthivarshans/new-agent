import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#F7F8FA", side: "#ECEFF3", panel: "#FFFFFF", ink: "#16202B", muted: "#667380", line: "#DCE1E8",
        accent: { DEFAULT: "#1E5C58", soft: "#E2EEED", dark: "#174844" },
        ledger: "#F0F3F6", warn: "#A8650F", warnsoft: "#FBF1E1", bad: "#B3382C", badsoft: "#FBE9E7", good: "#2E7D4F",
      },
      fontFamily: {
        sans: ['ui-sans-serif', 'system-ui', '-apple-system', '"Segoe UI"', 'Roboto', 'sans-serif'],
        serif: ['"Iowan Old Style"', '"Palatino Linotype"', 'Palatino', 'Georgia', 'serif'],
      },
    },
  },
  plugins: [],
};
export default config;
