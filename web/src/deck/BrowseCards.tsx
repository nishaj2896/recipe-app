import {
  animate,
  m,
  type MotionValue,
  type PanInfo,
  useMotionValue,
  useTransform,
} from "motion/react";
import { type ReactNode, type Ref, useImperativeHandle, useRef, useState } from "react";

import { haptic } from "../motion/haptics";
import { usePrefersReducedMotion } from "../motion/reducedMotion";
import styles from "./BrowseCards.module.css";
import { dealPose, edgeResist } from "./browse";
import { type Direction, swipeOutcome } from "./swipe";

export interface BrowseCardsHandle {
  /** Slides to the next ("left") or previous ("right") place, as the buttons and keys do. */
  step: (direction: Direction) => void;
  /** Jumps straight to a place, as "Back to No. 01" does. */
  jump: (index: number) => void;
}

interface Props {
  ref?: Ref<BrowseCardsHandle>;
  /** The place on screen: 0 is the first recipe. DeckScreen owns it. */
  index: number;
  /** The last place a swipe can reach: the one after the last loaded recipe. */
  last: number;
  /** The deck moves to a place; called as the slide starts, so keys and buttons answer at once. */
  onIndex: (index: number) => void;
  /** A tap, not a drag, on the recipe on screen: opens it. */
  onOpen: () => void;
  /** What sits at a place; `current` is the one on screen. */
  renderItem: (index: number, current: boolean) => ReactNode;
}

const SLIDE = { type: "spring", stiffness: 320, damping: 36, restDelta: 0.001 } as const;
/** Above any place number, so lower places draw on top. */
const STACK_TOP = 100000;
/** Places drawn either side of the one on screen. */
const AROUND = 2;
/** How far a drag against an edge goes before the phone taps once. */
const EDGE_BUMP = 28;

/**
 * The deck as a strip of recipes side by side (ADR-0006 rule 11): swipe left
 * for the next, right to go back. A swipe never saves or hides a recipe, so
 * none is lost. Each place's position comes only from `pos`, a motion value
 * counted in places, never from React state, so a slide hands over to the
 * next recipe without a remount or a jump. Back from the first recipe the
 * deck gives a little and springs back. Only transform and opacity animate.
 * A new deal is a new strip: DeckScreen keys it by the deal.
 */
