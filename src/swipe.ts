/**
 * Pointer-driven swipe handling for the card.
 *
 * Deliberately small: the card follows your finger, and past a threshold it
 * flies off and commits. Below the threshold it springs back, so a hesitant
 * drag is never mistaken for an answer.
 */

export type SwipeDirection = "left" | "right" | "up";

interface SwipeOptions {
  onSwipe: (dir: SwipeDirection) => void;
  onTap: () => void;
  /** Which directions are live. Up stays disabled until Easy is wired up. */
  enabled: () => SwipeDirection[];
}

const COMMIT_PX = 90;
const TAP_SLOP_PX = 10;

export function attachSwipe(el: HTMLElement, opts: SwipeOptions): () => void {
  let startX = 0;
  let startY = 0;
  let dx = 0;
  let dy = 0;
  let dragging = false;
  let pointerId: number | null = null;

  const down = (e: PointerEvent) => {
    if (pointerId !== null) return;
    pointerId = e.pointerId;
    dragging = true;
    startX = e.clientX;
    startY = e.clientY;
    dx = dy = 0;
    el.setPointerCapture(e.pointerId);
    el.classList.add("dragging");
  };

  const move = (e: PointerEvent) => {
    if (!dragging || e.pointerId !== pointerId) return;
    dx = e.clientX - startX;
    dy = e.clientY - startY;
    const allowed = opts.enabled();
    // Don't let the card follow a gesture that cannot commit.
    if (dx < 0 && !allowed.includes("left")) dx = 0;
    if (dx > 0 && !allowed.includes("right")) dx = 0;
    const lift = allowed.includes("up") && dy < 0 ? dy : 0;
    el.style.transform =
      `translate(${dx}px, ${lift}px) rotate(${dx / 22}deg)`;
    el.dataset.hint = dx < -COMMIT_PX / 2 ? "again" : dx > COMMIT_PX / 2 ? "good" : "";
  };

  const finish = (e: PointerEvent) => {
    if (!dragging || e.pointerId !== pointerId) return;
    dragging = false;
    pointerId = null;
    el.classList.remove("dragging");
    el.releasePointerCapture(e.pointerId);

    const allowed = opts.enabled();
    const travelled = Math.hypot(dx, dy);
    let committed: SwipeDirection | null = null;

    if (dy < -COMMIT_PX && Math.abs(dy) > Math.abs(dx) && allowed.includes("up")) {
      committed = "up";
    } else if (dx <= -COMMIT_PX && allowed.includes("left")) {
      committed = "left";
    } else if (dx >= COMMIT_PX && allowed.includes("right")) {
      committed = "right";
    }

    el.dataset.hint = "";

    if (committed) {
      const flyX = committed === "left" ? -600 : committed === "right" ? 600 : 0;
      const flyY = committed === "up" ? -700 : 0;
      el.style.transition = "transform .22s ease-out, opacity .22s ease-out";
      el.style.transform = `translate(${flyX}px, ${flyY}px) rotate(${flyX / 22}deg)`;
      el.style.opacity = "0";
      window.setTimeout(() => {
        el.style.transition = "";
        el.style.transform = "";
        el.style.opacity = "";
        opts.onSwipe(committed as SwipeDirection);
      }, 200);
      return;
    }

    // Spring back, and treat a gesture that barely moved as a tap.
    el.style.transition = "transform .18s ease-out";
    el.style.transform = "";
    window.setTimeout(() => (el.style.transition = ""), 180);
    if (travelled < TAP_SLOP_PX) opts.onTap();
  };

  el.addEventListener("pointerdown", down);
  el.addEventListener("pointermove", move);
  el.addEventListener("pointerup", finish);
  el.addEventListener("pointercancel", finish);

  return () => {
    el.removeEventListener("pointerdown", down);
    el.removeEventListener("pointermove", move);
    el.removeEventListener("pointerup", finish);
    el.removeEventListener("pointercancel", finish);
  };
}
