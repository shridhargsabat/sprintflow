import {
  defineTheme,
  defineSyntaxTheme,
  type TokenValue,
} from '@astryxdesign/core/theme';
import {neutralIconRegistry} from './icons';
import {neutralPaletteRefs} from './neutralPaletteRefs.generated';

const {blue, cyan, green, neutral, orange, pink, purple, red, teal, yellow} =
  neutralPaletteRefs;
const withAlpha = (color: string, alpha: string) => `${color}${alpha}`;

const neutralSyntax = defineSyntaxTheme({
  name: 'astryx-neutral',
  tokens: {
    keyword: [purple.light[30], purple.light[80]],
    string: [green.light[30], green.light[80]],
    comment: [neutral.light[35], neutral.dark[75]],
    number: [orange.light[30], orange.dark[80]],
    function: [blue.light[30], blue.dark[80]],
    type: [purple.light[30], purple.light[80]],
    variable: [neutral.light[5], neutral.dark[90]],
    operator: [neutral.light[35], neutral.dark[75]],
    constant: [orange.light[30], orange.dark[80]],
    tag: [red.light[30], red.dark[80]],
    attribute: [yellow.light[30], yellow.light[80]],
    property: [teal.light[30], teal.light[80]],
    punctuation: [neutral.light[35], neutral.dark[75]],
    background: [neutral.light[100], neutral.dark[5]],
  },
});

const neutralLocalTokens: Record<string, TokenValue> = {
  // Deprecated: kept with its released name, meaning, and value for Neutral
  // extensions (theme:neutral DEC-1); Neutral itself paints status through the
  // portable --color-* roles and no longer reads it.
  '--astryx-theme-neutral-color-status-fill-accent': ['#0074e2', '#6d9cfe'],
};

/** The color modes neutral draws: light and dark. */
export const colorModes = ['light', 'dark'] as const;

