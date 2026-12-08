-- Per-school aggregate outcomes of the latest plan (no personal data).
WITH latest AS (SELECT plan_id FROM `${project}.${dataset}.post_status` ORDER BY created_at DESC LIMIT 1)
SELECT s.plan_id, s.school_id, ANY_VALUE(s.school_name) AS school_name, ANY_VALUE(s.zone) AS zone,
       SUM(s.short_before) AS vacancies_before, SUM(s.short_after) AS vacancies_after,
       ANY_VALUE(s.lat) AS lat, ANY_VALUE(s.lon) AS lon
FROM `${project}.${dataset}.post_status` s JOIN latest USING (plan_id)
GROUP BY s.plan_id, s.school_id
