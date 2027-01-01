-- After 5 days, strip inaccessible and discarded rows down to what is needed
-- to avoid repeat work. kept and review rows are not touched.
-- Run once in the cleaner project's SQL Editor. It then runs every day.
create extension if not exists pg_cron;

select cron.schedule('slim-old-gdelt-rows', '15 1 * * *', $job$
    update public.gdelt_cleaner_results as r
    set payload = (
        select coalesce(jsonb_object_agg(key, value), '{}'::jsonb)
        from jsonb_each(r.payload)
        where key in (
            'event_id', 'event_date', 'gdelt_added_at_utc', 'event_code',
            'event_root_code', 'gdelt_location', 'gdelt_location_type',
            'gdelt_latitude', 'gdelt_longitude', 'duplicate_group_id',
            'attempts', 'run_mode', 'review_reason'
        )
    ) || '{"slimmed": true}'::jsonb
    where r.review_status in ('inaccessible', 'discarded')
      and r.updated_at < now() - interval '5 days'
      and not r.payload ? 'slimmed';
$job$);
