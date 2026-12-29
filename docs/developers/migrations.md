---
description: How to add a database migration to Empresadence. Numbering, data migrations, reversing a migration, testing it on the demo data, and what to say in your pull request.
---

# Migrations for contributors

A migration changes the database to match the models. Every model change needs one, committed in the same pull request as the change.

A server that runs the shipped Docker image applies new migrations by itself the next time it starts. So a migration must work on any organisation's data, with nobody watching.

## Before you start

- Start the development stack. See [Install for development](../hosting/install-for-development.md).
- Load the Harbour Lights demo data, so the migration runs on real-looking records and not on an empty database.

## Make a migration

1. Change the model.

2. Make the migration for that app. Give it a name that says what it does.

   ```bash
   docker compose exec web python manage.py makemigrations notices --name notice_posted_on
   ```

   Django numbers migrations in each app: `0001_initial`, then `0002_...`, and so on. You see the new file, such as `apps/notices/migrations/0002_notice_posted_on.py`.

3. Apply it.

   ```bash
   docker compose exec web python manage.py migrate
   ```

4. Check that nothing is missing.

   ```bash
   docker compose exec web python manage.py makemigrations --check --dry-run
   ```

   You see `No changes detected`. CI runs the same check, and fails the pull request if a migration is missing.

The `notices` app is the worked example from [Add a feature, start to finish](add-a-feature.md). It is not part of Empresadence.

## Rules for migrations

- **Do not change a migration that is on `main`.** Servers have already run it. Write a new migration.
- **Keep one logical change in each migration**, so it is clear what each one does.
- **If `main` gains a migration in the same app after you branch**, Django reports a conflict. Reverse your migration in your local database first, for example with `docker compose exec web python manage.py migrate notices 0001`. Then delete it, update your branch from `main`, and run `makemigrations` again.
- **Do not import the app's models or constants in a migration.** Use the historical models from `apps.get_model()`. If you need a value from the code, copy it into the migration, so the migration keeps working when that code changes. `apps/meetings/migrations/0003_configurable_meeting_agenda.py` does this with `LEGACY_AGENDA`.

## Write a data migration

A data migration changes the records, not only the tables. It uses `RunPython`. `makemigrations` does not write that part for you.

This example adds a `posted_on` date to the team notice and fills it in for the notices that exist.

1. Add the field to the model and run `makemigrations`, as in [Make a migration](#make-a-migration). You get `0002_notice_posted_on.py` with one `AddField` operation.

2. Open that file and add the function and the `RunPython` operation by hand. The finished file looks like this:

```python
from django.db import migrations, models
from django.db.models.functions import TruncDate


def fill_posted_on(apps, schema_editor):
    Notice = apps.get_model('notices', 'Notice')
    Notice.objects.filter(posted_on=None).update(posted_on=TruncDate('created_at'))


class Migration(migrations.Migration):

    dependencies = [
        ('notices', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='notice',
            name='posted_on',
            field=models.DateField(null=True, blank=True),
        ),
        migrations.RunPython(fill_posted_on, migrations.RunPython.noop),
    ]
```

`update()` fills every notice in one query, so the migration stays quick on a large database.

The second argument to `RunPython` runs when the migration is reversed:

- If the forward step can be undone, write a function that undoes it. `apps/accounts/migrations/0002_membership.py` has one, `memberships_to_profiles`.
- If the forward step only fills in a new column, `migrations.RunPython.noop` is enough. Reversing the `AddField` removes the column anyway.

Leave the second argument out only if the migration truly cannot be reversed. Say so in your pull request.

## Test the migration on the demo data

1. Load the demo data, if you have not already.

   ```bash
   docker compose exec -T web python manage.py shell < docs/_tools/seed_demo.py
   ```

2. Apply your migration and open the pages it affects. Sign in as `ada` or `priyanka`, with the password `harbour-lights-demo`.

3. Reverse it, back to the migration before yours.

   ```bash
   docker compose exec web python manage.py migrate notices 0001
   ```

4. Apply it again.

   ```bash
   docker compose exec web python manage.py migrate
   ```

5. Check that the pages still show the Harbour Lights records as before.

6. Run the tests.

   ```bash
   docker compose exec web python manage.py test apps
   ```

(migration-pull-request)=
## What to say in your pull request

When a pull request adds a migration, say in the description:

- which migrations it adds
- whether it changes existing records, or only the tables
- whether it can be reversed
- anything a person who upgrades must do or know, such as a migration that takes a long time on a large database

## How this relates to upgrades

When the `web` container starts, `entrypoint.sh` runs `python manage.py migrate --noinput`. So a server runs your migration the first time it starts on the new version. Nobody runs it by hand.

If a migration fails, the container stops and the error is in its log. [Upgrade](../hosting/upgrade.md) tells the person who runs the server to back up first, and how to read that log. Your note in the pull request is what they read before they upgrade.

## What happens next

Open your pull request with the model change and the migration together, and the note above in its description. When it is merged, each server applies the migration the next time it starts on the new version.
