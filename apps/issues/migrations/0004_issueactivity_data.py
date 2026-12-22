import re

from django.db import migrations, models

# Sentences the app used to save as text, and the facts each one carries. Only
# entries the app wrote are read: comments and resolution notes are left alone.
STATUSES = 'open|in_ids|resolved|dropped'
PATTERNS = [
    (
        ('rock_linked',),
        re.compile(r'Linked to Rock "(?P<title>.*)"\.', re.S),
        'rock_linked',
    ),
    (
        ('rock_unlinked',),
        re.compile(r'Unlinked from Rock "(?P<title>.*)"\.', re.S),
        'rock_unlinked',
    ),
    (
        ('status_changed',),
        re.compile(rf'Status changed from (?P<from>{STATUSES}) to (?P<to>{STATUSES})\.'),
        'status_changed',
    ),
    (
        ('created',),
        re.compile(r'Created from off-track Scorecard metric "(?P<name>.*)"\.', re.S),
        'from_metric',
    ),
    (
        ('created',),
        re.compile(r'Created by escalating overdue To-Do "(?P<title>.*)"\.', re.S),
        'from_todo',
    ),
    # The meeting and headline words were frozen in the text when it was saved,
    # in whatever vocabulary was current, so only the date is kept.
    (
        ('created',),
        re.compile(r'Escalated from .+ on (?P<date>\d{4}-\d{2}-\d{2})\.?', re.S),
        'from_headline',
    ),
    # The Drop button used to send this fixed sentence as if it had been typed.
    (('dropped',), re.compile(r'Issue dropped\.'), 'dropped'),
]


def notes_to_data(apps, schema_editor):
    IssueActivity = apps.get_model('issues', 'IssueActivity')
    actions = {action for wanted, _, _ in PATTERNS for action in wanted}
    entries = IssueActivity.objects.filter(action__in=actions, data={}).exclude(notes='')
    for entry in entries.iterator():
        for wanted, pattern, kind in PATTERNS:
            match = pattern.fullmatch(entry.notes) if entry.action in wanted else None
            if match:
                entry.data = {'kind': kind, **match.groupdict()}
                entry.notes = ''
                entry.save(update_fields=['data', 'notes'])
                break


def data_to_notes(apps, schema_editor):
    """Write the original English sentence back, so the field can be dropped."""
    IssueActivity = apps.get_model('issues', 'IssueActivity')
    sentences = {
        'rock_linked': 'Linked to Rock "{title}".',
        'rock_unlinked': 'Unlinked from Rock "{title}".',
        'status_changed': 'Status changed from {from} to {to}.',
        'from_metric': 'Created from off-track Scorecard metric "{name}".',
        'from_todo': 'Created by escalating overdue To-Do "{title}".',
        'from_headline': 'Escalated from Weekly Meeting update on {date}',
        'dropped': 'Issue dropped.',
    }
    for entry in IssueActivity.objects.exclude(data={}).iterator():
        if not isinstance(entry.data, dict):
            continue
        template = sentences.get(entry.data.get('kind'))
        if template and not entry.notes:
            try:
                entry.notes = template.format(**entry.data)
            except (KeyError, IndexError, ValueError):
                continue
            entry.save(update_fields=['notes'])


class Migration(migrations.Migration):

    dependencies = [
        ('issues', '0003_alter_issue_is_company_issue_alter_issue_status'),
    ]

    operations = [
        migrations.AddField(
            model_name='issueactivity',
            name='data',
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.RunPython(notes_to_data, data_to_notes),
    ]
