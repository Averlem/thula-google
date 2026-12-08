-- Posts still short of staff in the latest plan (Ask Thula: "Which Tamil-medium A/L Science posts are still empty?")
SELECT p.plan_id, p.school_id, p.school_name, p.zone, p.school_class, p.subject, p.medium, p.level,
       p.required, p.staffed_after, p.short_after, p.critical, p.lat, p.lon
FROM `${project}.${dataset}.post_status` p
WHERE p.plan_id = (SELECT plan_id FROM `${project}.${dataset}.post_status` ORDER BY created_at DESC LIMIT 1)
  AND p.short_after > 0