export function BrowseCards({ ref, index, last, onIndex, onOpen, renderItem }: Props) {
  const strip = useRef<HTMLDivElement>(null);
  const reduceMotion = usePrefersReducedMotion();
  // The place on screen, fractional mid-slide, and the place a drag or slide
  // started from (the one that shrinks as it leaves).
  const pos = useMotionValue(index);
  const from = useMotionValue(index);
  const slide = useRef<{ stop: () => void } | null>(null);
  const dragged = useRef(false);
  // How far from its place the deck was when a drag caught it, in places.
  const grab = useRef(0);
  const bumped = useRef(false);
  const [edge, setEdge] = useState<"first" | null>(null);

  const width = () => strip.current?.offsetWidth ?? 360;

  function settle(target: number, velocity = 0) {
    slide.current?.stop();
    const start = from.get();
    if (target !== start) {
      haptic.land();
      onIndex(target);
    }
    if (reduceMotion) {
      pos.set(target);
      from.set(target);
      slide.current = null;
      return;
    }
    const animation = animate(pos, target, { ...SLIDE, velocity });
    slide.current = animation;
    void animation.then(() => {
      if (slide.current === animation) slide.current = null;
      from.set(target);
    });
  }

  useImperativeHandle(ref, () => ({
    step: (direction) => {
      // Count from the recipe already chosen, not from where a slide still
      // is: a second tap mid-slide must not skip or repeat a card.
      const target = index + (direction === "left" ? 1 : -1);
      if (target < 0 || target > last) return;
      from.set(index);
      settle(target);
    },
    jump: (to) => {
      slide.current?.stop();
      slide.current = null;
      pos.set(to);
      from.set(to);
      onIndex(to);
    },
  }));

  function onPanStart() {
    dragged.current = true;
    bumped.current = false;
    slide.current?.stop();
    slide.current = null;
    // A drag that catches a slide mid-way counts from the recipe it was
    // going to, and picks the cards up where they are, without a jump.
    from.set(index);
    grab.current = pos.get() - index;
  }

  function onPan(_event: PointerEvent, info: PanInfo) {
    const start = from.get();
    const dx = edgeResist(info.offset.x, start > 0, start < last);
    pos.set(start + grab.current - dx / width());
    const atFirst = info.offset.x > EDGE_BUMP && start === 0;
    if (atFirst && !bumped.current) {
      bumped.current = true;
      haptic.tap();
    }
    setEdge(info.offset.x > 4 && start === 0 ? "first" : null);
  }

  function onPanEnd(_event: PointerEvent, info: PanInfo) {
    setEdge(null);
    const start = from.get();
    const direction = swipeOutcome(info.offset.x, info.velocity.x, width());
    const step = direction === "left" ? 1 : direction === "right" ? -1 : 0;
    const target = Math.min(Math.max(start + step, 0), last);
    // The motion value is in places, the finger's speed in pixels.
    settle(target, -info.velocity.x / width());
    // The click that follows a drag isn't a tap.
    setTimeout(() => {
      dragged.current = false;
    }, 0);
  }

  const places: number[] = [];
  for (let i = Math.max(0, index - AROUND); i <= Math.min(last, index + AROUND); i++) {
    places.push(i);
  }
  return (
    <m.div
      ref={strip}
      className={styles.strip}
      onPanStart={onPanStart}
      onPan={onPan}
      onPanEnd={onPanEnd}
      onPointerDown={() => {
        dragged.current = false;
      }}
      onClick={(event) => {
        // Only a tap on the recipe itself; its buttons and links handle their own.
        if (dragged.current) return;
        if ((event.target as HTMLElement).closest("a, button")) return;
        onOpen();
      }}
    >
      {places.map((place) => (
        <Place key={place} place={place} current={place === index} pos={pos}>
          {renderItem(place, place === index)}
        </Place>
      ))}
      <p
        className={styles.edgeHint}
        data-shown={edge === "first" || undefined}
        aria-hidden="true"
      >
        This is the first recipe
      </p>
    </m.div>
  );
}

/**
 * One place in the deck, `place - pos` cards from the one on screen, posed
 * by the "Deal" transition (ADR-0006 rule 11): dealt off to the left once
 * passed, waiting underneath, smaller and dimmer, while ahead. Lower places
 * stack on top. Only the one on screen takes taps and is read by screen
 * readers.
 */
function Place({
  place,
  current,
  pos,
  children,
}: {
  place: number;
  current: boolean;
  pos: MotionValue<number>;
  children: ReactNode;
}) {
  // Past the first recipe (pos < 0) the card gives a little to the right,
  // rather than being posed as if it were waiting underneath.
  const pose = useTransform(pos, (p) => ({
    ...dealPose(place - Math.max(0, p)),
    give: -Math.min(0, p),
  }));
  const x = useTransform(pose, (d) => `${String((d.x + d.give) * 100)}%`);
  const rotate = useTransform(pose, (d) => d.rotate);
  const scale = useTransform(pose, (d) => d.scale);
  const dim = useTransform(pose, (d) => d.dim);
  // A card being dealt lifts off the deck: a deeper shadow, drawn once on
  // its own layer and faded in, so only opacity animates.
  const lifted = useTransform(pose, (d) => (d.x < 0 ? d.lifted : 0));
  return (
    <m.div
      className={styles.place}
      style={{ x, rotate, scale, zIndex: STACK_TOP - place }}
      aria-hidden={current ? undefined : true}
      inert={!current}
    >
      <m.span className={styles.lift} style={{ opacity: lifted }} aria-hidden="true" />
      <div className={styles.face}>
        {children}
        <m.span className={styles.dim} style={{ opacity: dim }} aria-hidden="true" />
      </div>
    </m.div>
  );
}
