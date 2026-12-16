-- Each query is named with "-- name: x" so analyze.py can run them one by one (SQLite).
-- Tables (from data/*.csv): acd_intervals, staffing, email_daily, contact_reasons, agents,
-- adherence_weekly, products, units_sold, warranty_claims.
-- Service level (SL) = contacts answered within 30 seconds / contacts offered. Target: 80% in 30 s.

-- name: monthly_kpis
-- The standard monthly scorecard per live channel.
SELECT substr(date, 1, 7) AS month, channel,
       SUM(offered) AS offered,
       ROUND(1.0 * SUM(answered_30s) / SUM(offered), 3) AS service_level,
       ROUND(1.0 * SUM(abandoned) / SUM(offered), 3) AS abandon_rate,
       ROUND(1.0 * SUM(wait_sec) / SUM(answered)) AS asa_sec,          -- average speed of answer
       ROUND(1.0 * SUM(handle_sec) / SUM(answered)) AS aht_sec         -- average handle time
FROM acd_intervals
GROUP BY month, channel
ORDER BY month, channel;

-- name: daily_volume
-- Contacts per day per brand, all channels. The dashboard rolls this up to weeks and months.
SELECT date, brand, SUM(contacts) AS contacts
FROM contact_reasons
GROUP BY date, brand
ORDER BY date, brand;

-- name: daily_sl
-- Daily service level per live channel (numerator and denominator, so any roll-up stays exact).
SELECT date, channel, SUM(offered) AS offered, SUM(answered_30s) AS answered_30s, SUM(abandoned) AS abandoned
FROM acd_intervals
GROUP BY date, channel
ORDER BY date, channel;

-- name: heatmap
-- Phone service level by weekday and half hour, last 26 weeks: where the queue breaks.
SELECT CAST(strftime('%w', date) AS INTEGER) AS weekday, interval,
       ROUND(1.0 * SUM(answered_30s) / SUM(offered), 3) AS service_level,
       ROUND(1.0 * SUM(offered) / COUNT(DISTINCT date)) AS avg_offered
FROM acd_intervals
WHERE channel = 'phone' AND date > date((SELECT MAX(date) FROM acd_intervals), '-182 days')
GROUP BY weekday, interval
ORDER BY weekday, interval;

-- name: brand_kpis
-- Last 12 months by brand: volume, speed, resolution, satisfaction.
WITH acd AS (
  SELECT brand, SUM(offered) o, SUM(answered_30s) f, SUM(abandoned) ab, SUM(handle_sec) h, SUM(answered) a
  FROM acd_intervals WHERE date > date((SELECT MAX(date) FROM acd_intervals), '-365 days') GROUP BY brand
), cr AS (
  SELECT brand, SUM(contacts) c, SUM(resolved_first_contact) fcr, SUM(surveys) s, SUM(satisfied) sat
  FROM contact_reasons WHERE date > date((SELECT MAX(date) FROM contact_reasons), '-365 days') GROUP BY brand
)
SELECT brand, c AS contacts, ROUND(1.0 * f / o, 3) AS service_level, ROUND(1.0 * ab / o, 3) AS abandon_rate,
       ROUND(1.0 * h / a) AS aht_sec, ROUND(1.0 * fcr / c, 3) AS fcr, ROUND(1.0 * sat / s, 3) AS csat
FROM acd JOIN cr USING (brand)
ORDER BY contacts DESC;

-- name: reasons
-- Why customers contact us (last 12 months), and how well each reason is handled.
SELECT reason, SUM(contacts) AS contacts,
       ROUND(1.0 * SUM(contacts) / (SELECT SUM(contacts) FROM contact_reasons
                                    WHERE date > date((SELECT MAX(date) FROM contact_reasons), '-365 days')), 3) AS share,
       ROUND(1.0 * SUM(resolved_first_contact) / SUM(contacts), 3) AS fcr,
       ROUND(1.0 * SUM(satisfied) / SUM(surveys), 3) AS csat
FROM contact_reasons
WHERE date > date((SELECT MAX(date) FROM contact_reasons), '-365 days')
GROUP BY reason
ORDER BY contacts DESC;

-- name: csat_by_sl
-- Does waiting hurt satisfaction? Group each day (phone + chat) by how its queue performed.
WITH d AS (
  SELECT date, channel, 1.0 * SUM(answered_30s) / SUM(offered) AS sl FROM acd_intervals GROUP BY date, channel
)
SELECT CASE WHEN d.sl < .5 THEN '1 Under 50%' WHEN d.sl < .65 THEN '2 50-65%' WHEN d.sl < .8 THEN '3 65-80%'
            ELSE '4 80%+' END AS sl_band,
       COUNT(DISTINCT d.date || d.channel) AS days,
       ROUND(1.0 * SUM(r.satisfied) / SUM(r.surveys), 3) AS csat
FROM d JOIN contact_reasons r ON r.date = d.date AND r.channel = d.channel
GROUP BY sl_band ORDER BY sl_band;

-- name: email_monthly
-- Email: share answered within 24 hours, and the backlog at month end.
SELECT substr(date, 1, 7) AS month, SUM(received) AS received,
       ROUND(1.0 * SUM(responded_24h) / SUM(received), 3) AS within_24h,
       MAX(backlog_end) AS peak_backlog
FROM email_daily GROUP BY month ORDER BY month;

-- name: warranty_products
-- Claim rate per product on units sold Dec 2024 - May 2026, so every unit has had 6+ months to fail.
WITH u AS (SELECT sku, SUM(units) units FROM units_sold WHERE month <= '2026-05' GROUP BY sku),
     c AS (SELECT sku, COUNT(*) claims, SUM(cost) cost FROM warranty_claims WHERE sold_month <= '2026-05' GROUP BY sku)
SELECT p.sku, p.brand, p.product, p.category, u.units, COALESCE(c.claims, 0) AS claims,
       ROUND(100.0 * COALESCE(c.claims, 0) / u.units, 2) AS claims_per_100,
       ROUND(COALESCE(c.cost, 0)) AS cost
FROM products p JOIN u USING (sku) LEFT JOIN c USING (sku)
ORDER BY claims_per_100 DESC;

-- name: warranty_cohort
-- Claims per 100 units by the month the unit was sold: Merino Zip Hoodie vs the other Larchwood products.
-- Only cohorts with 6+ months on the market, so recent months aren't understated.
WITH u AS (
  SELECT s.month, CASE WHEN s.sku = 'LW-01' THEN 'Merino Zip Hoodie' ELSE 'Other Larchwood' END AS grp, SUM(units) units
  FROM units_sold s JOIN products p USING (sku) WHERE p.brand = 'Larchwood' AND s.month <= '2026-05' GROUP BY 1, 2
), c AS (
  SELECT w.sold_month AS month, CASE WHEN w.sku = 'LW-01' THEN 'Merino Zip Hoodie' ELSE 'Other Larchwood' END AS grp, COUNT(*) claims
  FROM warranty_claims w JOIN products p USING (sku) WHERE p.brand = 'Larchwood' GROUP BY 1, 2
)
SELECT u.month, u.grp, u.units, COALESCE(c.claims, 0) AS claims,
       ROUND(100.0 * COALESCE(c.claims, 0) / u.units, 2) AS claims_per_100
FROM u LEFT JOIN c USING (month, grp)
ORDER BY u.month, u.grp;

-- name: hoodie_defects
-- What fails on the Merino Zip Hoodie, before and after the April 2025 change.
SELECT CASE WHEN sold_month < '2025-04' THEN 'Before Apr 2025' ELSE 'From Apr 2025' END AS period,
       defect, COUNT(*) AS claims
FROM warranty_claims WHERE sku = 'LW-01'
GROUP BY period, defect ORDER BY period, claims DESC;

-- name: adherence
-- Schedule adherence per agent, last 13 weeks. Target 90%: time on the queue when the schedule says so.
SELECT a.agent_id, a.team, ROUND(1.0 * SUM(w.adherent_min) / SUM(w.scheduled_min), 3) AS adherence
FROM adherence_weekly w JOIN agents a USING (agent_id)
WHERE w.week > date((SELECT MAX(week) FROM adherence_weekly), '-91 days')
GROUP BY a.agent_id ORDER BY adherence;
