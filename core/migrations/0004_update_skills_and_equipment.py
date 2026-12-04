from django.db import migrations


def update_skills_and_equipment(apps, schema_editor):
    Skill = apps.get_model('core', 'Skill')
    Equipment = apps.get_model('core', 'Equipment')

    # Remove current skills and equipment
    Skill.objects.all().delete()
    Equipment.objects.all().delete()

    # Add new skills: Medical and first aid, Rescue, Driving and transport, Other
    new_skills = [
        'Medical and first aid',
        'Rescue',
        'Driving and transport',
        'Other',
    ]
    for name in new_skills:
        Skill.objects.create(name=name)

    # Add new equipment: Water rescue, Vehicles, Medical, Other
    new_equipments = [
        'Water rescue',
        'Vehicles',
        'Medical',
        'Other',
    ]
    for name in new_equipments:
        Equipment.objects.create(name=name)


def reverse_func(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0003_alter_coordinator_id_alter_disaster_id_and_more'),
    ]

    operations = [
        migrations.RunPython(update_skills_and_equipment, reverse_code=reverse_func),
    ]
