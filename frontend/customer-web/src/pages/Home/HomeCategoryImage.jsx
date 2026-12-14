import { useState } from "react";

// Broken or missing files get a readable fallback instead of a broken-image icon.
export default function HomeCategoryImage({ image, name }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="home-round-category__image" aria-hidden="true">
      {image && !failed ? (
        <img src={image} alt="" loading="lazy" onError={() => setFailed(true)} />
      ) : (
        <span>{name?.trim()?.charAt(0)?.toUpperCase() || "•"}</span>
      )}
    </span>
  );
}
