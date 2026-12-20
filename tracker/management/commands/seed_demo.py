from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from tracker.demo import seed
from tracker.models import Item, profile_for


class Command(BaseCommand):
    help = "Create (or refill) a local 'demo' user with sample pairs, sales and expenses."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="demo")
        parser.add_argument("--password", default=None, help="Set a password (default: demo-shoebae, local use only).")
        parser.add_argument("--reset", action="store_true", help="Delete the user's data first.")

    def handle(self, *args, username, password, reset, **opts):
        User = get_user_model()
        user, created = User.objects.get_or_create(username=username)
        if created or password:
            user.set_password(password or "demo-shoebae")
            user.save()
        if reset:
            Item.objects.filter(owner=user).delete()
            user.lots.all().delete()
            user.expenses.all().delete()
        if not Item.objects.filter(owner=user).exists():
            seed(user)
        profile_for(user)
        self.stdout.write(self.style.SUCCESS(f"Demo user '{username}' ready with {Item.objects.filter(owner=user).count()} pairs."))
