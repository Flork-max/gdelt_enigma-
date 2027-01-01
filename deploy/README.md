# Run the pipeline on an AWS Lightsail server

1. Lightsail console: Create instance, Linux, Ubuntu 24.04, 1 GB plan.
2. Open the instance and press "Connect using SSH".
3. Download and run the setup:

       git clone https://github.com/Amna-223/gdelt-cleaner-amna.git
       bash gdelt-cleaner-amna/deploy/setup.sh

4. Fill in the settings: `nano ~/pipeline.env`
5. Save the Google service account key: `nano ~/gcp-key.json`, then `chmod 600 ~/gcp-key.json`.
   The account needs the "BigQuery Job User" role.
6. In the cleaner's Supabase project, run the `create index` statement at the end of `supabase.sql`, then run `slim_old_rows.sql`.
7. Test one job at a time:

       bash ~/gdelt-cleaner-amna/deploy/run.sh rss
       bash ~/gdelt-cleaner-amna/deploy/run.sh live

8. When both work, start the schedule: `crontab ~/gdelt-cleaner-amna/deploy/crontab.txt`
9. Turn off the GitHub schedules: in each repository that runs them, Actions, pick the workflow, "Disable workflow".

Logs are in `~/logs`. To update the code later: `git pull` in each folder.
