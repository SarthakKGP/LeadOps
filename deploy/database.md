# Supabase runtime role

Use the owner connection from the operator's machine for `python -m backend.app.migrate`. The operator and Render can use the same Session pooler on port 5432 and the same public CA. Give Render its own login so the service has limited database privileges. [Supabase Session pooler](https://supabase.com/docs/guides/database/connecting-to-postgres)

1. In a private operator PostgreSQL session, create the login and grant application permissions after applying migrations.

   ```sql
   CREATE ROLE leadops_app LOGIN;
   GRANT CONNECT ON DATABASE postgres TO leadops_app;
   GRANT USAGE ON SCHEMA leadops TO leadops_app;
   GRANT SELECT ON leadops.schema_migrations TO leadops_app;
   GRANT SELECT, INSERT, UPDATE ON
       leadops.leads, leadops.submissions, leadops.batches, leadops.trace_events,
       leadops.webhook_settings, leadops.webhook_deliveries, leadops.provider_usage
       TO leadops_app;
   GRANT USAGE ON ALL SEQUENCES IN SCHEMA leadops TO leadops_app;
   ```

2. In that role administration session, use `psql`'s interactive `\password leadops_app` prompt to set a strong password. In the Session pooler connection string, use the username `leadops_app.PROJECT_REF` and URI-encode the password. Save it only as Render's secret `DATABASE_URL`.
3. Check readiness using the runtime login. When a future migration adds new objects, review which grants the runtime role needs. Keep the migration credential on the operator's machine.

The existing hosted application was verified with the project's saved login. Provisioning and verifying the dedicated Render login are deployment prerequisites.
