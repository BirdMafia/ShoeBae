import datetime as dt

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Delete demo accounts older than --hours (default 24). Run it from cron or a scheduler."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24)

    def handle(self, *args, hours, **opts):
        cutoff = timezone.now() - dt.timedelta(hours=hours)
        qs = get_user_model().objects.filter(profile__is_demo=True, date_joined__lt=cutoff)
        n = qs.count()
        qs.delete()
        self.stdout.write(f"Deleted {n} demo account(s).")
