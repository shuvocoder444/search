from django.core.management.base import BaseCommand

from trading.services.seed import seed_demo_data


class Command(BaseCommand):
    help = 'Seed initial AI Motor Trader demo car lots, search profile, and settings.'

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true', help='Reset demo data before seeding.')

    def handle(self, *args, **options):
        seed_demo_data(reset=options['reset'])
        self.stdout.write(self.style.SUCCESS('Successfully seeded AI Motor Trader demo car data.'))
