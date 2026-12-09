import { useMemo } from "react";

const AVATAR_PALETTES = [
  ["#16a34a", "#15803d"], // emerald / brand green
  ["#0284c7", "#0369a1"], // sky blue
  ["#7c3aed", "#6d28d9"], // violet
  ["#ea580c", "#c2410c"], // warm orange
  ["#0d9488", "#0f766e"], // teal
  ["#db2777", "#be185d"], // pink
  ["#4f46e5", "#4338ca"], // indigo
];

const pngCache = new Map();

function pickPalette(seed = "") {
  let hash = 0;
  const str = String(seed || "U");
  for (let i = 0; i < str.length; i += 1) {
    hash = (hash * 31 + str.charCodeAt(i)) >>> 0;
  }
  return AVATAR_PALETTES[hash % AVATAR_PALETTES.length];
}

export function extractFirstLetter(name = "", email = "") {
  const candidate = String(name || email || "U").trim();
  const match = candidate.match(/[A-Za-z0-9]/);
  return (match ? match[0] : "U").toUpperCase();
}

/**
 * Generate and cache a crisp 2x Retina PNG data URI displaying the person's
 * first letter over a deterministic gradient background.
 */
export function getLetterAvatarPng(letter = "U", seed = "", pixelSize = 128) {
  const char = String(letter || "U").charAt(0).toUpperCase() || "U";
  const [startColor, endColor] = pickPalette(seed || char);
  const key = `${char}:${startColor}:${pixelSize}`;

  if (pngCache.has(key)) {
    return pngCache.get(key);
  }

  if (typeof document === "undefined") {
    return "";
  }

  try {
    const canvas = document.createElement("canvas");
    canvas.width = pixelSize;
    canvas.height = pixelSize;
    const ctx = canvas.getContext("2d");
    if (!ctx) return "";

    const grad = ctx.createLinearGradient(0, 0, pixelSize, pixelSize);
    grad.addColorStop(0, startColor);
    grad.addColorStop(1, endColor);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, pixelSize, pixelSize);

    // Subtle top highlight for a clean avatar badge look
    const shine = ctx.createRadialGradient(
      pixelSize * 0.3,
      pixelSize * 0.25,
      pixelSize * 0.05,
      pixelSize * 0.5,
      pixelSize * 0.5,
      pixelSize * 0.75,
    );
    shine.addColorStop(0, "rgba(255,255,255,0.18)");
    shine.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = shine;
    ctx.fillRect(0, 0, pixelSize, pixelSize);

    ctx.fillStyle = "#ffffff";
    ctx.font = `700 ${Math.round(pixelSize * 0.48)}px ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(char, pixelSize / 2, pixelSize * 0.53);

    const url = canvas.toDataURL("image/png");
    pngCache.set(key, url);
    return url;
  } catch {
    return "";
  }
}

/**
 * Renders the person's avatar as a real PNG `<img>` showing their first letter
 * (or custom `src` image if provided).
 */
export default function LetterAvatar({
  name = "",
  email = "",
  src = "",
  size = 32,
  rounded = "rounded-full",
  className = "",
}) {
  const letter = extractFirstLetter(name, email);
  const seed = String(email || name || letter).toLowerCase();

  const pngSrc = useMemo(() => {
    if (src) return src;
    return getLetterAvatarPng(letter, seed, Math.max(128, size * 3));
  }, [src, letter, seed, size]);

  const altText = name ? `${name} avatar` : `${letter} avatar`;

  if (!pngSrc) {
    return (
      <span
        style={{ width: size, height: size }}
        className={`inline-grid shrink-0 place-items-center bg-brand-600 font-bold text-white ${rounded} ${className}`}
      >
        {letter}
      </span>
    );
  }

  return (
    <img
      src={pngSrc}
      alt={altText}
      width={size}
      height={size}
      style={{ width: size, height: size }}
      className={`shrink-0 object-cover select-none shadow-sm ${rounded} ${className}`}
    />
  );
}
