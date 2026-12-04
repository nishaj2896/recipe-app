import { useState } from "react";

import { DishArt } from "./IngredientArt";

interface Props {
  recipeId: string;
  /** The 800 px file, for browsers that ignore srcset. */
  url: string;
  alt: string;
  /** Every width the photo exists in, smallest first (ADR-0021 rule 6). */
  sizes: readonly { width: number; url: string }[];
  /** How wide the photo is drawn, in CSS px, so the browser picks a file. */
  displayWidth: number;
  className: string | undefined;
  /** The drawn bowl's size, if the file doesn't load. */
  artSize: number;
}

/** The dish's photo; the drawn bowl stands in if the file doesn't load. */
export function DishPhoto({
  recipeId,
  url,
  alt,
  sizes,
  displayWidth,
  className,
  artSize,
}: Props) {
  const [failed, setFailed] = useState(false);
  if (failed) return <DishArt recipeId={recipeId} size={artSize} />;
  return (
    <img
      className={className}
      src={url}
      srcSet={srcSet(sizes)}
      sizes={`${displayWidth}px`}
      alt={alt}
      width={800}
      height={800}
      decoding="async"
      draggable={false}
      onError={() => {
        setFailed(true);
      }}
    />
  );
}

/** "a.webp 400w, b.webp 800w", or undefined when there is only one file. */
function srcSet(
  sizes: readonly { width: number; url: string }[],
): string | undefined {
  if (sizes.length < 2) return undefined;
  return sizes.map((size) => `${size.url} ${size.width}w`).join(", ");
}
