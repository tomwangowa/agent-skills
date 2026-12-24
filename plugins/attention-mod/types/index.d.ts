/** The view a reload puts back. Written by register.js, checked by ui-state.js. */
export type PanelView = { parked: boolean; closed: boolean; collapsed: boolean; page: number }

declare module 'claude-code' {
  interface PluginState {
    'attention-mod': { ui: PanelView }
  }
}
