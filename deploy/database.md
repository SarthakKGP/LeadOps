# Supabase runtime role

Use the owner connection from the operator's machine for `python -m backend.app.migrate`. The operator and Render can use the same Session pooler on port 5432 and the same public CA. Give Render its own login so the service has limited database privileges. [Supabase Session pooler](https://supabase.com/docs/guides/database/connecting-to-postgres)

1. From the repository root, open a private `psql` session using the owner username from Supabase **Connect → Session pooler**. Substitute the host and project reference from that dialog. Enter the existing owner password when prompted.

   ```powershell
   $env:PGSSLMODE = 'verify-full'
   $env:PGSSLROOTCERT = (Resolve-Path '.env.supabase-ca.crt').Path
   $env:PGGSSENCMODE = 'disable'
   psql --host POOLER_HOST --port 5432 --dbname postgres --username postgres.PROJECT_REF --password
   ```

2. Create the login and grant application permissions after applying migrations.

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

3. In the same session, enter `\password leadops_app` and type the new password at the private prompts. Enter `\q` to exit. Keep the password in your password manager.
4. Reconnect with the runtime username and its new password. The TLS environment from step 1 remains in effect in the same PowerShell session.

   ```powershell
   psql --host POOLER_HOST --port 5432 --dbname postgres --username leadops_app.PROJECT_REF --password
   ```

   ```sql
   SELECT EXISTS (
       SELECT 1 FROM leadops.schema_migrations WHERE version = '002_webhook'
   ) AS ready,
   has_table_privilege(current_user, 'leadops.leads', 'INSERT') AS can_insert_leads,
   has_table_privilege(current_user, 'leadops.leads', 'DELETE') AS can_delete_leads,
   has_schema_privilege(current_user, 'leadops', 'CREATE') AS can_create_objects;
   ```

   Expect `true, true, false, false` in that order. Enter `\q` to exit.
5. Prepare the Session pooler URL using `leadops_app.PROJECT_REF` as the username. URI-encode the password locally. When deployment is authorized, enter this URL directly as Render's secret `DATABASE_URL`. Keep the owner URL on the operator's machine. Review runtime grants when future migrations add objects.

The hosted application smoke passed with `leadops_app` and `verify-full`. Keep the owner connection separate for migrations. When rotating the runtime password, reauthenticate through the Session pooler before using the new URL. Enter passwords through private prompts and save the runtime URL in Render's secret field after deployment is authorized. [Supabase password rotation troubleshooting](https://supabase.com/kb/troubleshooting/supavisor-error-password-authentication-failed-after-password-rotation)
