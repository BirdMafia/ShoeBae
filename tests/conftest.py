import os
import tempfile

import pytest

os.environ.setdefault("SHOEBAE_DATA_DIR", tempfile.mkdtemp(prefix="shoebae-test-"))


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.STORAGES = {**settings.STORAGES, "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage", "OPTIONS": {"location": tmp_path / "media"}}}
    from django.core.cache import cache
    cache.clear()


@pytest.fixture
def alice(django_user_model):
    return django_user_model.objects.create_user("alice", password="correct-horse-battery")


@pytest.fixture
def bob(django_user_model):
    return django_user_model.objects.create_user("bob", password="another-good-password")


@pytest.fixture
def client_a(client, alice):
    client.force_login(alice)
    return client
