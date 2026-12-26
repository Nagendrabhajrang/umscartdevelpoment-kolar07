import { useCallback, useEffect, useRef, useState } from "react";
import "./HorizontalScrollRail.css";

/**
 * A single-row, touch-friendly horizontal rail with explicit arrow controls.
 * Native overflow scrolling provides touch swiping; the arrows also make the
 * available direction obvious on desktop and for keyboard users.
 */
export default function HorizontalScrollRail({
  children,
  className = "",
  trackClassName = "",
  label = "items",
}) {
  const railRef = useRef(null);
  const [edges, setEdges] = useState({ left: false, right: false });

  const updateEdges = useCallback(() => {
    const element = railRef.current;
    if (!element) return;
    const maximum = Math.max(0, element.scrollWidth - element.clientWidth);
    setEdges({
      left: element.scrollLeft > 2,
      right: element.scrollLeft < maximum - 2,
    });
  }, []);

  useEffect(() => {
    updateEdges();
  }, [children, updateEdges]);

  useEffect(() => {
    const element = railRef.current;
    if (!element) return undefined;
    const observer = typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(updateEdges)
      : null;
    observer?.observe(element);
    window.addEventListener("resize", updateEdges);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", updateEdges);
    };
  }, [updateEdges]);

  const scroll = (direction) => {
    const element = railRef.current;
    if (!element) return;
    const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    element.scrollBy({
      left: direction * Math.max(180, element.clientWidth * 0.8),
      behavior: reducedMotion ? "auto" : "smooth",
    });
  };

  const onKeyDown = (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    scroll(event.key === "ArrowLeft" ? -1 : 1);
  };

  return (
    <div className={`horizontal-scroll-rail ${className}`.trim()}>
      <button
        type="button"
        className="horizontal-scroll-rail__arrow horizontal-scroll-rail__arrow--left"
        onClick={() => scroll(-1)}
        disabled={!edges.left}
        aria-label={`Scroll ${label} left`}
      >
        <span aria-hidden="true">‹</span>
      </button>
      <div
        ref={railRef}
        className={`horizontal-scroll-rail__track ${trackClassName}`.trim()}
        role="group"
        aria-label={label}
        tabIndex={0}
        onScroll={updateEdges}
        onKeyDown={onKeyDown}
      >
        {children}
      </div>
      <button
        type="button"
        className="horizontal-scroll-rail__arrow horizontal-scroll-rail__arrow--right"
        onClick={() => scroll(1)}
        disabled={!edges.right}
        aria-label={`Scroll ${label} right`}
      >
        <span aria-hidden="true">›</span>
      </button>
    </div>
  );
}
