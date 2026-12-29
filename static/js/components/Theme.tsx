import { useGetProfileQuery } from "../ducks/profile";
import React from "react";

import {
  alpha,
  createTheme,
  lighten,
  StyledEngineProvider,
  ThemeProvider,
} from "@mui/material/styles";
import CssBaseline from "@mui/material/CssBaseline";
import { grey } from "@mui/material/colors";

interface ThemeProps {
  disableTransitions?: boolean;
  children: React.ReactNode;
}

const THEME_KEY = "skyportal:theme";
const SCHEME_KEY = "skyportal:darkScheme";

interface DarkScheme {
  label: string;
  default: string;
  paper: string;
  error: string;
  text: string;
  textSecondary: string;
  divider: string;
  scrollTrack: string;
  scrollThumb: string;
}

export const DARK_SCHEMES = {
  slate: {
    label: "Blue",
    default: "#0e1726",
    paper: "#16233a",
    error: "#ff6b74",
    text: "#e6edf5",
    textSecondary: "#9fb3c8",
    divider: "rgba(168, 218, 220, 0.16)",
    scrollTrack: "#16233a",
    scrollThumb: "#1e3050",
  },
  graphite: {
    label: "Dark",
    default: "#303030",
    paper: "#424242",
    error: "#ff6b74",
    text: "#fafafa",
    textSecondary: "rgba(255, 255, 255, 0.7)",
    divider: "rgba(255, 255, 255, 0.16)",
    scrollTrack: "#303030",
    scrollThumb: "#4e4e4e",
  },
} satisfies Record<string, DarkScheme>;

export type DarkSchemeName = keyof typeof DARK_SCHEMES;

export const LIGHT_BACKGROUND = "#f0f2f5";

export const DEFAULT_DARK_SCHEME: DarkSchemeName = "slate";

const schemeFor = (name?: string | null): DarkScheme =>
  name && name in DARK_SCHEMES
    ? DARK_SCHEMES[name as DarkSchemeName]
    : DARK_SCHEMES[DEFAULT_DARK_SCHEME];

