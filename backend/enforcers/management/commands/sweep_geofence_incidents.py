from time import sleep
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from enforcers.geofence_incidents import sweep_incidents


class Command(BaseCommand):
    help = 'Reconcile geofence incidents once, or continuously in a dedicated worker with --interval 30.'

    def add_arguments(self, parser):
        parser.add_argument('--interval', type=int, default=0, help='Seconds between sweeps; 0 runs once.')

    def handle(self, *args, **options):
        interval = options['interval']
        if interval != 0 and not 10 <= interval <= 300:
            raise CommandError('Interval must be 0 or 10–300 seconds.')
        try:
            while True:
                close_old_connections()
                count = sweep_incidents()
                self.stdout.write(self.style.SUCCESS(f'Checked {count} configured on-duty assignments.'))
                if not interval:
                    return
                sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write('Geofence worker stopped.')
        finally:
            close_old_connections()
