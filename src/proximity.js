// Proximity benchmarking: compare a site's rental and electricity cost with the sites around it.

export const RADII_KM = [1, 3, 5];
export const DEFAULT_RADIUS_KM = 3;
// A site is flagged when its cost is this much above the cluster median.
export const ABOVE_BENCHMARK = 0.2;

const R_EARTH_KM = 6371.0088;
const rad = (d) => (d * Math.PI) / 180;

export function distanceKm(a, b) {
  const dLat = rad(b.lat - a.lat);
  const dLon = rad(b.lon - a.lon);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLon / 2) ** 2;
  return 2 * R_EARTH_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

export function median(values) {
  if (!values.length) return null;
  const s = [...values].sort((x, y) => x - y);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

const METRICS = ["rental_total", "electricity_total", "payment_total"];

/**
 * Benchmark for the sites within `radiusKm` of `center` (the center site included).
 * Medians use only sites with payments, so unpaid sites do not drag the benchmark down.
 * Savings = what the paid sites spend above the cluster median, per cost type.
 */
export function benchmark(center, sites, radiusKm) {
  if (!center?.has_coordinates) return null;
  const members = sites
    .filter((s) => s.has_coordinates)
    .map((s) => ({ ...s, distance: s.site_id === center.site_id ? 0 : distanceKm(center, s) }))
    .filter((s) => s.distance <= radiusKm)
    .sort((a, b) => a.distance - b.distance);
  const paid = members.filter((s) => s.payment_count > 0 && s.payment_total != null);

  const med = Object.fromEntries(METRICS.map((k) => [k, median(paid.map((s) => s[k] ?? 0))]));
  const savings = Object.fromEntries(
    METRICS.map((k) => [k, med[k] == null ? 0 : paid.reduce((a, s) => a + Math.max(0, (s[k] ?? 0) - med[k]), 0)])
  );
  const variance = (s) => (med.payment_total > 0 && s.payment_total != null ? s.payment_total / med.payment_total - 1 : null);
  const rows = members.map((s) => ({ ...s, variance: variance(s), above: variance(s) != null && variance(s) > ABOVE_BENCHMARK }));
  const me = rows.find((s) => s.site_id === center.site_id);

  return {
    radiusKm,
    rows,
    neighbours: rows.length - 1,
    paidCount: paid.length,
    median: med,
    // Savings in rental and electricity are independent, so the opportunity is their sum.
    savings: { rental: savings.rental_total, electricity: savings.electricity_total, total: savings.rental_total + savings.electricity_total },
    aboveCount: rows.filter((s) => s.above).length,
    center: me
  };
}

export const money = (n) =>
  n == null ? "—" : `R ${n.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`;

export const moneyShort = (n) => {
  if (n == null) return "—";
  const a = Math.abs(n);
  const v = a >= 1e9 ? `${+(a / 1e9).toFixed(2)}B` : a >= 1e6 ? `${+(a / 1e6).toFixed(2)}M` : a >= 1e3 ? `${+(a / 1e3).toFixed(1)}K` : a.toFixed(0);
  return `${n < 0 ? "−" : ""}R ${v}`;
};

export const pct = (v) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v * 100).toFixed(0)}%`);
