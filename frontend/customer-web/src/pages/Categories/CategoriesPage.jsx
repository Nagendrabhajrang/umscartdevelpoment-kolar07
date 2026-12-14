import { useState } from "react";
import { Link } from "react-router-dom";
import { useFetch } from "../../hooks";
import { catalogService } from "../../services/catalogService";
import Skeleton from "../../components/common/Skeleton";
import ErrorState from "../../components/common/ErrorState";
import "./categories-design.css";

function CategoryImage({ image, name }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="category-circle__image" aria-hidden="true">
      {image && !failed ? (
        <img src={image} alt="" loading="lazy" onError={() => setFailed(true)} />
      ) : (
        <span className="category-circle__fallback">{name?.trim()?.charAt(0)?.toUpperCase() || "•"}</span>
      )}
    </span>
  );
}

/** Browse store categories; each circle opens its matching products. */
export default function CategoriesPage() {
  const { data, loading, error, reload } = useFetch(() => catalogService.getCategoryTree(), []);
  const categories = data ?? [];

  return (
    <div className="category-page">
      <div className="container-page">
        <header className="category-page__header">
          <span className="category-page__eyebrow">FIND YOUR EVERYDAY FAVOURITES</span>
          <h1>Shop by <span>category.</span></h1>
          <p>Everything you need, beautifully organised.</p>
        </header>

        {error ? (
          <ErrorState error={error} onRetry={reload} />
        ) : loading ? (
          <div className="category-grid" aria-label="Loading categories" aria-busy="true">
            {Array.from({ length: 8 }).map((_, i) => (
              <div key={i} className="category-grid__skeleton">
                <Skeleton className="h-28 w-28 rounded-full" />
                <Skeleton className="h-3 w-24 rounded-full" />
              </div>
            ))}
          </div>
        ) : categories.length === 0 ? (
          <p className="category-page__empty">No categories available just yet. Please check back soon.</p>
        ) : (
          <div className="category-grid">
            {categories.map((c) => (
              <article key={c.id} className="category-circle">
                <Link to={`/products?category=${c.id}`} className="category-circle__link">
                  <span className="category-circle__ring">
                    <CategoryImage key={c.image || "fallback"} image={c.image} name={c.name} />
                  </span>
                  <span className="category-circle__name">{c.name}</span>
                  <span className="category-circle__cta">Explore <span aria-hidden="true">↗</span></span>
                </Link>
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
