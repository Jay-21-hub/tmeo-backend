from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('notifications', '0005_recipient_user_and_duty_types')]
    operations = [migrations.AlterField(
        model_name='notification', name='notif_type', field=models.CharField(max_length=50, choices=[
            ('enforcer_on_duty', 'Enforcer On Duty'), ('enforcer_out_of_zone', 'Enforcer Out of Zone'),
            ('enforcer_in_zone', 'Enforcer In Zone'), ('enforcer_gps_unavailable', 'Enforcer GPS Unavailable'),
            ('enforcer_gps_restored', 'Enforcer GPS Restored'), ('new_violation', 'New Violation Submitted'),
            ('violation_paid', 'Violation Paid'), ('pending_too_long', 'Pending Too Long'),
            ('duty_assigned', 'Duty Assigned'), ('duty_updated', 'Duty Updated'), ('duty_removed', 'Duty Removed'),
        ]),
    )]
