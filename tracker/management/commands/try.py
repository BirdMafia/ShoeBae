from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "One step local try-out: set up the database, add a demo user, start the app."

    def add_arguments(self, parser):
        parser.add_argument("addrport", nargs="?", default="127.0.0.1:8000")
        parser.add_argument("--no-run", action="store_true", help="Set everything up but don't start the server.")

    def handle(self, *args, addrport, no_run, **opts):
        call_command("migrate", interactive=False, verbosity=0)
        call_command("seed_demo")
        self.stdout.write(self.style.SUCCESS(
            f"\nOpen http://{addrport}/ and sign in as  demo / demo-shoebae  (or press 'Try the demo').\n"))
        if not no_run:
            call_command("runserver", addrport, use_reloader=False)