export const glassTheme = defineTheme({
  name: 'glass',
  localTokens: neutralLocalTokens,

  // Typography: Figtree across body, heading, and display sizes (display
  // size tokens inherit from heading.family). Monospace stays as the
  // platform default for code.
  // Scale: base=14, ratio=1.2. Bold weights on h3/h4 for subsection hierarchy.
  typography: {
    scale: {base: 14, ratio: 1.2},
    body: {
      family: 'Figtree',
      fallbacks:
        '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
    },
    heading: {
      family: 'Figtree',
      fallbacks:
        '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
      weights: {3: 'bold', 4: 'bold'},
    },
    code: {
      family: 'ui-monospace',
      fallbacks:
        '"SF Mono", Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
    },
  },

  // Touch + narrow (Mobile Type, Pin): floor base to the 16px floor and
  // re-derive the ratio so Display 1 keeps its desktop size:
  // ratio' = 1.2 * (14/16)^(1/6) ~= 1.1736. Body 14 -> 16px, display-1 stays 42px.
  adaptations: {
    rules: [
      {
        when: {pointer: 'coarse', width: {below: 'lg'}},
        value: {typography: {scale: {base: 16, ratio: 1.1736}}},
      },
    ],
  },

  // Motion: snappier than default to match shadcn/Tailwind conventions.
  // Produces: fast-min=95ms, fast=125ms, fast-max=165ms,
  //           medium-min=225ms, medium=300ms, medium-max=400ms.
  motion: {fast: 125, medium: 300, slow: 700, ratio: 0.75},

  syntax: neutralSyntax,

  tokens: {
    '--color-background-surface': [neutral.light[100], neutral.dark[15]],
    '--color-background-body': [neutral.light[95], neutral.dark[10]],
    '--color-background-card': [neutral.light[100], neutral.dark[10]],
    '--color-background-popover': [neutral.light[100], neutral.dark[10]],
    '--color-background-muted': [neutral.light[95], neutral.dark[10]],

    '--color-accent': ['#0a84ff', '#3b9dff'],
    '--color-accent-muted': [neutral.light[85], neutral.dark[30]],
    '--color-neutral': [
      withAlpha(neutral.light[0], '0F'),
      withAlpha(neutral.dark[100], '1A'),
    ],

    // Overlays (modal scrims, hover/pressed tints)
    '--color-overlay': [
      withAlpha(neutral.light[0], '80'),
      withAlpha(neutral.dark[0], 'CC'),
    ],
    '--color-overlay-hover': [
      withAlpha(neutral.light[0], '0D'),
      withAlpha(neutral.dark[100], '0D'),
    ],
    '--color-overlay-pressed': [
      withAlpha(neutral.light[0], '1A'),
      withAlpha(neutral.dark[100], '1A'),
    ],

    // Text
    '--color-text-primary': [neutral.light[0], neutral.dark[100]],
    '--color-text-secondary': [neutral.light[30], neutral.dark[65]],
    '--color-text-disabled': [neutral.light[60], neutral.dark[35]],
    '--color-text-accent': [neutral.light[10], neutral.dark[95]],
    '--color-on-dark': neutral.light[100],
    '--color-on-light': neutral.light[5],
    '--color-on-accent': [neutral.light[100], neutral.dark[5]],
    '--color-on-success': [neutral.light[100], neutral.dark[5]],
    '--color-on-error': [neutral.light[100], neutral.dark[5]],
    '--color-on-warning': neutral.light[5],

    '--color-info': ['#0074e2', '#6d9cfe'],
    '--color-info-muted': [blue.light[85], withAlpha(blue.dark[75], '3D')],
    '--color-on-info': [neutral.light[100], neutral.dark[5]],

    '--color-text-info': [blue.light[45], blue.dark[80]],
    '--color-text-success': [green.light[45], green.light[75]],
    '--color-text-warning': [yellow.light[45], yellow.light[80]],
    '--color-text-error': [red.light[45], red.dark[80]],

    '--color-on-info-muted': [blue.light[25], blue.dark[80]],
    '--color-on-success-muted': [green.light[25], green.light[75]],
    '--color-on-warning-muted': [yellow.light[25], yellow.light[80]],
    '--color-on-error-muted': [red.light[25], red.dark[80]],

    // Icon
    '--color-icon-accent': [neutral.light[10], neutral.dark[95]],
    '--color-icon-primary': [neutral.light[0], neutral.dark[100]],
    '--color-icon-secondary': [neutral.light[45], neutral.dark[65]],
    '--color-icon-disabled': [neutral.light[60], neutral.dark[35]],

    // Strong status fills (architecture:theme-tokens INV11): Neutral's
    // reviewed status-fill colours, with --color-on-<status> above.
    '--color-success': ['#198100', '#64af4c'],
    '--color-warning': '#ffce2f',
    '--color-error': ['#c9303a', '#ff705d'],
    '--color-success-muted': [green.dark[85], withAlpha(green.light[75], '3D')],
    '--color-error-muted': [red.light[85], withAlpha(red.dark[75], '3D')],
    '--color-warning-muted': [
      yellow.dark[90],
      withAlpha(yellow.light[75], '3D'),
    ],

    // Glass: translucent white rims (the inset highlight + blur do the work).
    '--color-border': [
      'rgba(255,255,255,0.78)',
      'rgba(255,255,255,0.20)',
    ],
    '--color-border-emphasized': [neutral.light[85], neutral.dark[35]],

    // Effects
    '--color-skeleton': [neutral.light[85], neutral.dark[35]],
    '--color-shadow': [
      withAlpha(neutral.light[0], '1A'),
      withAlpha(neutral.dark[0], '4D'),
    ],
    '--color-tint-hover': [neutral.light[0], neutral.dark[100]],

    '--color-background-red': [red.light[85], red.dark[25]],
    '--color-border-red': [red.light[80], red.light[65]],
    '--color-icon-red': [red.light[25], red.dark[75]],
    '--color-text-red': [red.light[25], red.dark[80]],

    '--color-background-orange': [orange.light[85], orange.dark[25]],
    '--color-border-orange': [orange.light[85], orange.dark[65]],
    '--color-icon-orange': [orange.light[25], orange.light[75]],
    '--color-text-orange': [orange.light[25], orange.dark[80]],

    '--color-background-yellow': [yellow.dark[90], yellow.dark[25]],
    '--color-border-yellow': [yellow.dark[80], yellow.light[65]],
    '--color-icon-yellow': [yellow.light[25], yellow.light[75]],
    '--color-text-yellow': [yellow.light[25], yellow.light[80]],

    '--color-background-green': [green.dark[85], green.dark[25]],
    '--color-border-green': [green.dark[80], green.light[65]],
    '--color-icon-green': [green.light[25], green.light[75]],
    '--color-text-green': [green.light[25], green.light[75]],

    '--color-background-teal': [teal.light[85], teal.dark[25]],
    '--color-border-teal': [teal.light[80], teal.dark[65]],
    '--color-icon-teal': [teal.light[25], teal.dark[75]],
    '--color-text-teal': [teal.light[25], teal.light[80]],

    '--color-background-cyan': [cyan.dark[85], cyan.dark[25]],
    '--color-border-cyan': [cyan.dark[80], cyan.dark[65]],
    '--color-icon-cyan': [cyan.light[25], cyan.dark[75]],
    '--color-text-cyan': [cyan.light[25], cyan.dark[80]],

    '--color-background-blue': [blue.light[85], blue.dark[25]],
    '--color-border-blue': [blue.light[80], blue.dark[65]],
    '--color-icon-blue': [blue.light[25], blue.dark[75]],
    '--color-text-blue': [blue.light[25], blue.dark[80]],

    '--color-background-purple': [purple.light[90], purple.dark[25]],
    '--color-border-purple': [purple.light[85], purple.light[70]],
    '--color-icon-purple': [purple.light[25], purple.light[75]],
    '--color-text-purple': [purple.light[25], purple.dark[80]],

    '--color-background-pink': [pink.light[85], pink.dark[25]],
    '--color-border-pink': [pink.light[85], pink.light[70]],
    '--color-icon-pink': [pink.light[25], pink.dark[75]],
    '--color-text-pink': [pink.light[25], pink.dark[80]],

    '--color-background-gray': [neutral.light[90], neutral.dark[20]],
    '--color-border-gray': [neutral.light[85], neutral.dark[15]],
    '--color-icon-gray': [neutral.light[30], neutral.dark[65]],
    '--color-text-gray': [neutral.light[10], neutral.dark[85]],

    // =========================================================================
    // Radius — slightly larger than default (kept as-is)
    // --radius-none and --radius-full are always fixed and must never be
    // scaled by a theme (see defineTheme's radius config docs) — 0 and
    // 9999px respectively, matching @astryxdesign/core's own defaults.
    // =========================================================================
    '--radius-none': '0px',
    '--radius-inner': '0.375rem',
    '--radius-element': '0.625rem',
    '--radius-container': '0.75rem',
    '--radius-page': '1.75rem',
    // Chat surfaces stay rounder than cards.
    '--radius-chat': '28px',
    '--radius-full': '9999px',

    // =========================================================================
    // Shadows
    //
    // Light mode: matches origin/main exactly (5%/10% low+med, 10%/15% high).
    // Subtle drops; light surfaces don't need rim highlights.
    //
    // Dark mode: deepened drops + an all-around 1px white inset that wraps
    // every edge ("Figma-style bezel"). The inset mimics ambient light
    // catching the surface's rim on every side, giving cards/popovers/modals
    // a substantial "lit from above" feel that drop shadows alone can't
    // achieve against a dark canvas.
    //   low  :  drops 25%/40% + 8%  white all-around inset
    //   med  :  drops 35%/50% + 12% white all-around inset
    //   high :  drops 50%/70% + 15% white all-around inset
    //
    // The inset layer uses light-dark(transparent, ...) so light mode is
    // unaffected — main's exact light values are preserved.
    // =========================================================================
    '--shadow-low':
      '0 2px 4px light-dark(oklch(0 0 0 / 5%), oklch(0 0 0 / 25%)), ' +
      '0 4px 8px light-dark(oklch(0 0 0 / 10%), oklch(0 0 0 / 40%)), ' +
      'inset 0 0 0 1px light-dark(transparent, oklch(1 0 0 / 8%))',
    '--shadow-med':
      '0 2px 4px light-dark(oklch(0 0 0 / 5%), oklch(0 0 0 / 35%)), ' +
      '0 4px 12px light-dark(oklch(0 0 0 / 10%), oklch(0 0 0 / 50%)), ' +
      'inset 0 0 0 1px light-dark(transparent, oklch(1 0 0 / 12%))',
    '--shadow-high':
      '0 4px 6px light-dark(oklch(0 0 0 / 10%), oklch(0 0 0 / 50%)), ' +
      '0 12px 24px light-dark(oklch(0 0 0 / 15%), oklch(0 0 0 / 70%)), ' +
      'inset 0 0 0 1px light-dark(transparent, oklch(1 0 0 / 15%))',
    '--shadow-inset-hover': `inset 0px 0px 0px 2px ${withAlpha(blue.light[50], '4D')}`,
    '--shadow-inset-selected': `inset 0px 0px 0px 2px ${withAlpha(blue.light[50], '80')}`,
    '--shadow-inset-success': `inset 0px 0px 0px 2px ${withAlpha(green.light[45], '4D')}`,
    '--shadow-inset-warning': `inset 0px 0px 0px 2px ${withAlpha(yellow.light[85], '4D')}`,
    '--shadow-inset-error': `inset 0px 0px 0px 2px ${withAlpha(red.light[55], '4D')}`,
  },

  components: {
    // In dark mode, secondary text falls under 4.5:1 on the selected fill
    // and under its hover. Selected rows use the next stop that clears both.
    item: {
      selected: {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[80]})`,
      },
    },
    'tree-list-item': {
      selected: {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[80]})`,
      },
    },
    // A dropzone's hint sits on the same fill while a file is dragged over.
    // That state has no target, so the dropzone takes the lift at rest too.
    'file-input': {
      'mode:dropzone': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[80]})`,
      },
    },
    // A numbered citation is a pill on the same fill.
    citation: {
      'variant:number': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[80]})`,
      },
    },

    // GLASS buttons: primary = iOS blue gradient pill, destructive = rose
    // gradient pill, secondary = frosted glass pill, ghost = blue text.
    button: {
      base: {
        borderRadius: '9999px',
      },
      'variant:primary': {
        background: 'linear-gradient(to bottom, #0a84ff, #0066dc)',
        color: '#ffffff',
        boxShadow:
          '0 10px 28px -8px rgba(10,132,255,0.6), inset 0 1px 1px rgba(255,255,255,0.45)',
      },
      'variant:destructive': {
        background: 'linear-gradient(to bottom, #f43f5e, #e11d48)',
        color: '#ffffff',
        boxShadow:
          '0 10px 28px -8px rgba(244,63,94,0.5), inset 0 1px 1px rgba(255,255,255,0.4)',
      },
      'variant:secondary': {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.62), rgba(255,255,255,0.10))',
        backdropFilter: 'blur(24px) saturate(1.5)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.85), rgba(255,255,255,0.20))',
        color: 'light-dark(#334155, #e2e8f0)',
        boxShadow:
          'light-dark(inset 0 1px 0 rgba(255,255,255,0.95), inset 0 1px 0 rgba(255,255,255,0.30)), light-dark(0 6px 20px rgba(15,23,42,0.06), transparent)',
      },
      'variant:ghost': {
        backgroundColor: 'transparent',
        color: 'light-dark(#2563eb, #93c5fd)',
      },
    },

    // GLASS badges: frosted neutral pill (sprint/points/tags); semantic color
    // variants keep the ejected theme tints (dual-mode by design).
    badge: {
      'variant:neutral': {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.62), rgba(255,255,255,0.10))',
        color: 'light-dark(#334155, #e2e8f0)',
        backdropFilter: 'blur(20px) saturate(1.5)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.85), rgba(255,255,255,0.20))',
        boxShadow:
          'light-dark(inset 0 1px 0 rgba(255,255,255,0.95), inset 0 1px 0 rgba(255,255,255,0.30))',
      },

      'variant:red': {
        backgroundColor: 'var(--color-background-red)',
        color: 'var(--color-text-red)',
      },
      'variant:orange': {
        backgroundColor: 'var(--color-background-orange)',
        color: 'var(--color-text-orange)',
      },
      'variant:yellow': {
        backgroundColor: 'var(--color-background-yellow)',
        color: 'var(--color-text-yellow)',
      },
      'variant:green': {
        backgroundColor: 'var(--color-background-green)',
        color: 'var(--color-text-green)',
      },
      'variant:teal': {
        backgroundColor: 'var(--color-background-teal)',
        color: 'var(--color-text-teal)',
      },
      'variant:cyan': {
        backgroundColor: 'var(--color-background-cyan)',
        color: 'var(--color-text-cyan)',
      },
      'variant:blue': {
        backgroundColor: 'var(--color-background-blue)',
        color: 'var(--color-text-blue)',
      },
      'variant:purple': {
        backgroundColor: 'var(--color-background-purple)',
        color: 'var(--color-text-purple)',
      },
      'variant:pink': {
        backgroundColor: 'var(--color-background-pink)',
        color: 'var(--color-text-pink)',
      },
      'variant:gray': {
        backgroundColor: 'var(--color-background-gray)',
        color: 'var(--color-text-gray)',
      },
    },

    // GLASS priority track: tinted pill track, frosted selected pill.
    'segmented-control': {
      base: {
        padding: 'var(--spacing-1)',
        backgroundColor:
          'light-dark(rgba(15,23,42,0.05), rgba(255,255,255,0.06))',
        border:
          '1px solid light-dark(rgba(255,255,255,0.55), rgba(255,255,255,0.10))',
        borderRadius: '9999px',
      },
    },
    'segmented-control-item': {
      base: {
        color: 'light-dark(#475569, #cbd5e1)',
        borderRadius: '9999px',
      },
      'size:sm': {
        height: 'calc(var(--size-element-sm) - 8px)',
      },
      'size:md': {
        height: 'calc(var(--size-element-md) - 8px)',
      },
      'size:lg': {
        height: 'calc(var(--size-element-lg) - 8px)',
      },
      selected: {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.9), rgba(255,255,255,0.2))',
        color: 'light-dark(#2563eb, #ffffff)',
        fontWeight: '600',
        boxShadow: '0 1px 2px rgba(0,0,0,0.1)',
      },
    },

    switch: {
      base: {
        '--color-background-gray': 'var(--color-border-emphasized)',
      },
    },

    'progress-bar': {
      base: {
        '--color-background-muted': 'var(--color-border-emphasized)',
      },
    },

    // Secondary text (stop 65) reads under 3:1 on the dark track, so a neutral
    // or disabled fill takes stop 75 there.
    'progress-bar-fill': {
      'variant:neutral': {
        backgroundColor: `light-dark(var(--color-text-secondary), ${neutral.dark[75]})`,
      },
      'variant:disabled': {
        backgroundColor: `light-dark(var(--color-text-secondary), ${neutral.dark[75]})`,
      },
    },

    // Secondary text on a coloured card steps to the nearest neutral stop
    // that reads at 4.5:1 on that fill, and under a hover, in dark mode.
    // GLASS base: frosted panel (login card).
    card: {
      base: {
        padding: 'var(--spacing-3)',
        backgroundColor:
          'light-dark(rgba(255,255,255,0.5), rgba(255,255,255,0.09))',
        backdropFilter: 'blur(40px) saturate(1.6)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.78), rgba(255,255,255,0.20))',
        borderRadius: '32px',
        boxShadow:
          'light-dark(inset 0 1.5px 1px rgba(255,255,255,0.95), inset 0 1px 1px rgba(255,255,255,0.35)), light-dark(0 12px 36px rgba(15,23,42,0.08), 0 16px 40px rgba(0,0,0,0.45))',
      },
      'variant:blue': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:cyan': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:green': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:orange': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:pink': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:purple': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:red': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:teal': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
      'variant:yellow': {
        '--color-text-secondary': `light-dark(${neutral.light[30]}, ${neutral.dark[75]})`,
      },
    },

    // GLASS dialog: frosted panel, 24px radius (confirm dialogs).
    dialog: {
      base: {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.5), rgba(255,255,255,0.09))',
        backdropFilter: 'blur(40px) saturate(1.6)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.78), rgba(255,255,255,0.20))',
        borderRadius: '24px',
        boxShadow:
          'light-dark(inset 0 1.5px 1px rgba(255,255,255,0.95), inset 0 1px 1px rgba(255,255,255,0.35)), light-dark(0 12px 36px rgba(15,23,42,0.08), 0 16px 40px rgba(0,0,0,0.45))',
      },
    },

    // GLASS inputs: sm = frosted search pill, md/lg = rounded login field.
    'text-input': {
      base: {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.7), rgba(255,255,255,0.10))',
        border:
          '1px solid light-dark(rgba(255,255,255,0.80), rgba(255,255,255,0.15))',
      },
      'size:sm': {
        borderRadius: '9999px',
        backgroundColor:
          'light-dark(rgba(255,255,255,0.62), rgba(255,255,255,0.10))',
        backdropFilter: 'blur(24px) saturate(1.5)',
      },
      'size:md': {
        // GLASS modal fields: inset glass (TaskModal title/tags inputs).
        borderRadius: '16px',
        backgroundColor: 'light-dark(rgba(15,23,42,0.05), rgba(0,0,0,0.25))',
        backdropFilter: 'blur(24px)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.60), rgba(255,255,255,0.14))',
        boxShadow:
          'light-dark(inset 0 2px 8px rgba(15,23,42,0.10), inset 0 2px 8px rgba(0,0,0,0.4)), light-dark(inset 0 -1px 0 rgba(255,255,255,0.55), transparent)',
      },
      'size:lg': {
        borderRadius: '16px',
      },
    },

    // GLASS textarea: inset glass (TaskModal description).
    'text-area': {
      base: {
        backgroundColor: 'light-dark(rgba(15,23,42,0.05), rgba(0,0,0,0.25))',
        backdropFilter: 'blur(24px)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.60), rgba(255,255,255,0.14))',
        borderRadius: '16px',
        boxShadow:
          'light-dark(inset 0 2px 8px rgba(15,23,42,0.10), inset 0 2px 8px rgba(0,0,0,0.4)), light-dark(inset 0 -1px 0 rgba(255,255,255,0.55), transparent)',
      },
    },

    // GLASS selector triggers: frosted pills (secondary variant everywhere).
    selector: {
      'variant:secondary': {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.62), rgba(255,255,255,0.10))',
        backdropFilter: 'blur(24px) saturate(1.5)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.85), rgba(255,255,255,0.20))',
        borderRadius: '9999px',
        color: 'light-dark(#334155, #e2e8f0)',
        boxShadow:
          'light-dark(inset 0 1px 0 rgba(255,255,255,0.95), inset 0 1px 0 rgba(255,255,255,0.30)), light-dark(0 6px 20px rgba(15,23,42,0.06), transparent)',
      },
      // GLASS modal fields: inset glass (TaskModal pickers).
      'variant:input': {
        backgroundColor: 'light-dark(rgba(15,23,42,0.05), rgba(0,0,0,0.25))',
        backdropFilter: 'blur(24px)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.60), rgba(255,255,255,0.14))',
        borderRadius: '16px',
        boxShadow:
          'light-dark(inset 0 2px 8px rgba(15,23,42,0.10), inset 0 2px 8px rgba(0,0,0,0.4)), light-dark(inset 0 -1px 0 rgba(255,255,255,0.55), transparent)',
      },
    },
    'multi-selector': {
      'variant:secondary': {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.62), rgba(255,255,255,0.10))',
        backdropFilter: 'blur(24px) saturate(1.5)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.85), rgba(255,255,255,0.20))',
        borderRadius: '9999px',
        color: 'light-dark(#334155, #e2e8f0)',
        boxShadow:
          'light-dark(inset 0 1px 0 rgba(255,255,255,0.95), inset 0 1px 0 rgba(255,255,255,0.30)), light-dark(0 6px 20px rgba(15,23,42,0.06), transparent)',
      },
      // GLASS modal fields: inset glass (TaskModal multi pickers).
      'variant:input': {
        backgroundColor: 'light-dark(rgba(15,23,42,0.05), rgba(0,0,0,0.25))',
        backdropFilter: 'blur(24px)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.60), rgba(255,255,255,0.14))',
        borderRadius: '16px',
        boxShadow:
          'light-dark(inset 0 2px 8px rgba(15,23,42,0.10), inset 0 2px 8px rgba(0,0,0,0.4)), light-dark(inset 0 -1px 0 rgba(255,255,255,0.55), transparent)',
      },
    },

    // GLASS popups: frosted panels; options highlight blue/15.
    'selector-popup': {
      base: {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.5), rgba(255,255,255,0.09))',
        backdropFilter: 'blur(40px) saturate(1.6)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.78), rgba(255,255,255,0.20))',
        borderRadius: '16px',
        boxShadow:
          'light-dark(inset 0 1.5px 1px rgba(255,255,255,0.95), inset 0 1px 1px rgba(255,255,255,0.35)), light-dark(0 12px 36px rgba(15,23,42,0.08), 0 16px 40px rgba(0,0,0,0.45))',
      },
    },
    'multi-selector-popup': {
      base: {
        backgroundColor:
          'light-dark(rgba(255,255,255,0.5), rgba(255,255,255,0.09))',
        backdropFilter: 'blur(40px) saturate(1.6)',
        border:
          '1px solid light-dark(rgba(255,255,255,0.78), rgba(255,255,255,0.20))',
        borderRadius: '16px',
        boxShadow:
          'light-dark(inset 0 1.5px 1px rgba(255,255,255,0.95), inset 0 1px 1px rgba(255,255,255,0.35)), light-dark(0 12px 36px rgba(15,23,42,0.08), 0 16px 40px rgba(0,0,0,0.45))',
      },
    },
    'selector-search': {
      base: {
        backgroundColor: 'light-dark(rgba(15,23,42,0.05), rgba(0,0,0,0.25))',
        borderRadius: '12px',
      },
    },
    'multi-selector-search': {
      base: {
        backgroundColor: 'light-dark(rgba(15,23,42,0.05), rgba(0,0,0,0.25))',
        borderRadius: '12px',
      },
    },
    'selector-option-row': {
      base: {
        color: 'light-dark(#334155, #e2e8f0)',
        borderRadius: '12px',
      },
      highlighted: {
        backgroundColor:
          'light-dark(rgba(59,130,246,0.15), rgba(255,255,255,0.15))',
        color: 'light-dark(#0f172a, #ffffff)',
      },
    },
    'multi-selector-option': {
      base: {
        color: 'light-dark(#334155, #e2e8f0)',
        borderRadius: '12px',
      },
      highlighted: {
        backgroundColor:
          'light-dark(rgba(59,130,246,0.15), rgba(255,255,255,0.15))',
        color: 'light-dark(#0f172a, #ffffff)',
      },
    },

    // GLASS banners: tinted status fills (login reason/error).
    banner: {
      base: {
        borderRadius: '16px',
      },
      'status:warning': {
        backgroundColor: 'rgba(245,158,11,0.15)',
        border: '1px solid rgba(251,191,36,0.30)',
        color: 'light-dark(#92400e, #fde68a)',
      },
      'status:error': {
        backgroundColor: 'rgba(244,63,94,0.15)',
        border: '1px solid rgba(251,113,133,0.30)',
        color: 'light-dark(#be123c, #fecdd3)',
      },
    },

    section: {
      base: {
        padding: 'var(--spacing-3)',
      },
    },

    // Heading and text component overrides are auto-generated by typography.scale.
    // h3/h4 bold weights come from typography.heading.weights above.
  },

  icons: neutralIconRegistry,
});
