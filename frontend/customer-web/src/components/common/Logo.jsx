import { Link } from "react-router-dom";
import logo from "../../assets/usm-cart-logo.jpeg";

/** Store logo and wordmark. */
export default function Logo({ className = "", to = "/" }) {
  return (
    <Link to={to} className={`inline-flex items-center gap-2 ${className}`} aria-label="USM Mart home">
      <img src={logo} alt="" className="h-10 w-10 shrink-0 rounded-xl object-cover" />
      <span className="text-lg font-extrabold tracking-tight text-slate-900">
        USM<span className="text-brand-600">Mart</span>
      </span>
    </Link>
  );
}
