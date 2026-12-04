-- Least-privilege roles. Run once as a superuser (change the passwords first).
--   lawi_migrator : owns the schema, runs scripts/init_db.py (CREATE/ALTER)
--   lawi_app      : used by the running application, data access only (no DDL)
-- The app role cannot create tables, so a bug or injection cannot alter the schema.

create role lawi_migrator login password 'CHANGE_ME_MIGRATOR';
create role lawi_app      login password 'CHANGE_ME_APP';

create database lawi owner lawi_migrator;
\c lawi
revoke all on schema public from public;
grant usage, create on schema public to lawi_migrator;
grant usage on schema public to lawi_app;

-- Tables created later by the migrator are automatically usable by the app role.
alter default privileges for role lawi_migrator in schema public
  grant select, insert, update, delete on tables to lawi_app;
alter default privileges for role lawi_migrator in schema public
  grant usage, select on sequences to lawi_app;

-- If tables already exist, run once more as lawi_migrator:
--   grant select, insert, update, delete on all tables in schema public to lawi_app;
