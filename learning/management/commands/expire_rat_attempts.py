from django.core.management.base import BaseCommand
from learning.services.rat_attempts import expire_overdue_rat_attempts


class Command(BaseCommand):
    help = "Finalize RAT attempts whose six-hour deadlines have passed."

    def handle(self, *args, **options):
        count = expire_overdue_rat_attempts()
        self.stdout.write(
            self.style.SUCCESS(
                f"Expired and finalized {count} overdue RAT attempt(s)."
            )
        )
