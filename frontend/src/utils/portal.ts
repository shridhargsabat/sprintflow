/**
 * Portal target that escapes the native-<dialog> top-layer trap.
 *
 * Native dialogs render in the top layer, above everything portaled to
 * document.body — including their own ::backdrop. A dropdown/calendar menu
 * portaled to body from INSIDE a dialog is therefore visible-but-unclickable
 * (pointer events hit the backdrop). Portaling into the nearest open dialog
 * instead keeps the menu above its backdrop; outside any dialog this falls
 * back to document.body. `position: fixed` menus are unaffected: a dialog
 * creates no containing block, so viewport coordinates still apply.
 */
export function dialogAwarePortalTarget(anchor: HTMLElement | null): HTMLElement {
  return anchor?.closest('dialog') ?? document.body;
}