const Theme = ({ disableTransitions = false, children }: ThemeProps) => {
  const preferences = useGetProfileQuery().data?.preferences as any;
  const profileTheme = preferences?.theme;
  const profileScheme = preferences?.darkScheme;
  const [stored] = React.useState(() => ({
    theme: window.localStorage.getItem(THEME_KEY),
    scheme: window.localStorage.getItem(SCHEME_KEY),
  }));
  const theme = profileTheme ?? stored.theme ?? undefined;
  const dark = theme === "dark";
  const scheme = schemeFor(profileScheme ?? stored.scheme);

  React.useEffect(() => {
    if (!profileTheme) return;
    window.localStorage.setItem(THEME_KEY, profileTheme);
    if (profileScheme) window.localStorage.setItem(SCHEME_KEY, profileScheme);
    document.documentElement.style.backgroundColor =
      profileTheme === "dark" ? schemeFor(profileScheme).default : "";
  }, [profileTheme, profileScheme]);

  const primaryColor = "#457b9d";
  const secondaryColor = "#b1dae9";
  const linkColor = dark ? lighten(primaryColor, 0.5) : primaryColor;

  const baseTheme = createTheme({
    palette: {
      mode: theme || "light",
      grey: dark
        ? {
            main: lighten(scheme.paper, 0.08),
            dark: lighten(scheme.paper, 0.16),
          }
        : { main: grey[300], dark: grey[400] },
    },
  } as any);
  const materialTheme = createTheme(baseTheme, {
    palette: {
      mode: theme || "light",
      primary: {
        main: primaryColor,
        light: primaryColor,
        dark: "#1d3557",
        contrastText: "#fff",
      },
      secondary: {
        main: secondaryColor,
        light: secondaryColor,
        dark: "#76aace",
        contrastText: "#fff",
      },
      warning: {
        main: "#fca311",
      },
      error: {
        main: dark ? scheme.error : "#e63946",
      },
      background: dark
        ? { default: scheme.default, paper: scheme.paper }
        : { default: LIGHT_BACKGROUND, paper: LIGHT_BACKGROUND },
      ...(dark && {
        text: { primary: scheme.text, secondary: scheme.textSecondary },
        divider: scheme.divider,
      }),
    },
    plotFontSizes: {
      titleFontSize: 15,
      labelFontSize: 15,
    },
    components: {
      MuiSkeleton: {
        defaultProps: {
          animation: "wave",
        },
      },
      MuiLink: {
        defaultProps: {
          color: linkColor,
          underline: "none",
        },
        styleOverrides: {
          root: {
            fontWeight: "bold",
          },
        },
      },
      MuiButton: {
        defaultProps: {
          disableElevation: true,
        },
        variants: [
          {
            props: { variant: "contained", color: "grey" },
            style: {
              color: baseTheme.palette.getContrastText(
                (baseTheme.palette.grey as any).main,
              ),
            },
          },
        ],
      },
      MuiCssBaseline: {
        styleOverrides: {
          "@global": {
            html: {
              fontFamily: "Roboto, Helvetica, Arial, sans-serif",

              /* Scrollbar styling */

              /* Works on Firefox */
              scrollbarWidth: "thin",
              scrollbarColor: dark
                ? `${scheme.scrollThumb} ${scheme.scrollTrack}`
                : `${grey[400]} ${grey[100]}`,
              overflowY: "auto",

              /* Works on Chrome, Edge, and Safari */
              "& *::-webkit-scrollbar": {
                width: "12px",
              },

              "& *::-webkit-scrollbar-track": {
                background: dark ? scheme.scrollTrack : grey[100],
              },

              "& *::-webkit-scrollbar-thumb": {
                backgroundColor: dark ? scheme.scrollThumb : grey[400],
                borderRadius: "20px",
                border: dark
                  ? `3px solid ${scheme.scrollTrack}`
                  : `3px solid ${grey[100]}`,
              },
            },
          },
          ":where(a:not(.MuiButtonBase-root))": {
            color: linkColor,
            fontWeight: "bold",
            textDecoration: "none",
          },
          ":where(.MuiDataGrid-cell) a": {
            color: "inherit",
            fontWeight: "inherit",
            transition: baseTheme.transitions.create("color", {
              duration: baseTheme.transitions.duration.short,
            }),
            "&:where(:hover)": { color: dark ? secondaryColor : primaryColor },
          },
          ":where(.MuiTooltip-tooltip) a": { color: secondaryColor },
          ".rbc-current-time-indicator": {
            backgroundColor: "#87ea12 !important",
            height: "2px !important",
          },
          ".MuiMenuItem-root[data-value='']": {
            color: "grey",
          },
          ...(dark && {
            "html body #vg-tooltip-element": {
              backgroundColor: scheme.paper,
              border: `1px solid ${scheme.divider}`,
              color: scheme.text,
            },
            "html body #vg-tooltip-element table tr td.key": {
              color: scheme.textSecondary,
            },
            "html body .rbc-calendar": {
              "& .rbc-toolbar button": {
                color: scheme.text,
                borderColor: scheme.divider,
              },
              "& .rbc-toolbar button:hover, & .rbc-toolbar button:focus, & .rbc-toolbar button:active, & .rbc-toolbar button.rbc-active":
                {
                  color: scheme.text,
                  backgroundColor: lighten(scheme.paper, 0.08),
                  borderColor: scheme.divider,
                  boxShadow: "none",
                },
              "& .rbc-month-view, & .rbc-month-row + .rbc-month-row, & .rbc-day-bg + .rbc-day-bg, & .rbc-header, & .rbc-header + .rbc-header, & .rbc-time-view, & .rbc-time-header > .rbc-row:first-child, & .rbc-time-header-content, & .rbc-time-header.rbc-overflowing, & .rbc-allday-cell + .rbc-allday-cell, & .rbc-time-content, & .rbc-time-content > * + * > *, & .rbc-timeslot-group, & .rbc-day-slot .rbc-time-slot, & .rbc-agenda-view table.rbc-agenda-table, & .rbc-agenda-view table.rbc-agenda-table *":
                { borderColor: scheme.divider },
              "& .rbc-today": { backgroundColor: alpha(primaryColor, 0.15) },
              "& .rbc-off-range-bg": { background: scheme.default },
              "& .rbc-off-range": { color: scheme.textSecondary },
            },
          }),
        },
      },
    },

    // Only added during testing; removes animations, transitions, and
    // rippple effects
    ...(disableTransitions && {
      components: {
        defaultProps: {
          MuiButtonBase: {
            disableRipple: true,
          },
        },
        MuiCssBaseline: {
          styleOverrides: {
            "@global": {
              "*, *::before, *::after": {
                transition: "none !important",
                animation: "none !important",
              },
            },
          },
        },
      },
    }),
  } as any);

  return (
    <StyledEngineProvider injectFirst>
      <ThemeProvider theme={materialTheme}>
        <CssBaseline />
        {children}
      </ThemeProvider>
    </StyledEngineProvider>
  );
};

export default Theme;
