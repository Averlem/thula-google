-- Allowlisted, read-only views for Ask Thula and the dashboards. Aggregates only: no person-level rows,
-- no identifiers. Written in the SQL subset shared by BigQuery and SQLite.
-- Placeholders: {create_view} (CREATE OR REPLACE VIEW | CREATE VIEW IF NOT EXISTS), {views} and {base}
-- (dataset prefixes, e.g. `proj.thula_views.` / `proj.thula.` on BigQuery, empty on SQLite).

{create_view} {views}v_post_vacancies AS
SELECT plan_id, school_id, school_name, zone, school_class, subject, medium, level, required,
       staffed_before, staffed_after, vacancies_before, vacancies_after, critical
FROM {base}plan_posts;

{create_view} {views}v_school_summary AS
SELECT plan_id, school_id, school_name, zone, school_class,
       SUM(required) AS places,
       SUM(vacancies_before) AS vacancies_before,
       SUM(vacancies_after) AS vacancies_after,
       SUM(CASE WHEN critical THEN vacancies_after ELSE 0 END) AS critical_vacancies_after
FROM {base}plan_posts
GROUP BY plan_id, school_id, school_name, zone, school_class;

{create_view} {views}v_zone_summary AS
SELECT plan_id, zone, medium,
       SUM(required) AS places,
       SUM(vacancies_before) AS vacancies_before,
       SUM(vacancies_after) AS vacancies_after,
       CASE WHEN SUM(required) > 0 THEN ROUND(1.0 * (SUM(required) - SUM(vacancies_after)) / SUM(required), 4) END AS fill_rate
FROM {base}plan_posts
GROUP BY plan_id, zone, medium;

{create_view} {views}v_moves_summary AS
SELECT plan_id, person_kind, subject, medium, level, from_zone, to_zone,
       COUNT(*) AS people,
       SUM(CASE WHEN granted THEN 1 ELSE 0 END) AS granted,
       SUM(CASE WHEN years_band = '10+' AND granted THEN 1 ELSE 0 END) AS released_10plus
FROM {base}plan_moves
WHERE moved
GROUP BY plan_id, person_kind, subject, medium, level, from_zone, to_zone;

{create_view} {views}v_school_moves AS
SELECT plan_id, to_school_id AS school_id, COUNT(*) AS placed_in, 0 AS moved_out
FROM {base}plan_moves WHERE moved GROUP BY plan_id, to_school_id
UNION ALL
SELECT plan_id, from_school_id AS school_id, 0 AS placed_in, COUNT(*) AS moved_out
FROM {base}plan_moves WHERE moved AND from_school_id IS NOT NULL GROUP BY plan_id, from_school_id;

{create_view} {views}v_chains AS
SELECT plan_id, chain_id, kind, people_placed, teachers_released, start_zone
FROM {base}plan_chains;

{create_view} {views}v_metrics AS
SELECT plan_id, label, metric, value
FROM {base}plan_metrics;

{create_view} {views}v_fairness AS
SELECT plan_id, dimension, group_name, places, filled, fill_rate, applicants, granted, grant_rate
FROM {base}plan_fairness;
