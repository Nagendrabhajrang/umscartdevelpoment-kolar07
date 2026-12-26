import { Link } from "react-router-dom";
import "./home-motion.css";
import "./home-categories.css";
import "./fresh-home.css";
import pantryHero from "./assets/pantry-hero.jpg";
import HomeCategoryImage from "./HomeCategoryImage";
import { useFetch } from "../../hooks";
import { bannerService } from "../../services/bannerService";
import { catalogService } from "../../services/catalogService";
import { useStore } from "../../context/StoreContext";
import ProductCarousel from "../../components/product/ProductCarousel";
import HorizontalScrollRail from "../../components/common/HorizontalScrollRail";
import HeroCarousel from "../../components/home/HeroCarousel";
import Skeleton, { SkeletonCard } from "../../components/common/Skeleton";

/**
 * Storefront home: hero carousel, category grid, then three product rails.
 *
 * Every section fetches independently so one slow or failing endpoint cannot
 * blank the page — a failed rail simply does not render.
 */
export default function HomePage() {
  const { dataVersion } = useStore();

  const banners = useFetch(() => bannerService.getLive(), [dataVersion]);
  const categories = useFetch(() => catalogService.getCategoryTree(), [dataVersion]);
  // All three selections are computed by the server using the full catalogue.
  const featured = useFetch(() => catalogService.getFeatured({ limit: 12 }), [dataVersion]);
  const newest = useFetch(() => catalogService.getNewArrivals({ limit: 12 }), [dataVersion]);
  const discounted = useFetch(() => catalogService.getBiggestSavings({ limit: 12 }), [dataVersion]);

  // Every live hero banner, in display order - the carousel cycles them all.
  const heroBanners = (banners.data || [])
    .filter((b) => b.placement === "hero")
    .sort((a, b) => (a.display_order ?? 0) - (b.display_order ?? 0));
  const topCategories = (categories.data ?? []).slice(0, 10);

  return (
    <div className="home-experience fresh-home pb-6">
      <section className="container-page fresh-home__hero-wrap" aria-labelledby="home-welcome-title">
        <div className="fresh-home__hero" style={{ "--fresh-hero-image": `url(${pantryHero})` }}>
          <div className="fresh-home__hero-copy">
            <span className="fresh-home__eyebrow"><span aria-hidden="true">✳</span> YOUR EVERYDAY GROCERY STORE</span>
            <h1 id="home-welcome-title">Everyday <em>groceries</em> made simple.</h1>
            <p>Shop rice, flour, oil, dry fruits and more, all in one place.</p>
            <div className="fresh-home__hero-actions">
              <Link className="fresh-home__primary" to="/products">Shop groceries <span aria-hidden="true">↗</span></Link>
              <Link className="fresh-home__secondary" to="/categories">Explore categories <span aria-hidden="true">→</span></Link>
            </div>
          </div>
        </div>
        <div className="fresh-home__benefits" aria-label="Shopping features">
          <span><span aria-hidden="true">✳</span> Everyday essentials</span>
          <span><span aria-hidden="true">◈</span> Easy online shopping</span>
          <span><span aria-hidden="true">♡</span> Local favourites</span>
        </div>
      </section>

      {/* Store-managed hero offers remain available whenever an admin publishes them. */}
      {heroBanners.length > 0 ? <HeroCarousel banners={heroBanners} loading={banners.loading} /> : null}

      {/* ---------------- Categories ---------------- */}
      <section className="container-page mt-8">
        <div className="mb-3 flex items-end justify-between gap-3">
          <div>
            <h2 className="section-title">Shop by category</h2>
            <p className="mt-0.5 text-xs text-slate-500">Everything the store stocks, grouped</p>
          </div>
          <Link to="/categories" className="link-quiet shrink-0">
            All categories →
          </Link>
        </div>

        {categories.loading ? (
          <div className="home-category-grid" aria-label="Loading categories" aria-busy="true">
            {Array.from({ length: 10 }).map((_, i) => (
              <div key={i} className="home-category-skeleton">
                <Skeleton className="h-24 w-24 rounded-full" />
                <Skeleton className="h-3 w-20 rounded-full" />
              </div>
            ))}
          </div>
        ) : categories.error ? (
          <p className="home-category-message">Categories are temporarily unavailable. Please try again later.</p>
        ) : topCategories.length === 0 ? (
          <p className="home-category-message">No categories available just yet.</p>
        ) : (
          <HorizontalScrollRail
            className="home-category-carousel"
            trackClassName="home-category-grid"
            label="product categories"
          >
            {topCategories.map((c) => (
              <Link key={c.id} to={`/products?category=${c.id}`} className="home-round-category">
                <span className="home-round-category__ring">
                  <HomeCategoryImage key={c.image || "fallback"} image={c.image} name={c.name} />
                </span>
                <span className="home-round-category__name">{c.name}</span>
              </Link>
            ))}
          </HorizontalScrollRail>
        )}
      </section>

      {/* ---------------- Rails ---------------- */}
      {featured.loading ? (
        <RailSkeleton title="Featured favourites" />
      ) : (
        <ProductCarousel
          title="Featured favourites"
          subtitle="A selection from our store"
          products={featured.data?.results ?? []}
          action={
            <Link to="/products" className="link-quiet">
              See all →
            </Link>
          }
        />
      )}

      {discounted.loading ? (
        <RailSkeleton title="Biggest savings" />
      ) : (
        <ProductCarousel
          title="Biggest savings"
          subtitle="Real discounts across the store"
          products={discounted.data?.results ?? []}
        />
      )}

      <section className="container-page fresh-home__promo-wrap" aria-label="Explore groceries">
        <div className="fresh-home__promo" style={{ "--fresh-hero-image": `url(${pantryHero})` }}>
          <div>
            <span className="fresh-home__promo-label">PANTRY FAVOURITES, ALL IN ONE PLACE</span>
            <h2>Ready to stock up on everyday essentials?</h2>
            <p>Discover the groceries your household needs.</p>
            <Link className="fresh-home__primary fresh-home__primary--small" to="/products">Explore the store <span aria-hidden="true">↗</span></Link>
          </div>
        </div>
      </section>

      {newest.loading ? (
        <RailSkeleton title="Just arrived" />
      ) : (
        <ProductCarousel
          title="Just arrived"
          subtitle="Added in the last 30 days"
          products={newest.data?.results ?? []}
        />
      )}
    </div>
  );
}

function RailSkeleton({ title }) {
  return (
    <section className="container-page mt-8">
      <h2 className="section-title mb-3">{title}</h2>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => (
          <SkeletonCard key={i} />
        ))}
      </div>
    </section>
  );
}
